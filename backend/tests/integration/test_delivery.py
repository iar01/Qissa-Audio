"""Readiness for a retailer, and the upload package. Needs ffmpeg (in the Docker image).

retail_ch1 and retail_ch2 are made to pass ACX's audio rules: 192 kbps CBR at 44.1 kHz, peaks
at -4.7 dB, an average of -20 dB, a noise floor near -78 dB, 0.7 s of room tone at the start and
2.4 s at the end. take_ch5 is loud and has no room tone, so it fails them.
"""

import io
import json
import shutil
import subprocess
import zipfile
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI

from app.config import Settings
from app.main import create_app
from tests.conftest import reset

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


@pytest.fixture
async def app(settings: Settings, migrated_db: None) -> AsyncIterator[FastAPI]:
    """The shared app, with room for these chapters: a retail sample needs a chapter over a
    minute long, which is about 2 MB at 192 kbps, above the 1 MB limit the other tests use."""
    application = create_app(settings.model_copy(update={"max_upload_mb": 8}))
    async with application.router.lifespan_context(application):
        await reset(application)
        yield application


def cover(size: int) -> bytes:
    """A plain square JPEG of the given size."""
    result = subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=c=navy:s={size}x{size}", "-frames:v", "1",
         "-f", "image2", "-c:v", "mjpeg", "-"],
        capture_output=True,
        check=True,
    )  # fmt: skip
    return result.stdout


async def upload(client: httpx.AsyncClient, fixture_bytes, name: str, **fields: str) -> dict:
    response = await client.post(
        "/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")}, data=fields
    )
    assert response.status_code in (200, 201), response.text
    return response.json()


async def ready_book(client: httpx.AsyncClient, fixture_bytes, *, cover_size: int = 2400) -> str:
    book_id = (await client.post("/api/books", json={"title": "The Bridge"})).json()["book_id"]
    await client.patch(f"/api/books/{book_id}", json={"author": "Ada Writer", "narrator": "Noor Reader"})
    response = await client.put(
        f"/api/books/{book_id}/cover", files={"file": ("cover.jpg", cover(cover_size), "image/jpeg")}
    )
    assert response.status_code == 200, response.text
    await upload(client, fixture_bytes, "retail_ch1.mp3", book_id=book_id, chapter_number="1")
    await upload(client, fixture_bytes, "retail_ch2.mp3", book_id=book_id, chapter_number="2")
    return book_id


async def package(client: httpx.AsyncClient, book_id: str, **params: str) -> httpx.Response:
    """Makes the package and downloads it, as the web app does. An error comes back from the first step."""
    prepared = await client.post(f"/api/books/{book_id}/package", params=params)
    if prepared.status_code != 201:
        return prepared
    return await client.get(prepared.json()["url"])


def by_id(readiness: dict) -> dict[str, dict]:
    return {check["id"]: check for check in readiness["checks"]}


async def test_a_book_that_meets_the_spec_is_ready_and_packaged(client, fixture_bytes) -> None:
    book_id = await ready_book(client, fixture_bytes)

    readiness = (await client.get(f"/api/books/{book_id}/readiness", params={"retailer": "acx"})).json()

    assert readiness["ready"] is True, [c for c in readiness["checks"] if c["status"] == "fail"]
    assert readiness["failing"] == 0
    assert by_id(readiness)["publisher"]["status"] == "warn"  # recommended, not required

    response = await package(client, book_id, retailer="acx")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    folder = f"{book_id}-acx"
    assert {
        f"{folder}/audio/01 - Chapter 1.mp3",
        f"{folder}/audio/02 - Chapter 2.mp3",
        f"{folder}/cover.jpg",
        f"{folder}/sample.mp3",
        f"{folder}/metadata/onix.xml",
        f"{folder}/metadata/details.txt",
        f"{folder}/UPLOAD-STEPS.txt",
        f"{folder}/manifest.json",
    } <= names
    manifest = json.loads(archive.read(f"{folder}/manifest.json"))
    assert [f["chapter"] for f in manifest["files"] if "chapter" in f] == [1, 2]
    assert b"Noor Reader" in archive.read(f"{folder}/metadata/onix.xml")
    # The chapters go in exactly as uploaded.
    assert archive.read(f"{folder}/audio/01 - Chapter 1.mp3") == fixture_bytes("retail_ch1.mp3")


