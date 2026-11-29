"""Upload flow against the real app and a real Postgres."""

import asyncio
import hashlib

import httpx
from fastapi import FastAPI
from sqlalchemy import func, select

from app.db.models import AudioFile, Upload


async def post_mp3(client: httpx.AsyncClient, filename: str, data: bytes, **fields: str) -> httpx.Response:
    return await client.post(
        "/api/upload",
        files={"file": (filename, data, "audio/mpeg")},
        data=fields,
    )


async def count(app: FastAPI, model) -> int:
    async with app.state.sessionmaker() as session:
        return await session.scalar(select(func.count()).select_from(model))


async def test_upload_returns_analysis_and_stores_the_file(client, app, fixture_bytes) -> None:
    data = fixture_bytes("good_192k_cbr.mp3")

    response = await post_mp3(client, "chapter-01.mp3", data, book_id="the-silent-river", chapter_number="1")

    assert response.status_code == 201
    body = response.json()
    assert body["filename"] == "chapter-01.mp3"
    assert body["status"] == "active"
    assert body["chapter_number"] == 1
    assert body["sha256"] == hashlib.sha256(data).hexdigest()
    assert 5.9 < body["duration"]["seconds"] < 6.2
    assert body["duration"]["formatted"] == "0:06"
    assert body["duration"]["is_outlier"] is False
    # The format is perfect (10 points), but the test tone has no room tone and a noise floor
    # near -23 dB: two of ACX's sound rules broken, two points each.
    assert body["quality"]["sound_checked"] is True
    assert body["quality"]["score"] == 6
    assert body["quality"]["meets_retail_spec"] is False
    issues = " ".join(body["quality"]["issues"])
    assert "Noise floor" in issues
    assert "Room tone" in issues
    assert body["quality"]["signals"]["bitrate_kbps"] == 192
    assert body["duplicate"] == {
        "is_duplicate": False,
        "match_type": None,
        "similarity": None,
        "original_upload_id": None,
        "original_filename": None,
        "original_uploaded_at": None,
        "original_chapter_number": None,
        "original_chapter_title": None,
        "original_book_id": None,
        "original_book_title": None,
    }

    sha = body["sha256"]
    stored = app.state.settings.audio_dir / sha[:2] / sha[2:4] / f"{sha}.mp3"
    assert stored.read_bytes() == data


async def test_without_a_book_the_score_covers_the_format_only(client, fixture_bytes) -> None:
    # Sound levels are measured in the background step, which only chapters of a book go through.
    body = (await post_mp3(client, "loose.mp3", fixture_bytes("good_192k_cbr.mp3"))).json()

    assert body["quality"]["sound_checked"] is False
    assert body["quality"]["score"] == 10
    assert body["quality"]["meets_retail_spec"] is True


async def test_a_copy_with_only_its_tags_changed_is_an_exact_duplicate(client, app, fixture_bytes) -> None:
    data = fixture_bytes("good_192k_cbr.mp3")
    first = await post_mp3(client, "chapter-01.mp3", data)

    # The same audio, re-tagged: a new ID3v2 title in front and an ID3v1 tag at the end.
    frame = b"TIT2" + (1 + 9).to_bytes(4, "big") + b"\x00\x00" + b"\x00Retagged!"
    id3v2 = b"ID3\x03\x00\x00" + bytes([0, 0, 0, len(frame)]) + frame
    id3v1 = b"TAG" + b"Retagged".ljust(125, b"\x00")
    retagged = id3v2 + data + id3v1
    second = await post_mp3(client, "chapter-01-final.mp3", retagged)

    assert first.status_code == 201
    assert second.status_code == 200
    body = second.json()
    assert body["status"] == "duplicate"
    assert body["duplicate"]["is_duplicate"] is True
    assert body["duplicate"]["match_type"] == "exact"
    assert body["duplicate"]["original_upload_id"] == first.json()["upload_id"]
    assert body["duplicate"]["original_filename"] == "chapter-01.mp3"
    assert await count(app, AudioFile) == 1  # stored once
    assert await count(app, Upload) == 2  # both attempts recorded

    # The re-tagged copy is not kept on disk; the first file is.
    def stored(sha: str):
        return app.state.settings.audio_dir / sha[:2] / sha[2:4] / f"{sha}.mp3"

    assert stored(first.json()["sha256"]).exists()
    assert not stored(hashlib.sha256(retagged).hexdigest()).exists()


async def test_parallel_identical_uploads_create_exactly_one_original(client, app, fixture_bytes) -> None:
    data = fixture_bytes("good_192k_cbr.mp3")

    responses = await asyncio.gather(*(post_mp3(client, f"copy-{i}.mp3", data) for i in range(10)))

    codes = sorted(r.status_code for r in responses)
    assert codes == [200] * 9 + [201]
    originals = {r.json()["duplicate"]["original_upload_id"] for r in responses if r.status_code == 200}
    created = next(r.json()["upload_id"] for r in responses if r.status_code == 201)
    assert originals == {created}
    assert await count(app, AudioFile) == 1


