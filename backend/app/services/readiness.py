"""Is a book ready for a retailer? Every rule that would get it rejected, checked before sending.

Retailers reject the whole book when one chapter breaks their audio spec or appears twice, and
the round trip costs weeks. This check runs the same rules first and names each chapter that
fails, with what to fix. It reads stored analysis; audio levels are measured once per file
(app/analysis/levels.py) and kept in audio_levels.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.analysis.formatting import format_duration
from app.analysis.levels import LEVELS_VERSION, Levels, LevelsError, measure
from app.analysis.quality import QualityResult, with_sound
from app.api.errors import AppError
from app.config import Settings
from app.db.models import AudioFile, AudioLevels, Book, DuplicateReview, Upload
from app.services.covers import CoverStorage, image_size
from app.services.retailers import RetailerSpec
from app.storage import LocalStorage

logger = logging.getLogger(__name__)

Status = Literal["pass", "warn", "fail"]


@dataclass(frozen=True)
class ChapterRef:
    upload_id: str
    chapter_number: int | None
    title: str
    detail: str


@dataclass
class Check:
    id: str
    group: Literal["book", "audio"]
    label: str
    status: Status
    detail: str
    chapters: list[ChapterRef] = field(default_factory=list)


@dataclass(frozen=True)
class Chapter:
    upload: Upload
    audio: AudioFile
    levels: Levels | None


@dataclass
class Readiness:
    retailer: RetailerSpec
    book: Book
    chapters: list[Chapter]
    checks: list[Check]

    @property
    def ready(self) -> bool:
        return all(c.status != "fail" for c in self.checks)

    def count(self, status: Status) -> int:
        return sum(1 for c in self.checks if c.status == status)


# Levels --------------------------------------------------------------------------------------


async def levels_for(
    session: AsyncSession, storage: LocalStorage, settings: Settings, audio: AudioFile
) -> Levels | None:
    """Stored levels if current, otherwise measured now and stored. None if ffmpeg cannot read it.

    The first time a file's levels are known, they are counted into its quality score too, so
    the score and this check never disagree. The caller commits.
    """
    stored = await session.get(AudioLevels, audio.id)
    if stored is not None and stored.version == LEVELS_VERSION:
        levels = Levels(
            float(stored.peak_db),
            float(stored.rms_db),
            float(stored.noise_floor_db),
            float(stored.head_silence_s),
            float(stored.tail_silence_s),
        )
        _score_sound(audio, levels)
        return levels
    try:
        levels = await run_in_threadpool(
            measure, storage.path_for(audio.storage_key), float(audio.duration_s), settings.ffmpeg_path
        )
    except LevelsError as exc:
        logger.warning("Could not measure levels of %s: %s", audio.storage_key, exc)
        return None
    values = {
        "version": LEVELS_VERSION,
        "peak_db": Decimal(str(levels.peak_db)),
        "rms_db": Decimal(str(levels.rms_db)),
        "noise_floor_db": Decimal(str(levels.noise_floor_db)),
        "head_silence_s": Decimal(str(levels.head_silence_s)),
        "tail_silence_s": Decimal(str(levels.tail_silence_s)),
    }
    await session.execute(
        insert(AudioLevels)
        .values(audio_file_id=audio.id, **values)
        .on_conflict_do_update(index_elements=[AudioLevels.audio_file_id], set_=values)
    )
    _score_sound(audio, levels)
    return levels


def _score_sound(audio: AudioFile, levels: Levels) -> None:
    """Counts the sound rules into the stored quality score, once per file."""
    if audio.sound_checked:
        return
    scored = with_sound(
        QualityResult(audio.quality_score, audio.meets_retail_spec, list(audio.quality_issues)), levels
    )
    audio.quality_score = scored.score
    audio.meets_retail_spec = scored.meets_retail_spec
    audio.quality_issues = scored.issues
    audio.sound_checked = True


# The check -----------------------------------------------------------------------------------


async def check_book(
    session: AsyncSession, storage: LocalStorage, settings: Settings, book_id: str, retailer: RetailerSpec
) -> Readiness:
    book = await session.get(Book, book_id)
    if book is None:
        raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
    rows = await session.execute(
        select(Upload, AudioFile)
        .join(AudioFile, AudioFile.id == Upload.audio_file_id)
        .where(Upload.book_id == book_id, Upload.status == "active")
        .order_by(Upload.chapter_number.asc().nulls_last(), Upload.created_at)
    )
    chapters = []
    for upload, audio in rows:
        chapters.append(Chapter(upload, audio, await levels_for(session, storage, settings, audio)))
    await session.commit()  # keep any levels just measured

    waiting = await session.scalar(
        select(func.count())
        .select_from(Upload)
        .where(Upload.book_id == book_id, Upload.status.in_(("processing", "pending_review")))
    )
    open_reviews = await session.scalar(
        select(func.count())
        .select_from(DuplicateReview)
        .join(Upload, Upload.id == DuplicateReview.new_upload_id)
        .where(Upload.book_id == book_id, DuplicateReview.status == "open")
    )
    cover = None
    if book.cover_key:
        path = CoverStorage(settings.audio_dir).path_for(book.cover_key)
        if path.is_file():
            cover = image_size(await run_in_threadpool(path.read_bytes))

    checks = [
        *_book_checks(book, chapters, retailer, waiting or 0, open_reviews or 0, cover),
        *_audio_checks(chapters, retailer),
    ]
    return Readiness(retailer, book, chapters, checks)


def _ref(chapter: Chapter, detail: str) -> ChapterRef:
    upload = chapter.upload
    title = upload.chapter_title or upload.original_filename
    return ChapterRef(str(upload.id), upload.chapter_number, title, detail)


def _book_checks(
    book: Book,
    chapters: list[Chapter],
    spec: RetailerSpec,
    waiting: int,
    open_reviews: int,
    cover: tuple[int, int] | None,
) -> list[Check]:
    checks: list[Check] = []

    def add(id: str, label: str, ok: bool, good: str, bad: str, *, warn_only: bool = False) -> None:
        status: Status = "pass" if ok else ("warn" if warn_only else "fail")
        checks.append(Check(id, "book", label, status, good if ok else bad))

    add("chapters", "Chapters", bool(chapters), f"{len(chapters)} chapters.", "The book has no chapters yet.")
    numbers = [c.upload.chapter_number for c in chapters]
    expected = list(range(1, len(chapters) + 1))
    add(
        "numbering",
        "Chapter order",
        numbers == expected,
        f"Numbered 1 to {len(chapters)} with no gaps.",
        "Chapter numbers have gaps or are missing. Arrange the chapters on the book page to renumber them.",
    )
    pending = waiting + open_reviews
    add(
        "duplicates",
        "No duplicates or open choices",
        pending == 0,
        "Every chapter is settled and none appears twice.",
        f"{pending} file{'s are' if pending != 1 else ' is'} still being checked or waiting for a"
        " 'which one to keep' choice. Settle them first: a chapter that appears twice gets the whole"
        " book rejected.",
    )
    add("title", "Title", bool(book.title), "Has a title.", "Add the book's title.")
    add("author", "Author", bool(book.author), "Has an author.", "Add the author on the book page.")
    add("narrator", "Narrator", bool(book.narrator), "Has a narrator.", "Add the narrator on the book page.")
    add(
        "publisher",
        "Publisher",
        bool(book.publisher),
        "Has a publisher.",
        "No publisher set. Most retailers show one; add it on the book page.",
        warn_only=True,
    )
    if spec.requires_isbn:
        add(
            "isbn",
            "ISBN",
            bool(book.isbn),
            "Has an ISBN.",
            f"{spec.name} needs an ISBN for the audiobook edition.",
        )
    if cover is None:
        bad = "Add a cover." if not book.cover_key else "The cover image could not be read. Upload it again."
        checks.append(Check("cover", "book", "Cover", "fail", bad))
    else:
        width, height = cover
        ok = width == height and width >= spec.cover_min_px
        checks.append(
            Check(
                "cover",
                "book",
                "Cover",
                "pass" if ok else "fail",
                f"{width} x {height} pixels."
                if ok
                else f"The cover is {width} x {height}. {spec.name} needs a square image of at least"
                f" {spec.cover_min_px} x {spec.cover_min_px} pixels.",
            )
        )
    channels = {c.audio.channels for c in chapters}
    add(
        "channels",
        "Same channels throughout",
        len(channels) <= 1,
        "Every chapter is {}.".format("mono" if channels == {1} else "stereo")
        if channels
        else "No audio yet.",
        "Some chapters are mono and some stereo. Every file must use the same.",
    )
    longest = max((float(c.audio.duration_s) for c in chapters), default=0)
    add(
        "sample",
        "Retail sample",
        longest >= spec.sample_seconds[0],
        "A sample is cut from the book when the package is made.",
        f"No chapter is long enough to cut a {spec.sample_seconds[0]}-second sample from.",
    )
    return checks


def _audio_checks(chapters: list[Chapter], spec: RetailerSpec) -> list[Check]:
    Test = Callable[[Chapter], str | None]  # None when the chapter passes, else what to fix
    rules: list[tuple[str, str, str, Test]] = []

    def rule(id: str, label: str, passing: str, test: Test) -> None:
        rules.append((id, label, passing, test))

    rule(
        "format",
        "MP3 at a constant bit rate",
        "Every file is constant bit rate MP3.",
        lambda c: (
            None
            if not spec.require_cbr or c.audio.bitrate_mode == "CBR"
            else f"{c.audio.bitrate_mode} encoding; re-export at a constant bit rate."
        ),
    )
    rule(
        "bitrate",
        f"{spec.min_bitrate_kbps} kbps or higher",
        f"Every file is {spec.min_bitrate_kbps} kbps or higher.",
        lambda c: (
            None
            if c.audio.bitrate_kbps >= spec.min_bitrate_kbps
            else f"{c.audio.bitrate_kbps} kbps; re-export at {spec.min_bitrate_kbps} kbps."
        ),
    )
    rule(
        "sample_rate",
        f"{spec.sample_rate_hz / 1000:g} kHz",
        f"Every file is {spec.sample_rate_hz / 1000:g} kHz.",
        lambda c: (
            None
            if c.audio.sample_rate_hz == spec.sample_rate_hz
            else f"{c.audio.sample_rate_hz / 1000:g} kHz; re-export at {spec.sample_rate_hz / 1000:g} kHz."
        ),
    )
    rule(
        "length",
        f"At most {spec.max_chapter_minutes} minutes",
        f"No file is longer than {spec.max_chapter_minutes} minutes.",
        lambda c: (
            None
            if float(c.audio.duration_s) <= spec.max_chapter_minutes * 60
            else f"{format_duration(float(c.audio.duration_s))} long; split it into shorter files."
        ),
    )

    def levels(test: Callable[[Levels], str | None]) -> Test:
        return lambda c: "Levels could not be measured." if c.levels is None else test(c.levels)

    rule(
        "peaks",
        f"Peaks below {spec.peak_max_db:g} dB",
        f"No peak goes above {spec.peak_max_db:g} dB.",
        levels(
            lambda lv: (
                None
                if lv.peak_db <= spec.peak_max_db
                else f"Peaks at {lv.peak_db:.1f} dB; lower the level or use a limiter."
            )
        ),
    )
    rule(
        "loudness",
        f"Average level {spec.rms_min_db:g} to {spec.rms_max_db:g} dB",
        f"Every file averages between {spec.rms_min_db:g} and {spec.rms_max_db:g} dB.",
        levels(
            lambda lv: (
                None
                if spec.rms_min_db <= lv.rms_db <= spec.rms_max_db
                else f"Averages {lv.rms_db:.1f} dB;"
                f" {'raise' if lv.rms_db < spec.rms_min_db else 'lower'} it into range."
            )
        ),
    )
    rule(
        "noise_floor",
        f"Noise floor {spec.noise_floor_max_db:g} dB or quieter",
        f"Background noise stays at {spec.noise_floor_max_db:g} dB or below.",
        levels(
            lambda lv: (
                None
                if lv.noise_floor_db <= spec.noise_floor_max_db
                else f"Noise floor {lv.noise_floor_db:.1f} dB; record somewhere quieter or reduce the noise."
            )
        ),
    )
    lo_h, hi_h = spec.head_room_tone_s
    lo_t, hi_t = spec.tail_room_tone_s
    rule(
        "room_tone",
        "Room tone at start and end",
        f"Each file opens with {lo_h:g} to {hi_h:g} s and ends with {lo_t:g} to {hi_t:g} s of room tone.",
        levels(
            lambda lv: (
                None
                if lo_h <= lv.head_silence_s <= hi_h and lo_t <= lv.tail_silence_s <= hi_t
                else f"{lv.head_silence_s:.1f} s at the start and {lv.tail_silence_s:.1f} s at the end;"
                f" needs {lo_h:g} to {hi_h:g} s and {lo_t:g} to {hi_t:g} s."
            )
        ),
    )

    checks = []
    for id, label, passing, test in rules:
        failing = [_ref(c, detail) for c in chapters if (detail := test(c)) is not None]
        status: Status = "fail" if failing else "pass"
        detail = passing if not failing else f"{len(failing)} of {len(chapters)} chapters need fixing."
        checks.append(Check(id, "audio", label, status, detail, failing))
    return checks
