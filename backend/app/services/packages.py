"""The upload package for one retailer: everything a person needs to submit the book.

    <book>-<retailer>/
      audio/01 - Title.mp3 ...   the chapters, in order, named the way portals list them
      cover.jpg                  the cover as JPEG (portals ask for JPEG), when the book has one
      sample.mp3                 a retail sample cut from the book
      metadata/onix.xml          ONIX 3.0 product record, for distributors that take ONIX
      metadata/details.txt       the same details as plain text, to paste into a portal
      manifest.json              every file with its length and SHA-256, to check the upload
      UPLOAD-STEPS.txt           what to do in the retailer's portal

The audio files are copied as they are (stored in the zip, not compressed again). Only the
sample and the cover are made here, with ffmpeg.
"""

import hashlib
import json
import re
import subprocess
import tempfile
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from app.analysis.formatting import format_duration
from app.config import Settings
from app.services.covers import CoverStorage
from app.services.readiness import Chapter, ChapterRef, Readiness
from app.storage import LocalStorage


class PackageError(Exception):
    pass


def _safe(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .")
    return cleaned[:80] or "Untitled"


def chapter_filename(index: int, chapter: Chapter) -> str:
    title = chapter.upload.chapter_title or f"Chapter {index}"
    return f"{index:02d} - {_safe(title)}.mp3"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _run(args: list[str]) -> None:
    result = subprocess.run(args, capture_output=True, timeout=300, check=False)
    if result.returncode != 0:
        raise PackageError(result.stderr.decode(errors="replace").strip()[-200:] or "ffmpeg failed")


def sample_source(readiness: Readiness) -> tuple[Chapter, float, float]:
    """Which chapter the sample comes from, where it starts and how long it is.

    The second chapter when there is one (the first usually opens with credits, which a sample
    must not), from 15 seconds in, three minutes or as much as fits the retailer's range.
    """
    low, high = readiness.retailer.sample_seconds
    long_enough = [c for c in readiness.chapters if float(c.audio.duration_s) >= low + 15]
    source = (
        (long_enough[1] if len(long_enough) > 1 else long_enough[0]) if long_enough else readiness.chapters[0]
    )
    duration = float(source.audio.duration_s)
    start = 15.0 if duration >= low + 15 else 0.0
    length = max(1.0, min(180.0, high, duration - start))
    return source, start, length


def onix(readiness: Readiness, total_seconds: float) -> bytes:
    """A minimal ONIX 3.0 record: identifiers, title, contributors, language, form and extent."""
    book = readiness.book
    root = ET.Element("ONIXMessage", release="3.0", xmlns="http://ns.editeur.org/onix/3.0/reference")
    header = ET.SubElement(root, "Header")
    ET.SubElement(ET.SubElement(header, "Sender"), "SenderName").text = book.publisher or "Qissa Audio"
    ET.SubElement(header, "SentDateTime").text = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    product = ET.SubElement(root, "Product")
    ET.SubElement(product, "RecordReference").text = f"qissa-{book.id}"
    ET.SubElement(product, "NotificationType").text = "03"
    ids = [("01", book.id)] + ([("15", book.isbn.replace("-", ""))] if book.isbn else [])
    for kind, value in ids:
        pid = ET.SubElement(product, "ProductIdentifier")
        ET.SubElement(pid, "ProductIDType").text = kind
        ET.SubElement(pid, "IDValue").text = value
    detail = ET.SubElement(product, "DescriptiveDetail")
    ET.SubElement(detail, "ProductComposition").text = "00"
    ET.SubElement(detail, "ProductForm").text = "AJ"  # downloadable audio file
    ET.SubElement(detail, "ProductFormDetail").text = "A103"  # MP3
    title_detail = ET.SubElement(detail, "TitleDetail")
    ET.SubElement(title_detail, "TitleType").text = "01"
    title = ET.SubElement(title_detail, "TitleElement")
    ET.SubElement(title, "TitleElementLevel").text = "01"
    ET.SubElement(title, "TitleText").text = book.title or book.id
    for seq, (role, name) in enumerate(
        [(r, n) for r, n in (("A01", book.author), ("E07", book.narrator)) if n], start=1
    ):
        contributor = ET.SubElement(detail, "Contributor")
        ET.SubElement(contributor, "SequenceNumber").text = str(seq)
        ET.SubElement(contributor, "ContributorRole").text = role  # A01 author, E07 read by
        ET.SubElement(contributor, "PersonName").text = name
    language = ET.SubElement(detail, "Language")
    ET.SubElement(language, "LanguageRole").text = "01"
    ET.SubElement(language, "LanguageCode").text = (book.language or "en").split("-")[0].lower()
    extent = ET.SubElement(detail, "Extent")
    ET.SubElement(extent, "ExtentType").text = "09"  # duration
    ET.SubElement(extent, "ExtentValue").text = str(round(total_seconds / 60))
    ET.SubElement(extent, "ExtentUnit").text = "05"  # minutes
    if book.publisher:
        publisher = ET.SubElement(ET.SubElement(product, "PublishingDetail"), "Publisher")
        ET.SubElement(publisher, "PublishingRole").text = "01"
        ET.SubElement(publisher, "PublisherName").text = book.publisher
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def details_text(readiness: Readiness, total_seconds: float) -> str:
    book = readiness.book
    lines = [
        f"Title: {book.title or book.id}",
        f"Author: {book.author or ''}",
        f"Narrator: {book.narrator or ''}",
        f"Publisher: {book.publisher or ''}",
        f"Language: {book.language or 'en'}",
        f"ISBN: {book.isbn or ''}",
        f"Running time: {format_duration(total_seconds)}",
        f"Chapters: {len(readiness.chapters)}",
        "",
    ]
    for index, chapter in enumerate(readiness.chapters, start=1):
        length = format_duration(float(chapter.audio.duration_s))
        lines.append(f"{index:02d}  {length:>8}  {chapter_filename(index, chapter)}")
    return "\n".join(lines) + "\n"


def steps_text(readiness: Readiness) -> str:
    spec = readiness.retailer
    lines = [f"Submitting '{readiness.book.title or readiness.book.id}' to {spec.name}", ""]
    lines += [f"{n}. {step}" for n, step in enumerate(spec.steps, start=1)]
    lines += ["", f"Portal: {spec.portal_url}", "", spec.note, ""]
    if readiness.ready:
        lines.append(
            "This package passed Qissa's readiness check against the published requirements. Confirm them"
            " in the portal's current guide; they change from time to time."
        )
    else:
        failing = [c for c in readiness.checks if c.status == "fail"]
        lines += [
            f"WARNING: this package does not pass the readiness check ({len(failing)} failing)."
            f" {spec.name} may reject the book because:",
            "",
        ]
        for check in failing:
            lines.append(f"- {check.label}: {check.detail}")
            lines += [f"    {_chapter_label(ref)}: {ref.detail}" for ref in check.chapters]
        lines += ["", "Fix these and download the package again before submitting, if you can."]
    return "\n".join(lines) + "\n"


def _chapter_label(ref: ChapterRef) -> str:
    number = f"{ref.chapter_number:02d}" if ref.chapter_number is not None else "--"
    return f"{number} {ref.title}"


def build_package(readiness: Readiness, storage: LocalStorage, settings: Settings) -> Path:
    """Writes the zip to a temp file and returns its path. Blocking: run it in a thread.
    The caller deletes the file once it is sent. Needs at least one chapter."""
    if not readiness.chapters:
        raise PackageError("the book has no chapters")
    book = readiness.book
    folder = f"{book.id}-{readiness.retailer.slug}"
    out_dir = settings.audio_dir / "tmp"
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"package-{uuid.uuid4().hex}.zip"
    total = sum(float(c.audio.duration_s) for c in readiness.chapters)
    ffmpeg = settings.ffmpeg_path

    with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
        work = Path(tmp)
        # Cover as JPEG at full quality, whatever it was uploaded as.
        # A package downloaded despite failing checks may have no cover yet.
        extras: list[Path] = []
        cover_src = CoverStorage(settings.audio_dir).path_for(book.cover_key) if book.cover_key else None
        if cover_src is not None and cover_src.is_file():
            cover = work / "cover.jpg"
            _run(
                [ffmpeg, "-v", "error", "-y", "-i", str(cover_src), "-q:v", "1", "-frames:v", "1", str(cover)]
            )
            extras.append(cover)
        # Retail sample with a short fade at each end, encoded like the chapters.
        source, start, length = sample_source(readiness)
        sample = work / "sample.mp3"
        _run(
            [
                ffmpeg, "-v", "error", "-y", "-ss", f"{start:.2f}", "-t", f"{length:.2f}",
                "-i", str(storage.path_for(source.audio.storage_key)),
                "-af", f"afade=t=in:d=0.5,afade=t=out:st={max(0.0, length - 1.5):.2f}:d=1.5",
                "-ar", str(readiness.retailer.sample_rate_hz), "-c:a", "libmp3lame",
                "-b:a", f"{max(readiness.retailer.min_bitrate_kbps, 192)}k", str(sample),
            ]
        )  # fmt: skip
        extras.append(sample)

        manifest = {
            "book_id": book.id,
            "title": book.title,
            "retailer": readiness.retailer.name,
            "created_at": datetime.now(UTC).isoformat(),
            "running_time": format_duration(total),
            "passed_checks": readiness.ready,
            "files": [],
        }
        try:
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                for index, chapter in enumerate(readiness.chapters, start=1):
                    name = f"audio/{chapter_filename(index, chapter)}"
                    archive.write(storage.path_for(chapter.audio.storage_key), f"{folder}/{name}")
                    manifest["files"].append(
                        {
                            "path": name,
                            "chapter": index,
                            "title": chapter.upload.chapter_title,
                            "seconds": float(chapter.audio.duration_s),
                            "sha256": chapter.audio.sha256,
                        }
                    )
                for extra in extras:
                    archive.write(extra, f"{folder}/{extra.name}")
                    manifest["files"].append({"path": extra.name, "sha256": _sha256(extra)})
                archive.writestr(f"{folder}/metadata/onix.xml", onix(readiness, total))
                archive.writestr(f"{folder}/metadata/details.txt", details_text(readiness, total))
                archive.writestr(f"{folder}/UPLOAD-STEPS.txt", steps_text(readiness))
                archive.writestr(f"{folder}/manifest.json", json.dumps(manifest, indent=2))
        except BaseException:
            zip_path.unlink(missing_ok=True)
            raise
    return zip_path
