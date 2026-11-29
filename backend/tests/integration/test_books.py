"""Books list, a book's chapters, and audio playback."""

import httpx


async def upload(client: httpx.AsyncClient, fixture_bytes, name: str, **fields: str) -> dict:
    response = await client.post(
        "/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")}, data=fields
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def test_books_list_summarises_each_book(client, fixture_bytes) -> None:
    await upload(
        client, fixture_bytes, "book_ch1.mp3", book_id="river", book_title="The River", chapter_number="1"
    )
    await upload(
        client, fixture_bytes, "book_ch2.mp3", book_id="river", book_title="The River", chapter_number="2"
    )
    await upload(client, fixture_bytes, "good_192k_cbr.mp3", book_id="hill", chapter_number="1")
    await upload(client, fixture_bytes, "cbr_48khz.mp3")  # no book: not listed

    books = (await client.get("/api/books")).json()

    assert [b["book_id"] for b in books] == ["hill", "river"]  # most recent first
    river = books[1]
    assert river["title"] == "The River"
    assert river["chapter_count"] == 2
    assert 40 < river["total_duration_s"] < 42
    assert river["total_duration"] == "0:41"
    assert river["needs_attention"] == 2  # both chapters are 64 kbps
    assert river["pending_reviews"] == 0


async def test_book_detail_lists_chapters_in_reading_order(client, fixture_bytes) -> None:
    await upload(
        client, fixture_bytes, "book_ch2.mp3", book_id="river", chapter_number="2", chapter_title="Two"
    )
    await upload(
        client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1", chapter_title="One"
    )
    await upload(client, fixture_bytes, "book_ch3.mp3", book_id="river", chapter_number="1")  # slot taken

    book = (await client.get("/api/books/river")).json()

    chapters = [(c["chapter_number"], c["chapter_title"], c["status"]) for c in book["chapters"]]
    assert chapters == [(1, "One", "active"), (1, None, "pending_review"), (2, "Two", "active")]
    assert book["chapters"][0]["audio_url"].endswith("/audio")
    # The file waiting for a choice names the chapter it clashes with.
    one, waiting, two = book["chapters"]
    assert waiting["matches"]["upload_id"] == one["upload_id"]
    assert waiting["matches"]["chapter_number"] == 1
    assert waiting["matches"]["chapter_title"] == "One"
    assert waiting["matches"]["reason"] == "chapter_slot_taken"
    assert one["matches"] is None and two["matches"] is None


async def test_a_duplicate_names_the_chapter_it_copies(client, fixture_bytes) -> None:
    await upload(
        client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1", chapter_title="One"
    )

    again = await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="2")

    assert again["duplicate"]["match_type"] == "exact"
    assert again["duplicate"]["original_chapter_number"] == 1
    assert again["duplicate"]["original_chapter_title"] == "One"


async def test_a_chapter_can_be_renamed(client, fixture_bytes) -> None:
    created = await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    path = f"/api/books/river/chapters/{created['upload_id']}"

    renamed = await client.patch(path, json={"chapter_title": "  The Ford  "})
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["chapters"][0]["chapter_title"] == "The Ford"

    cleared = await client.patch(path, json={"chapter_title": ""})
    assert cleared.json()["chapters"][0]["chapter_title"] is None

    elsewhere = await client.patch(
        f"/api/books/hill/chapters/{created['upload_id']}", json={"chapter_title": "X"}
    )
    assert elsewhere.status_code == 404


async def test_audio_streams_with_range_support(client, fixture_bytes) -> None:
    created = await upload(client, fixture_bytes, "good_192k_cbr.mp3")
    url = f"/api/uploads/{created['upload_id']}/audio"

    full = await client.get(url)
    assert full.status_code == 200
    assert full.headers["content-type"] == "audio/mpeg"
    assert full.content == fixture_bytes("good_192k_cbr.mp3")

    part = await client.get(url, headers={"Range": "bytes=0-99"})
    assert part.status_code == 206
    assert len(part.content) == 100


async def test_exact_copy_does_not_create_the_book_it_was_sent_to(client, fixture_bytes) -> None:
    files = {"file": ("ch1.mp3", fixture_bytes("book_ch1.mp3"), "audio/mpeg")}
    await client.post("/api/upload", files=files, data={"book_id": "first-book", "chapter_number": "1"})

    copy = await client.post(
        "/api/upload", files=files, data={"book_id": "second-book", "book_title": "Second book"}
    )

    assert copy.json()["duplicate"]["is_duplicate"] is True
    assert copy.json()["book_title"] == "Second book"
    assert (await client.get("/api/books/second-book")).status_code == 404
    assert [b["book_id"] for b in (await client.get("/api/books")).json()] == ["first-book"]


async def test_isbn_and_language_are_checked(client) -> None:
    book_id = (await client.post("/api/books", json={"title": "The Ford"})).json()["book_id"]

    saved = await client.patch(f"/api/books/{book_id}", json={"isbn": "9780306406157", "language": "ur"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["isbn"] == "978-0-3064-0615-7"
    assert saved.json()["language"] == "ur"

    typo = await client.patch(f"/api/books/{book_id}", json={"isbn": "9780306406158"})
    assert typo.status_code == 422
    assert typo.json()["error"]["code"] == "invalid_isbn"

    unknown = await client.patch(f"/api/books/{book_id}", json={"language": "xx"})
    assert unknown.status_code == 422

    languages = (await client.get("/api/languages")).json()
    assert languages[0] == {"code": "en", "name": "English"}


async def test_the_book_list_comes_in_pages_with_a_total(client) -> None:
    for n in range(5):
        await client.post("/api/books", json={"title": f"Volume {n}"})

    first = await client.get("/api/books", params={"sort": "title", "limit": 2})
    last = await client.get("/api/books", params={"sort": "title", "limit": 2, "offset": 4})
    past_the_end = await client.get("/api/books", params={"limit": 2, "offset": 50})

    assert [b["title"] for b in first.json()] == ["Volume 0", "Volume 1"]
    assert first.headers["x-total-count"] == "5"
    assert first.headers["link"] == '</api/books?sort=title&limit=2&offset=2>; rel="next"'
    assert [b["title"] for b in last.json()] == ["Volume 4"]
    assert "link" not in last.headers
    assert past_the_end.json() == []
    assert past_the_end.headers["x-total-count"] == "5"
    assert (await client.get("/api/books", params={"limit": 501})).status_code == 422
