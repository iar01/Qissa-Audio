"""The "which one to keep" flow for two recordings of the same chapter."""

import asyncio

import httpx


async def upload(client: httpx.AsyncClient, fixture_bytes, name: str, **fields: str) -> dict:
    response = await client.post(
        "/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")}, data=fields
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def slot_conflict(client, fixture_bytes, first: str, second: str) -> tuple[dict, dict]:
    """Uploads two different recordings as chapter 1 of "river"."""
    original = await upload(client, fixture_bytes, first, book_id="river", chapter_number="1")
    retake = await upload(client, fixture_bytes, second, book_id="river", chapter_number="1")
    return original, retake


async def chapter_statuses(client) -> dict[str, str]:
    book = (await client.get("/api/books/river")).json()
    return {c["filename"]: c["status"] for c in book["chapters"]}


async def test_taken_chapter_opens_a_review_with_both_files(client, fixture_bytes) -> None:
    original, retake = await slot_conflict(client, fixture_bytes, "book_ch1.mp3", "good_192k_cbr.mp3")

    review_id = retake["review"]["review_id"]
    review = (await client.get(f"/api/reviews/{review_id}")).json()

    assert review["status"] == "open"
    assert review["reason"] == "chapter_slot_taken"
    assert review["chapter_number"] == 1
    assert review["new"]["upload_id"] == retake["upload_id"]
    assert review["existing"]["upload_id"] == original["upload_id"]
    # Both are test tones that break ACX's sound rules; book_ch1 also has the weaker format.
    assert review["recommended_keep"] == "new"
    assert review["recommendation_reason"] == "Higher quality score (6/10 against 1/10)."
    assert review["can_keep_both"] is False
    assert [r["review_id"] for r in (await client.get("/api/reviews")).json()] == [review_id]


async def test_keep_new_makes_it_the_chapter_file(client, fixture_bytes) -> None:
    _, retake = await slot_conflict(client, fixture_bytes, "book_ch1.mp3", "good_192k_cbr.mp3")
    review_id = retake["review"]["review_id"]

    response = await client.post(
        f"/api/reviews/{review_id}/resolve", json={"keep": "new", "resolved_by": "Sana"}
    )

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "resolved"
    assert body["decision"] == "new"
    assert body["resolved_by"] == "Sana"
    assert body["new"]["status"] == "active"
    assert body["existing"]["status"] == "superseded"
    # The book now shows only the chosen file; the old one is kept but hidden.
    assert await chapter_statuses(client) == {"good_192k_cbr.mp3": "active"}
    assert (await client.get("/api/reviews")).json() == []
    assert len((await client.get("/api/reviews?status=resolved")).json()) == 1


async def test_keep_existing_rejects_the_new_file(client, fixture_bytes) -> None:
    _, retake = await slot_conflict(client, fixture_bytes, "book_ch1.mp3", "book_ch2.mp3")

    body = (
        await client.post(f"/api/reviews/{retake['review']['review_id']}/resolve", json={"keep": "existing"})
    ).json()

    assert body["new"]["status"] == "rejected"
    assert body["existing"]["status"] == "active"
    assert await chapter_statuses(client) == {"book_ch1.mp3": "active"}


async def test_a_review_can_only_be_resolved_once(client, fixture_bytes) -> None:
    _, retake = await slot_conflict(client, fixture_bytes, "book_ch1.mp3", "book_ch2.mp3")
    url = f"/api/reviews/{retake['review']['review_id']}/resolve"

    await client.post(url, json={"keep": "existing"})
    again = await client.post(url, json={"keep": "new"})

    assert again.status_code == 409
    assert again.json()["error"]["code"] == "review_already_resolved"


async def test_two_people_choosing_at_once_cannot_both_win(client, fixture_bytes) -> None:
    _, retake = await slot_conflict(client, fixture_bytes, "book_ch1.mp3", "book_ch2.mp3")
    url = f"/api/reviews/{retake['review']['review_id']}/resolve"

    responses = await asyncio.gather(
        client.post(url, json={"keep": "new"}), client.post(url, json={"keep": "existing"})
    )

    assert sorted(r.status_code for r in responses) == [200, 409]
    assert list((await chapter_statuses(client)).values()) == ["active"]


async def test_keep_both_is_refused_for_the_same_chapter(client, fixture_bytes) -> None:
    _, retake = await slot_conflict(client, fixture_bytes, "book_ch1.mp3", "book_ch2.mp3")

    response = await client.post(
        f"/api/reviews/{retake['review']['review_id']}/resolve", json={"keep": "both"}
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "keep_both_not_allowed"


async def test_other_open_reviews_follow_the_newly_chosen_file(client, fixture_bytes) -> None:
    original = await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    second = await upload(client, fixture_bytes, "book_ch2.mp3", book_id="river", chapter_number="1")
    third = await upload(client, fixture_bytes, "book_ch3.mp3", book_id="river", chapter_number="1")
    assert third["review"]["required"] is True

    await client.post(f"/api/reviews/{second['review']['review_id']}/resolve", json={"keep": "new"})
    pending = (await client.get(f"/api/reviews/{third['review']['review_id']}")).json()

    # The third take is now compared with the second, which is the chapter's file.
    assert pending["existing"]["upload_id"] == second["upload_id"]
    assert pending["existing"]["upload_id"] != original["upload_id"]
    resolved = (
        await client.post(f"/api/reviews/{third['review']['review_id']}/resolve", json={"keep": "new"})
    ).json()
    assert resolved["existing"]["status"] == "superseded"
    assert await chapter_statuses(client) == {"book_ch3.mp3": "active"}


async def test_book_page_links_a_waiting_chapter_to_its_review(client, fixture_bytes) -> None:
    _, retake = await slot_conflict(client, fixture_bytes, "book_ch1.mp3", "book_ch2.mp3")

    chapters = (await client.get("/api/books/river")).json()["chapters"]

    waiting = next(c for c in chapters if c["status"] == "pending_review")
    assert waiting["review_id"] == retake["review"]["review_id"]
