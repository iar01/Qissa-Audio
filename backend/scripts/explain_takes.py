"""Why two chapters of a book were or were not flagged as the same text read again.

For every chapter file of the book, prints its length and how much speech the take matcher
found, then compares every pair the way the background step does and prints the similarity
(flagged at RETAKE_THRESHOLD and above) or why the pair was not compared.

    docker compose exec api python scripts/explain_takes.py <book-id>
"""

import asyncio
import sys
from itertools import combinations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.analysis.voice import MAX_PACE_RATIO, MIN_STEPS, compare, features_for
from app.config import get_settings
from app.db.models import AudioFile, DuplicateReview, Upload
from app.db.session import create_engine, create_sessionmaker
from app.storage import LocalStorage


async def main(book_id: str) -> None:
    settings = get_settings()
    engine = create_engine(settings)
    storage = LocalStorage(settings.audio_dir)
    print(f"take_matching={settings.take_matching}  retake_threshold={settings.retake_threshold}")
    async with create_sessionmaker(engine)() as session:
        rows = (
            await session.execute(
                select(Upload, AudioFile)
                .join(AudioFile, AudioFile.id == Upload.audio_file_id)
                .where(Upload.book_id == book_id)
                .order_by(Upload.created_at)
            )
        ).all()
        if not rows:
            print(f"No uploads in book '{book_id}'. Check the ID in the book page's address.")
            return
        reviews = (
            await session.scalars(
                select(DuplicateReview).where(DuplicateReview.new_upload_id.in_([u.id for u, _ in rows]))
            )
        ).all()
        by_new = {r.new_upload_id: r for r in reviews}

        files = []
        print("\nFiles, oldest first:")
        for upload, audio in rows:
            feats = features_for(storage.path_for(audio.storage_key), settings.ffmpeg_path)
            review = by_new.get(upload.id)
            notes = []
            if upload.replaces_upload_id:
                notes.append("addition to a chapter (duplicate checks skipped)")
            if review:
                notes.append(f"review: {review.reason}/{review.match_type} ({review.status})")
            print(
                f"  {str(upload.id)[:8]}  ch {upload.chapter_number}  {upload.status:<14}"
                f" {float(audio.duration_s):7.1f} s audio  {feats.speech_seconds:7.1f} s speech"
                f"  {upload.chapter_title or upload.original_filename}"
                + (f"  [{'; '.join(notes)}]" if notes else "")
            )
            files.append((upload, audio, feats))

        print("\nPairs:")
        for (u1, a1, f1), (u2, a2, f2) in combinations(files, 2):
            label = f"  {str(u1.id)[:8]} vs {str(u2.id)[:8]}: "
            if a1.id == a2.id:
                print(label + "the same file (exact duplicate)")
                continue
            if min(len(f1.steps), len(f2.steps)) < MIN_STEPS:
                print(label + f"not compared: under {MIN_STEPS / 10:.0f} s of speech found in one of them")
                continue
            match = compare(f1, f2)
            if match is None:
                print(label + f"not compared: speech times differ by more than {MAX_PACE_RATIO}x")
                continue
            verdict = "FLAGGED" if match.similarity >= settings.retake_threshold else "below threshold"
            print(label + f"similarity {match.similarity:.2f} ({verdict}), pace ratio {match.pace_ratio:.2f}")
        print(
            "\nOnly files that are active when a new one is checked are compared with it; a file that"
            " was already superseded or rejected at that time is not."
        )
    await engine.dispose()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python scripts/explain_takes.py <book-id>")
    asyncio.run(main(sys.argv[1]))