async def test_each_failing_chapter_is_named_with_what_to_fix(client, fixture_bytes) -> None:
    book_id = await ready_book(client, fixture_bytes)
    loud = await upload(client, fixture_bytes, "take_ch5.mp3", book_id=book_id, chapter_number="3")

    readiness = (await client.get(f"/api/books/{book_id}/readiness", params={"retailer": "acx"})).json()
    checks = by_id(readiness)

    assert readiness["ready"] is False
    for rule in ("peaks", "room_tone", "bitrate"):  # take_ch5 is 64 kbps, peaks at -0.8 dB
        assert checks[rule]["status"] == "fail", rule
        [chapter] = checks[rule]["chapters"]
        assert chapter["upload_id"] == loud["upload_id"]
        assert chapter["chapter_number"] == 3
        assert chapter["detail"]
    refused = await package(client, book_id, retailer="acx")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "book_not_ready"


async def test_missing_details_and_a_small_cover_fail(client, fixture_bytes) -> None:
    book_id = await ready_book(client, fixture_bytes, cover_size=1000)
    await client.patch(f"/api/books/{book_id}", json={"narrator": None})

    checks = by_id((await client.get(f"/api/books/{book_id}/readiness", params={"retailer": "acx"})).json())

    assert checks["narrator"]["status"] == "fail"
    assert checks["cover"]["status"] == "fail"
    assert "1000 x 1000" in checks["cover"]["detail"]


async def test_apple_asks_for_an_isbn_and_a_larger_cover(client, fixture_bytes) -> None:
    book_id = await ready_book(client, fixture_bytes)

    checks = by_id((await client.get(f"/api/books/{book_id}/readiness", params={"retailer": "apple"})).json())
    assert checks["isbn"]["status"] == "fail"
    assert checks["cover"]["status"] == "fail"  # 2400 is enough for ACX, not for Apple's 3000

    await client.patch(f"/api/books/{book_id}", json={"isbn": "978-0-00-000000-2"})
    checks = by_id((await client.get(f"/api/books/{book_id}/readiness", params={"retailer": "apple"})).json())
    assert checks["isbn"]["status"] == "pass"


async def test_chapters_waiting_for_a_choice_block_the_book(client, fixture_bytes) -> None:
    book_id = await ready_book(client, fixture_bytes)
    # A different file for a chapter that is taken waits for a choice.
    await upload(client, fixture_bytes, "take_ch6.mp3", book_id=book_id, chapter_number="2")

    checks = by_id(
        (await client.get(f"/api/books/{book_id}/readiness", params={"retailer": "spotify"})).json()
    )

    assert checks["duplicates"]["status"] == "fail"


async def test_retailers_are_listed_and_unknown_ones_refused(client, fixture_bytes) -> None:
    slugs = [r["slug"] for r in (await client.get("/api/retailers")).json()]
    book_id = (await client.post("/api/books", json={"title": "Empty"})).json()["book_id"]

    unknown = await client.get(f"/api/books/{book_id}/readiness", params={"retailer": "kobo"})
    empty = (await client.get(f"/api/books/{book_id}/readiness", params={"retailer": "acx"})).json()

    assert slugs == ["acx", "apple", "spotify"]
    assert unknown.status_code == 422
    assert by_id(empty)["chapters"]["status"] == "fail"


async def test_a_book_with_issues_can_be_downloaded_anyway(client, fixture_bytes) -> None:
    # No cover and no narrator, and a chapter that breaks the audio rules.
    book_id = (await client.post("/api/books", json={"title": "Rough Cut"})).json()["book_id"]
    await upload(client, fixture_bytes, "retail_ch1.mp3", book_id=book_id, chapter_number="1")
    await upload(client, fixture_bytes, "take_ch5.mp3", book_id=book_id, chapter_number="2")
    refused = await package(client, book_id, retailer="acx")
    response = await package(client, book_id, retailer="acx", accept_issues="true")

    assert refused.status_code == 409
    assert response.status_code == 200, response.text
    folder = f"{book_id}-acx"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert f"{folder}/cover.jpg" not in archive.namelist()
    steps = archive.read(f"{folder}/UPLOAD-STEPS.txt").decode()
    assert "may reject the book because" in steps
    assert "Cover" in steps or "cover" in steps
    assert json.loads(archive.read(f"{folder}/manifest.json"))["passed_checks"] is False

    [acx] = [
        d for d in (await client.get(f"/api/books/{book_id}/deliveries")).json() if d["retailer"] == "acx"
    ]
    assert acx["package_issues"] > 0
    assert acx["status"] is None
    assert acx["history"][0]["event"] == "package"


