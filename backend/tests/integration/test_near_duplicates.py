"""Near-duplicates: the same recording re-exported, or a revised version of a chapter, is caught
and sent to review with a comparison of where the files differ.

Needs fpcalc (Chromaprint). It is in the Docker image; run these with
`docker compose --profile test run --rm --build tests`.
"""

import shutil

import httpx
import pytest

pytestmark = pytest.mark.skipif(
    shutil.which("fpcalc") is None, reason="fpcalc (Chromaprint) is not installed"
)


async def upload(client: httpx.AsyncClient, fixture_bytes, name: str, **fields: str) -> dict:
    response = await client.post(
        "/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")}, data=fields
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_re_exported_chapter_is_a_near_duplicate(client, fixture_bytes) -> None:
    original = await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")

    retake = await upload(client, fixture_bytes, "book_ch1_retake.mp3", book_id="river", chapter_number="1")

    assert retake["status"] == "pending_review"
    assert retake["duplicate"]["is_duplicate"] is False  # not byte-for-byte
    assert retake["duplicate"]["match_type"] == "near"
    assert retake["duplicate"]["similarity"] >= 0.9
    assert retake["duplicate"]["original_upload_id"] == original["upload_id"]
    assert retake["review"]["reason"] == "near_duplicate"

    review = (await client.get(f"/api/reviews/{retake['review']['review_id']}")).json()
    assert review["match_type"] == "near"
    assert review["can_keep_both"] is False  # same chapter
    assert review["recommended_keep"] == "new"  # 128 kbps scores higher than 64 kbps


async def test_same_recording_under_another_chapter_number_is_caught(client, fixture_bytes) -> None:
    original = await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")

    retake = await upload(client, fixture_bytes, "book_ch1_retake.mp3", book_id="river", chapter_number="2")

    assert retake["status"] == "pending_review"
    assert retake["review"]["reason"] == "near_duplicate"
    review = (await client.get(f"/api/reviews/{retake['review']['review_id']}")).json()
    assert review["existing"]["upload_id"] == original["upload_id"]
    assert review["can_keep_both"] is True  # different chapters, so it may be a false match


async def test_keep_both_puts_each_file_in_its_own_chapter(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    retake = await upload(client, fixture_bytes, "book_ch1_retake.mp3", book_id="river", chapter_number="2")

    body = (
        await client.post(f"/api/reviews/{retake['review']['review_id']}/resolve", json={"keep": "both"})
    ).json()

    assert body["new"]["status"] == "active"
    assert body["existing"]["status"] == "active"
    book = (await client.get("/api/books/river")).json()
    assert [(c["chapter_number"], c["status"]) for c in book["chapters"]] == [(1, "active"), (2, "active")]


async def test_different_recordings_in_one_book_are_not_matched(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")

    second = await upload(client, fixture_bytes, "book_ch2.mp3", book_id="river", chapter_number="2")

    assert second["status"] == "active"
    assert second["duplicate"]["match_type"] is None
    assert second["review"]["required"] is False


async def test_matching_is_limited_to_the_same_book(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")

    other_book = await upload(
        client, fixture_bytes, "book_ch1_retake.mp3", book_id="hill", chapter_number="1"
    )

    assert other_book["status"] == "active"
    assert other_book["duplicate"]["match_type"] is None


async def test_revised_chapter_shows_what_changed(client, fixture_bytes) -> None:
    """book_ch4_revised.mp3 is chapter 4 with 4 seconds re-recorded at 0:12 and 6 seconds added
    at the end (see scripts/make_fixtures.sh)."""
    original = await upload(client, fixture_bytes, "book_ch4.mp3", book_id="river", chapter_number="4")

    revised = await upload(client, fixture_bytes, "book_ch4_revised.mp3", book_id="river", chapter_number="4")

    assert revised["status"] == "pending_review"
    assert revised["duplicate"]["match_type"] == "partial"
    assert 0.7 <= revised["duplicate"]["similarity"] < 0.95
    assert revised["duplicate"]["original_upload_id"] == original["upload_id"]

    review = (await client.get(f"/api/reviews/{revised['review']['review_id']}")).json()
    assert review["match_type"] == "partial"
    comparison = review["comparison"]
    assert comparison["old_seconds"] == pytest.approx(30, abs=0.5)
    assert comparison["new_seconds"] == pytest.approx(36, abs=0.5)
    assert [s["kind"] for s in comparison["segments"]] == ["same", "changed", "same", "added"]
    changed, added = comparison["segments"][1], comparison["segments"][3]
    assert changed["old_start"] == pytest.approx(12, abs=1)
    assert changed["old_end"] == pytest.approx(16, abs=1)
    assert added["new_end"] - added["new_start"] == pytest.approx(6, abs=1)


async def test_different_file_for_a_taken_chapter_still_shows_the_comparison(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")

    other = await upload(client, fixture_bytes, "book_ch2.mp3", book_id="river", chapter_number="1")

    assert other["review"]["reason"] == "chapter_slot_taken"
    review = (await client.get(f"/api/reviews/{other['review']['review_id']}")).json()
    assert review["comparison"]["match_ratio"] < 0.7
    assert review["match_type"] is None
