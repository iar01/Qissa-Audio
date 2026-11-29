"""Books created ahead of uploads, edited later, searched and ordered."""

import httpx

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


async def upload(client: httpx.AsyncClient, fixture_bytes, name: str, **fields: str) -> dict:
    response = await client.post(
        "/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")}, data=fields
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def new_book(client: httpx.AsyncClient, **body) -> dict:
    response = await client.post("/api/books", json=body)
    assert response.status_code == 201, response.text
    return response.json()


async def test_a_book_needs_only_a_title(client) -> None:
    book = await new_book(client, title="The Silent River")

    assert book["book_id"] == "the-silent-river"
    assert book["chapter_count"] == 0
    assert book["next_chapter_number"] == 1
    assert book["last_upload_at"] is None
    detail = (await client.get("/api/books/the-silent-river")).json()
    assert detail["chapters"] == []
    assert [b["book_id"] for b in (await client.get("/api/books")).json()] == ["the-silent-river"]


async def test_the_same_book_id_cannot_be_created_twice(client) -> None:
    await new_book(client, title="River")
    response = await client.post("/api/books", json={"title": "River"})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "book_exists"


async def test_chapters_added_later_continue_the_numbering(client, fixture_bytes) -> None:
    await new_book(client, title="River")
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    await upload(client, fixture_bytes, "book_ch2.mp3", book_id="river", chapter_number="2")

    book = (await client.get("/api/books/river")).json()

    assert book["title"] == "River"
    assert book["chapter_count"] == 2
    assert book["next_chapter_number"] == 3


async def test_an_upload_title_does_not_rename_a_titled_book(client, fixture_bytes) -> None:
    await new_book(client, title="The River")
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="the-river", book_title="Typo Rivr")

    assert (await client.get("/api/books/the-river")).json()["title"] == "The River"


async def test_find_books_by_author_or_title(client) -> None:
    await new_book(client, title="Night Garden", author="Amna Rafiq")
    await new_book(client, title="Salt Roads", author="amna rafiq")
    await new_book(client, title="Glass Hours", author="Omar Siddiqui")

    by_author = (await client.get("/api/books", params={"author": "AMNA RAFIQ", "sort": "title"})).json()
    by_text = (await client.get("/api/books", params={"q": "siddiq"})).json()
    authors = (await client.get("/api/authors")).json()

    assert [b["title"] for b in by_author] == ["Night Garden", "Salt Roads"]
    assert [b["title"] for b in by_text] == ["Glass Hours"]
    assert [(a["name"].lower(), a["book_count"]) for a in authors] == [
        ("amna rafiq", 2),
        ("omar siddiqui", 1),
    ]


async def test_cover_upload_and_removal(client) -> None:
    await new_book(client, title="River")

    with_cover = await client.put("/api/books/river/cover", files={"file": ("c.png", PNG, "image/png")})
    assert with_cover.status_code == 200
    url = with_cover.json()["cover_url"]
    image = await client.get(url)
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content == PNG

    removed = (await client.delete("/api/books/river/cover")).json()
    assert removed["cover_url"] is None


