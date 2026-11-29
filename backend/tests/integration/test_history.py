"""Upload history: every attempt, newest first, filters and cursor pagination."""

import httpx


async def upload(client: httpx.AsyncClient, fixture_bytes, name: str, **fields: str) -> dict:
    response = await client.post(
        "/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")}, data=fields
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_history_lists_every_attempt_newest_first(client, fixture_bytes) -> None:
    first = await upload(client, fixture_bytes, "good_192k_cbr.mp3")
    copy = await upload(client, fixture_bytes, "good_192k_cbr.mp3")  # exact duplicate
    other = await upload(client, fixture_bytes, "low_64k_22khz.mp3")

    page = (await client.get("/api/uploads")).json()

    assert [item["upload_id"] for item in page["items"]] == [
        other["upload_id"],
        copy["upload_id"],
        first["upload_id"],
    ]
    assert page["next_cursor"] is None
    # Each item is the same result the upload returned, including the duplicate's pointer.
    assert page["items"][1]["status"] == "duplicate"
    assert page["items"][1]["duplicate"]["original_upload_id"] == first["upload_id"]
    assert page["items"][1]["quality"] == first["quality"]


async def test_cursor_pages_through_without_gaps(client, fixture_bytes) -> None:
    names = ["good_192k_cbr.mp3", "low_64k_22khz.mp3", "vbr_44khz.mp3", "cbr_48khz.mp3", "book_short.mp3"]
    uploaded = [await upload(client, fixture_bytes, name) for name in names]

    seen, cursor = [], None
    while True:
        params = {"limit": "2", **({"cursor": cursor} if cursor else {})}
        page = (await client.get("/api/uploads", params=params)).json()
        assert len(page["items"]) <= 2
        seen += [item["upload_id"] for item in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break

    assert seen == [u["upload_id"] for u in reversed(uploaded)]


async def test_filters_by_book_and_status(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    taken = await upload(client, fixture_bytes, "book_ch2.mp3", book_id="river", chapter_number="1")
    await upload(client, fixture_bytes, "good_192k_cbr.mp3", book_id="hill")

    river = (await client.get("/api/uploads", params={"book_id": "river"})).json()["items"]
    waiting = (await client.get("/api/uploads", params={"status": "pending_review"})).json()["items"]

    assert {item["book_id"] for item in river} == {"river"}
    assert len(river) == 2
    assert [item["upload_id"] for item in waiting] == [taken["upload_id"]]
    assert waiting[0]["review"]["required"] is True
    assert waiting[0]["review"]["review_id"] == taken["review"]["review_id"]


async def test_a_decided_review_no_longer_needs_a_choice(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    taken = await upload(client, fixture_bytes, "book_ch2.mp3", book_id="river", chapter_number="1")
    await client.post(f"/api/reviews/{taken['review']['review_id']}/resolve", json={"keep": "existing"})

    item = (await client.get(f"/api/uploads/{taken['upload_id']}")).json()

    assert item["status"] == "rejected"
    assert item["review"]["required"] is False
    assert item["review"]["review_id"] == taken["review"]["review_id"]


async def test_bad_cursor_and_unknown_upload_are_clear_errors(client) -> None:
    bad = await client.get("/api/uploads", params={"cursor": "not-a-cursor"})
    missing = await client.get("/api/uploads/00000000-0000-0000-0000-000000000000")

    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "invalid_cursor"
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "upload_not_found"