async def test_a_book_with_no_chapters_has_no_package(client, fixture_bytes) -> None:
    book_id = (await client.post("/api/books", json={"title": "Empty"})).json()["book_id"]

    response = await package(client, book_id, retailer="acx", accept_issues="true")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "no_chapters"


async def test_delivery_status_steps_and_history(client, fixture_bytes) -> None:
    book_id = await ready_book(client, fixture_bytes)
    url = f"/api/books/{book_id}/deliveries/spotify"

    listed = (await client.get(f"/api/books/{book_id}/deliveries")).json()
    assert [d["retailer"] for d in listed] == ["acx", "apple", "spotify"]
    assert all(d["status"] is None and d["history"] == [] for d in listed)

    steps = await client.put(f"{url}/steps", json={"done": [1, 0, 1]})
    assert steps.status_code == 200, steps.text
    assert steps.json()["steps_done"] == [0, 1]
    assert (await client.put(f"{url}/steps", json={"done": [40]})).status_code == 422

    sent = (await client.put(url, json={"status": "sent"})).json()
    assert sent["status"] == "sent"
    assert sent["sent_at"] is not None
    assert sent["changed_since_sent"] is False

    no_reason = await client.put(url, json={"status": "rejected"})
    assert no_reason.status_code == 422
    assert no_reason.json()["error"]["code"] == "reason_required"
    rejected = (await client.put(url, json={"status": "rejected", "note": "Chapter 2 has a click"})).json()
    assert rejected["note"] == "Chapter 2 has a click"
    assert [h["status"] for h in rejected["history"]] == ["rejected", "sent"]  # newest first

    # A new chapter after sending: the retailer has an old version. (Not take_ch6: retail_ch2 is
    # the same reading, so the retake check rightly holds it for review instead.)
    await upload(client, fixture_bytes, "take_ch5.mp3", book_id=book_id, chapter_number="3")
    [spotify] = [
        d for d in (await client.get(f"/api/books/{book_id}/deliveries")).json() if d["retailer"] == "spotify"
    ]
    assert spotify["changed_since_sent"] is True

    everything = (await client.get("/api/deliveries")).json()
    only_rejected = (await client.get("/api/deliveries", params={"status": "rejected"})).json()
    only_live = (await client.get("/api/deliveries", params={"status": "live"})).json()
    assert [(d["book_id"], d["retailer"]) for d in everything] == [(book_id, "spotify")]
    assert only_rejected[0]["book_title"] == "The Bridge"
    assert only_live == []

    cleared = (await client.put(url, json={"status": None})).json()
    assert cleared["status"] is None
    assert len(cleared["history"]) == 3


async def test_a_prepared_package_reports_errors_as_json_and_downloads_once(client, fixture_bytes) -> None:
    book_id = (await client.post("/api/books", json={"title": "Rough Cut"})).json()["book_id"]
    await upload(client, fixture_bytes, "take_ch5.mp3", book_id=book_id, chapter_number="1")
    url = f"/api/books/{book_id}/package"

    refused = await client.post(url, params={"retailer": "acx"})
    prepared = await client.post(url, params={"retailer": "acx", "accept_issues": "true"})

    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "book_not_ready"
    assert prepared.status_code == 201, prepared.text
    body = prepared.json()
    assert body["filename"] == f"{book_id}-acx.zip"
    assert body["failing"] > 0
    download = await client.get(body["url"])
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    assert f"{book_id}-acx/UPLOAD-STEPS.txt" in zipfile.ZipFile(io.BytesIO(download.content)).namelist()
    again = await client.get(body["url"])
    assert again.status_code == 404
    assert again.json()["error"]["code"] == "package_gone"


async def test_the_delivery_list_comes_in_pages_with_a_total(client) -> None:
    for n in range(3):
        book_id = (await client.post("/api/books", json={"title": f"Volume {n}"})).json()["book_id"]
        await client.put(f"/api/books/{book_id}/deliveries/acx", json={"status": "sent"})

    page = await client.get("/api/deliveries", params={"limit": 2})
    rest = await client.get("/api/deliveries", params={"limit": 2, "offset": 2})
    live = await client.get("/api/deliveries", params={"status": "live"})

    assert [d["book_title"] for d in page.json()] == ["Volume 2", "Volume 1"]  # latest change first
    assert page.headers["x-total-count"] == "3"
    assert 'rel="next"' in page.headers["link"]
    assert [d["book_title"] for d in rest.json()] == ["Volume 0"]
    assert live.json() == []
    assert live.headers["x-total-count"] == "0"
