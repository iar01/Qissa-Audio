"""The storage cleanup (app/services/cleanup.py): stray files go, anything in use stays."""

import os
import time
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI
from sqlalchemy import select, text

from app.db.models import AudioFile, Upload
from app.services.cleanup import Cleanup

TWO_HOURS_AGO = time.time() - 7200


async def upload(client: httpx.AsyncClient, fixture_bytes, name: str, chapter: int) -> str:
    response = await client.post(
        "/api/upload",
        files={"file": (name, fixture_bytes(name), "audio/mpeg")},
        data={"book_id": "river", "book_title": "The River", "chapter_number": str(chapter)},
    )
    assert response.status_code == 201, response.text
    return response.json()["upload_id"]


async def stored_path(app: FastAPI, upload_id: str) -> Path:
    async with app.state.sessionmaker() as session:
        key = await session.scalar(
            select(AudioFile.storage_key).join(Upload).where(Upload.id == uuid.UUID(upload_id))
        )
    return app.state.settings.audio_dir / key


def make_file(path: Path, *, old: bool) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 100)
    if old:
        os.utime(path, (TWO_HOURS_AGO, TWO_HOURS_AGO))
    return path


async def retire(app: FastAPI, upload_id: str, *, days_ago: int) -> None:
    """Marks a chapter superseded, as if it was replaced that many days ago."""
    async with app.state.engine.begin() as conn:
        await conn.execute(text("UPDATE uploads SET status = 'superseded' WHERE id = :id"), {"id": upload_id})
        # A separate update: the trigger only sets the time when the status itself changes.
        await conn.execute(
            text("UPDATE uploads SET status_changed_at = now() - make_interval(days => :d) WHERE id = :id"),
            {"id": upload_id, "d": days_ago},
        )


async def test_stray_files_go_and_files_in_use_stay(app: FastAPI, client, fixture_bytes) -> None:
    root: Path = app.state.settings.audio_dir
    chapter = await stored_path(app, await upload(client, fixture_bytes, "book_ch1.mp3", 1))
    os.utime(chapter, (TWO_HOURS_AGO, TWO_HOURS_AGO))  # old, but a row points to it

    old_orphan = make_file(root / "ff" / "ee" / f"ffee{'0' * 60}.mp3", old=True)
    new_orphan = make_file(root / "ff" / "ee" / f"ffee{'1' * 60}.mp3", old=False)
    old_part = make_file(root / "tmp" / "dead-upload.part", old=True)
    new_part = make_file(root / "tmp" / "live-upload.part", old=False)
    old_package = make_file(root / "tmp" / "packages" / "abc--river-acx.zip", old=True)
    old_cover = make_file(root / "covers" / f"{'a' * 64}.jpg", old=True)
    gone_recording = make_file(root / "recordings" / str(uuid.uuid4()) / "0000-000000.part", old=True)
    os.utime(gone_recording.parent, (TWO_HOURS_AGO, TWO_HOURS_AGO))

    report = await Cleanup(app.state.sessionmaker, app.state.settings).run()

    assert chapter.exists()
    assert new_orphan.exists() and new_part.exists()
    for path in (old_orphan, old_part, old_package, old_cover):
        assert not path.exists(), path
    assert not gone_recording.parent.exists()
    assert report.covers >= 1 and report.recording_folders >= 1 and report.temp_entries >= 2
    assert report.freed_bytes >= 500
    # The audio folder is shared by the whole test run: leave nothing behind for other tests.
    new_orphan.unlink()
    new_part.unlink()

    response = await client.get("/api/books/river")
    assert response.status_code == 200
    assert len(response.json()["chapters"]) == 1


async def test_chapters_replaced_long_ago_are_deleted(app: FastAPI, client, fixture_bytes) -> None:
    long_ago = await upload(client, fixture_bytes, "book_ch1.mp3", 1)
    recent = await upload(client, fixture_bytes, "book_ch2.mp3", 2)
    active = await upload(client, fixture_bytes, "book_ch3.mp3", 3)
    long_ago_path = await stored_path(app, long_ago)
    await retire(app, long_ago, days_ago=40)
    await retire(app, recent, days_ago=2)

    report = await Cleanup(app.state.sessionmaker, app.state.settings).run()

    assert report.retired_uploads == 1
    assert report.book_ids == {"river"}
    assert not long_ago_path.exists()
    async with app.state.sessionmaker() as session:
        left = set(map(str, await session.scalars(select(Upload.id))))
    assert left == {recent, active}


async def test_retention_zero_keeps_replaced_chapters(app: FastAPI, client, fixture_bytes) -> None:
    upload_id = await upload(client, fixture_bytes, "book_ch1.mp3", 1)
    await retire(app, upload_id, days_ago=400)
    settings = app.state.settings.model_copy(update={"retired_retention_days": 0})

    report = await Cleanup(app.state.sessionmaker, settings).run()

    assert report.retired_uploads == 0
    assert (await stored_path(app, upload_id)).exists()


async def test_dry_run_counts_without_removing(app: FastAPI, client, fixture_bytes) -> None:
    upload_id = await upload(client, fixture_bytes, "book_ch1.mp3", 1)
    path = await stored_path(app, upload_id)
    await retire(app, upload_id, days_ago=40)
    orphan = make_file(app.state.settings.audio_dir / "ff" / "ee" / f"ffee{'2' * 60}.mp3", old=True)

    report = await Cleanup(app.state.sessionmaker, app.state.settings).run(dry_run=True)

    assert report.dry_run
    assert report.retired_uploads == 1
    assert report.audio_files >= 2  # the replaced chapter's file and the orphan
    assert path.exists() and orphan.exists()


async def test_status_change_sets_the_time(app: FastAPI, client, fixture_bytes) -> None:
    upload_id = await upload(client, fixture_bytes, "book_ch1.mp3", 1)
    async with app.state.engine.begin() as conn:
        await conn.execute(
            text("UPDATE uploads SET status_changed_at = now() - interval '9 days' WHERE id = :id"),
            {"id": upload_id},
        )
        await conn.execute(text("UPDATE uploads SET status = 'rejected' WHERE id = :id"), {"id": upload_id})
        age = await conn.scalar(
            text("SELECT now() - status_changed_at < interval '1 minute' FROM uploads WHERE id = :id"),
            {"id": upload_id},
        )
    assert age is True
