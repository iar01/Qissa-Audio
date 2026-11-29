"""Re-recorded takes: the same chapter read again, in a noisier room, at a higher pitch and a
faster pace, is caught and sent to review; a different chapter read by the same voice is not.

The fixtures are synthetic narration (espeak-ng): take_ch5 and take_ch5_reread read the same
text, take_ch6 reads another. Needs ffmpeg, which the Docker image has.
"""

import shutil

import httpx
import pytest

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


async def upload(client: httpx.AsyncClient, fixture_bytes, name: str, **fields: str) -> dict:
    response = await client.post(
        "/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")}, data=fields
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_the_same_chapter_read_again_is_caught_as_a_retake(client, fixture_bytes) -> None:
    first = await upload(client, fixture_bytes, "take_ch5.mp3", book_id="harbour", chapter_number="5")

    again = await upload(client, fixture_bytes, "take_ch5_reread.mp3", book_id="harbour", chapter_number="6")

    assert first["status"] == "active"
    # Under another chapter number, and a different recording: only the voice check can tell.
    assert again["status"] == "pending_review"
    assert again["duplicate"]["is_duplicate"] is False
    assert again["duplicate"]["match_type"] == "retake"
    assert again["duplicate"]["original_upload_id"] == first["upload_id"]
    assert again["duplicate"]["similarity"] >= 0.3

    review = (await client.get(f"/api/reviews/{again['review']['review_id']}")).json()
    assert review["match_type"] == "retake"
    assert review["reason"] == "near_duplicate"


async def test_a_retake_in_the_same_slot_is_a_retake_review(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "take_ch5.mp3", book_id="harbour", chapter_number="5")

    again = await upload(client, fixture_bytes, "take_ch5_reread.mp3", book_id="harbour", chapter_number="5")

    review = (await client.get(f"/api/reviews/{again['review']['review_id']}")).json()
    assert review["match_type"] == "retake"
    assert review["can_keep_both"] is False


async def test_a_different_chapter_in_the_same_voice_is_not_a_retake(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "take_ch5.mp3", book_id="harbour", chapter_number="5")

    other = await upload(client, fixture_bytes, "take_ch6.mp3", book_id="harbour", chapter_number="6")

    assert other["status"] == "active"
    assert other["duplicate"]["match_type"] is None
    assert other["review"]["required"] is False


async def test_take_matching_can_be_turned_off(app, client, fixture_bytes) -> None:
    app.state.settings.take_matching = False
    try:
        await upload(client, fixture_bytes, "take_ch5.mp3", book_id="harbour", chapter_number="5")
        again = await upload(
            client, fixture_bytes, "take_ch5_reread.mp3", book_id="harbour", chapter_number="6"
        )
    finally:
        app.state.settings.take_matching = True

    assert again["status"] == "active"