async def test_a_cover_must_be_an_image(client) -> None:
    await new_book(client, title="River")

    response = await client.put(
        "/api/books/river/cover", files={"file": ("c.png", b"not an image", "image/png")}
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "not_an_image"


async def test_an_author_gets_a_page_with_details(client) -> None:
    await new_book(client, title="Night Garden", author="Amna Rafiq")
    await new_book(client, title="Salt Roads", author="amna rafiq")

    book = (await client.get("/api/books/night-garden")).json()
    assert book["author_id"] == "amna-rafiq"

    edited = await client.patch(
        "/api/authors/amna-rafiq", json={"bio": "Writes about Lahore.", "website": "https://example.com"}
    )
    assert edited.status_code == 200
    author = (await client.get("/api/authors/amna-rafiq")).json()
    assert author["bio"] == "Writes about Lahore."
    assert author["website"] == "https://example.com"
    assert [b["title"] for b in author["books"]] == ["Night Garden", "Salt Roads"]


async def test_renaming_an_author_updates_their_books(client) -> None:
    await new_book(client, title="Night Garden", author="Amna Rafik")

    await client.patch("/api/authors/amna-rafik", json={"name": "Amna Rafiq"})

    assert (await client.get("/api/books/night-garden")).json()["author"] == "Amna Rafiq"


async def test_a_website_must_be_a_link(client) -> None:
    await new_book(client, title="Night Garden", author="Amna Rafiq")

    response = await client.patch("/api/authors/amna-rafiq", json={"website": "not a link"})

    assert response.status_code == 422


async def test_chapters_can_be_rearranged(client, fixture_bytes) -> None:
    one = await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    two = await upload(client, fixture_bytes, "book_ch2.mp3", book_id="river", chapter_number="2")
    three = await upload(client, fixture_bytes, "book_ch3.mp3", book_id="river", chapter_number="3")

    response = await client.put(
        "/api/books/river/chapters/order",
        json={"upload_ids": [three["upload_id"], one["upload_id"], two["upload_id"]]},
    )

    assert response.status_code == 200
    chapters = [(c["chapter_number"], c["upload_id"]) for c in response.json()["chapters"]]
    assert chapters == [(1, three["upload_id"]), (2, one["upload_id"]), (3, two["upload_id"])]


async def test_rearranging_waits_for_open_choices(client, fixture_bytes) -> None:
    one = await upload(client, fixture_bytes, "book_ch1.mp3", book_id="river", chapter_number="1")
    await upload(
        client, fixture_bytes, "good_192k_cbr.mp3", book_id="river", chapter_number="1"
    )  # slot taken

    response = await client.put("/api/books/river/chapters/order", json={"upload_ids": [one["upload_id"]]})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "book_has_open_decisions"


async def test_search_finds_misspelled_titles_and_authors(client) -> None:
    await new_book(client, title="Harry Potter and the Philosopher's Stone", author="J. K. Rowling")
    await new_book(client, title="The Hobbit", author="J. R. R. Tolkien")

    async def titles(q: str) -> list[str]:
        return [b["title"] for b in (await client.get("/api/books", params={"q": q})).json()]

    assert await titles("hary poter") == ["Harry Potter and the Philosopher's Stone"]
    assert await titles("philosophers stone") == ["Harry Potter and the Philosopher's Stone"]
    assert await titles("rowlng") == ["Harry Potter and the Philosopher's Stone"]
    assert await titles("tolkein") == ["The Hobbit"]
    assert await titles("hobit") == ["The Hobbit"]
    assert await titles("dune") == []


async def test_author_is_taken_from_the_file_tag(client, fixture_bytes, tmp_path) -> None:
    from mutagen.id3 import ID3, TPE1

    tagged = tmp_path / "tagged.mp3"
    tagged.write_bytes(fixture_bytes("book_ch1.mp3"))
    tags = ID3()
    tags.add(TPE1(encoding=3, text=["Amna Rafiq / Read by Omar Siddiqui"]))
    tags.save(tagged)

    response = await client.post(
        "/api/upload",
        files={"file": ("tagged.mp3", tagged.read_bytes(), "audio/mpeg")},
        data={"book_id": "tagged", "book_title": "Tagged", "chapter_number": "1"},
    )
    assert response.status_code == 201, response.text

    book = (await client.get("/api/books/tagged")).json()
    assert book["author"] == "Amna Rafiq"
    assert book["author_id"] == "amna-rafiq"


async def test_a_typed_author_is_not_replaced_by_the_file_tag(client, fixture_bytes, tmp_path) -> None:
    from mutagen.id3 import ID3, TPE1

    await new_book(client, title="Typed", author="Omar Siddiqui")
    tagged = tmp_path / "tagged.mp3"
    tagged.write_bytes(fixture_bytes("book_ch2.mp3"))
    tags = ID3()
    tags.add(TPE1(encoding=3, text=["Someone Else"]))
    tags.save(tagged)

    await client.post(
        "/api/upload",
        files={"file": ("tagged.mp3", tagged.read_bytes(), "audio/mpeg")},
        data={"book_id": "typed", "chapter_number": "1"},
    )

    assert (await client.get("/api/books/typed")).json()["author"] == "Omar Siddiqui"


async def test_deleting_a_chapter_closes_the_gap(client, fixture_bytes) -> None:
    for number, name in enumerate(("book_ch1.mp3", "book_ch2.mp3", "book_ch3.mp3"), start=1):
        await upload(client, fixture_bytes, name, book_id="gap", chapter_number=str(number))
    second = (await client.get("/api/books/gap")).json()["chapters"][1]

    response = await client.delete(f"/api/books/gap/chapters/{second['upload_id']}")

    assert response.status_code == 200, response.text
    chapters = response.json()["chapters"]
    assert [(c["chapter_number"], c["filename"]) for c in chapters] == [
        (1, "book_ch1.mp3"),
        (2, "book_ch3.mp3"),
    ]
    # The audio went with it, so the same file can be uploaded again as new.
    again = await upload(client, fixture_bytes, "book_ch2.mp3", book_id="gap", chapter_number="3")
    assert again["duplicate"]["is_duplicate"] is False


async def test_deleting_a_book_removes_its_chapters(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="gone", chapter_number="1")
    await upload(client, fixture_bytes, "book_ch2.mp3", book_id="gone", chapter_number="2")

    response = await client.delete("/api/books/gone")

    assert response.status_code == 204
    assert (await client.get("/api/books/gone")).status_code == 404
    assert (await client.delete("/api/books/gone")).status_code == 404
    history = (await client.get("/api/uploads")).json()["items"]
    assert all(item["book_id"] != "gone" for item in history)


async def test_a_chapter_waiting_for_a_choice_cannot_be_deleted(client, fixture_bytes) -> None:
    await upload(client, fixture_bytes, "book_ch1.mp3", book_id="wait", chapter_number="1")
    waiting = await upload(client, fixture_bytes, "book_ch2.mp3", book_id="wait", chapter_number="1")

    response = await client.delete(f"/api/books/wait/chapters/{waiting['upload_id']}")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "chapter_has_open_review"