async def test_text_file_renamed_to_mp3_is_rejected(client, app, fixture_bytes) -> None:
    response = await post_mp3(client, "chapter.mp3", fixture_bytes("not_audio.mp3"))

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "not_mp3"
    assert await count(app, AudioFile) == 0
    # Nothing left behind. (tmp/packages holds prepared delivery packages from other tests.)
    assert [p for p in (app.state.settings.audio_dir / "tmp").iterdir() if p.name != "packages"] == []


async def test_low_quality_file_is_scored_and_explained(client, fixture_bytes) -> None:
    body = (await post_mp3(client, "phone-recording.mp3", fixture_bytes("low_64k_22khz.mp3"))).json()

    assert body["quality"]["score"] <= 5
    assert body["quality"]["meets_retail_spec"] is False
    issues = " ".join(body["quality"]["issues"])
    assert "64 kbps" in issues
    assert "22.05 kHz" in issues


async def test_short_chapter_is_flagged_against_the_rest_of_its_book(client, fixture_bytes) -> None:
    for n, name in enumerate(["book_ch1.mp3", "book_ch2.mp3", "book_ch3.mp3"], start=1):
        ok = await post_mp3(client, name, fixture_bytes(name), book_id="river", chapter_number=str(n))
        assert ok.json()["duration"]["is_outlier"] is False

    response = await post_mp3(
        client, "ch4.mp3", fixture_bytes("book_short.mp3"), book_id="river", chapter_number="4"
    )

    duration = response.json()["duration"]
    assert duration["is_outlier"] is True
    assert duration["outlier_reason"] == "Much shorter than this book's other chapters (median 0:20)."


async def test_second_recording_for_a_taken_chapter_waits_for_a_choice(client, fixture_bytes) -> None:
    await post_mp3(client, "ch1.mp3", fixture_bytes("book_ch1.mp3"), book_id="river", chapter_number="1")

    response = await post_mp3(
        client, "ch1-retake.mp3", fixture_bytes("book_ch2.mp3"), book_id="river", chapter_number="1"
    )

    body = response.json()
    assert response.status_code == 201
    assert body["status"] == "pending_review"
    assert body["review"]["required"] is True
    assert body["review"]["reason"] == "chapter_slot_taken"
    assert body["review"]["review_id"] is not None
    assert body["review"]["recommended_keep"] == "new"  # same quality, newer take


async def test_oversized_upload_is_refused_before_reading_it(client, app) -> None:
    limit = app.state.settings.max_upload_bytes
    response = await post_mp3(client, "huge.mp3", b"\0" * (limit + 200_000))

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"


async def test_invalid_book_id_is_a_validation_error(client, fixture_bytes) -> None:
    response = await post_mp3(client, "a.mp3", fixture_bytes("good_192k_cbr.mp3"), book_id="Hello World")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


async def test_a_copy_for_another_book_is_refused_unless_meant(client, app, fixture_bytes) -> None:
    data = fixture_bytes("good_192k_cbr.mp3")
    await client.post("/api/books", json={"title": "Omnibus", "book_id": "omnibus"})
    first = await post_mp3(client, "credits.mp3", data, book_id="the-silent-river", chapter_number="1")

    # The same audio sent to another book: almost always the wrong file, so it is not added.
    refused = await post_mp3(client, "credits.mp3", data, book_id="omnibus", chapter_number="1")
    # Sent again on purpose: it becomes the omnibus's chapter too, with the file stored once.
    shared = await post_mp3(
        client, "credits.mp3", data, book_id="omnibus", chapter_number="1", allow_other_book="true"
    )
    # Once it is in the omnibus, another copy for the omnibus is an ordinary duplicate.
    again = await post_mp3(client, "credits.mp3", data, book_id="omnibus", allow_other_book="true")

    assert refused.status_code == 200
    duplicate = refused.json()["duplicate"]
    assert duplicate["is_duplicate"] is True
    assert duplicate["original_upload_id"] == first.json()["upload_id"]
    assert duplicate["original_book_id"] == "the-silent-river"
    assert duplicate["original_book_title"] == "the-silent-river"  # created by the upload, no title
    assert refused.json()["status"] == "duplicate"

    assert shared.status_code == 201
    assert shared.json()["status"] == "active"
    assert shared.json()["duplicate"]["is_duplicate"] is False
    assert await count(app, AudioFile) == 1
    chapters = (await client.get("/api/books/omnibus")).json()["chapters"]
    assert [(c["chapter_number"], c["status"]) for c in chapters] == [(1, "active")]
    river = (await client.get("/api/books/the-silent-river")).json()["chapters"]
    assert [c["status"] for c in river] == ["active"]

    assert again.status_code == 200
    assert again.json()["status"] == "duplicate"
    assert again.json()["duplicate"]["original_book_id"] == "the-silent-river"
