"""Recording in the browser: chunks saved as they arrive, then joined into a chapter MP3.

The browser's chunks are simulated by recording a fixture to WebM/Opus with ffmpeg (as Chrome
does) and cutting the bytes into pieces, which is exactly what MediaRecorder hands over.
Needs ffmpeg, which the Docker image has; without it these tests are skipped.
"""

import shutil
import subprocess
from pathlib import Path

import httpx
import pytest

from tests.conftest import FIXTURES

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")

CHUNK = 6000  # bytes per simulated chunk; real ones are about 5 seconds of audio


@pytest.fixture(scope="module")
def webm(tmp_path_factory: pytest.TempPathFactory):
    """A fixture MP3 as the browser would record it."""
    folder = tmp_path_factory.mktemp("webm")

    def make(name: str) -> bytes:
        out = folder / f"{Path(name).stem}.webm"
        if not out.exists():
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(FIXTURES / name),
                    "-c:a",
                    "libopus",
                    str(out),
                ],
                check=True,
            )
        return out.read_bytes()

    return make


def pieces(data: bytes) -> list[bytes]:
    return [data[i : i + CHUNK] for i in range(0, len(data), CHUNK)]


async def new_book(client: httpx.AsyncClient, title: str = "Night Garden") -> str:
    response = await client.post("/api/books", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()["book_id"]


async def start(client: httpx.AsyncClient, book_id: str, **body) -> dict:
    response = await client.post(
        "/api/recordings", json={"book_id": book_id, "mime_type": "audio/webm;codecs=opus", **body}
    )
    assert response.status_code == 201, response.text
    return response.json()


async def send(client: httpx.AsyncClient, recording_id: str, segment: int, chunks: list[bytes]) -> dict:
    body = {}
    for seq, chunk in enumerate(chunks):
        response = await client.put(
            f"/api/recordings/{recording_id}/segments/{segment}/chunks/{seq}",
            content=chunk,
            params={"elapsed_ms": (seq + 1) * 5000},
        )
        assert response.status_code == 200, response.text
        body = response.json()
    return body


async def test_recorded_chapter_becomes_a_checked_mp3_chapter(client, webm, settings) -> None:
    book_id = await new_book(client)
    recording = await start(client, book_id, chapter_number=1, chapter_title="The Gate")
    rid = recording["recording_id"]
    assert recording["status"] == "recording"
    assert recording["next_segment"] == 0

    chunks = pieces(webm("book_ch1.mp3"))
    saved = await send(client, rid, 0, chunks)
    assert saved["segments"] == [
        {
            "segment": 0,
            "chunks": len(chunks),
            "bytes": sum(map(len, chunks)),
            "saved_chunks": len(chunks),
            "complete": True,
        }
    ]
    assert saved["checkpoint_seconds"] == len(chunks) * 5.0
    assert saved["has_gaps"] is False
    assert saved["saved_seconds"] == len(chunks) * 5.0

    # A retry of a chunk the server already has changes nothing.
    again = await client.put(f"/api/recordings/{rid}/segments/0/chunks/1", content=chunks[1])
    assert again.json()["segments"][0]["chunks"] == len(chunks)

    finished = await client.post(f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [len(chunks)]})
    assert finished.status_code == 200, finished.text
    body = finished.json()
    assert body["status"] == "finished", body
    assert body["upload_id"]

    book = (await client.get(f"/api/books/{book_id}")).json()
    [chapter] = book["chapters"]
    assert chapter["upload_id"] == body["upload_id"]
    assert chapter["chapter_number"] == 1
    assert chapter["chapter_title"] == "The Gate"
    assert chapter["status"] == "active"
    assert chapter["filename"].endswith("-recorded.mp3")
    # Encoded to the retail format (192 kbps CBR, 44.1 kHz), so no format issue is raised. The
    # test signal itself is not narration, so the sound rules may still flag it.
    format_words = ("kbps", "kHz", "constant bitrate", "MPEG", "File size")
    assert not [issue for issue in chapter["issues"] if any(word in issue for word in format_words)]
    # The chunk files are gone once the chapter exists.
    assert not (settings.audio_dir / "recordings" / rid).exists()
    # A finished recording no longer shows as unfinished on the book.
    assert (await client.get("/api/recordings", params={"book_id": book_id})).json() == []


async def test_finish_is_refused_while_a_chunk_is_missing(client, webm) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id))["recording_id"]
    chunks = pieces(webm("book_ch1.mp3"))
    await send(client, rid, 0, chunks[:-1])

    response = await client.post(f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [len(chunks)]})

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "recording_incomplete"
    # The recording stays open, so the missing chunk can still be sent.
    assert (await client.get(f"/api/recordings/{rid}")).json()["status"] == "recording"


async def test_a_gap_inside_a_segment_is_refused(client, webm) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id))["recording_id"]
    chunks = pieces(webm("book_ch1.mp3"))
    for seq in (0, 2):
        await client.put(f"/api/recordings/{rid}/segments/0/chunks/{seq}", content=chunks[seq])

    response = await client.post(f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [2]})

    assert response.status_code == 409


async def test_coming_back_later_adds_a_segment_and_both_are_joined(client, webm) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id, chapter_number=1))["recording_id"]
    first = pieces(webm("book_ch1.mp3"))
    second = pieces(webm("book_ch2.mp3"))
    await send(client, rid, 0, first)
    # The tab was closed; the narrator opens the recording again.
    reopened = (await client.get(f"/api/recordings/{rid}")).json()
    assert reopened["next_segment"] == 1
    assert [
        r["recording_id"] for r in (await client.get("/api/recordings", params={"book_id": book_id})).json()
    ] == [rid]
    await send(client, rid, 1, second)

    body = (
        await client.post(
            f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [len(first), len(second)]}
        )
    ).json()

    assert body["status"] == "finished", body
    book = (await client.get(f"/api/books/{book_id}")).json()
    one = await client.post(
        "/api/upload", files={"file": ("x.mp3", (FIXTURES / "book_ch1.mp3").read_bytes())}
    )
    two = await client.post(
        "/api/upload", files={"file": ("y.mp3", (FIXTURES / "book_ch2.mp3").read_bytes())}
    )
    expected = one.json()["duration"]["seconds"] + two.json()["duration"]["seconds"]
    assert book["chapters"][0]["duration_s"] == pytest.approx(expected, abs=0.5)


async def test_no_more_audio_after_finishing(client, webm) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id))["recording_id"]
    chunks = pieces(webm("book_ch1.mp3"))
    await send(client, rid, 0, chunks)
    await client.post(f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [len(chunks)]})

    late = await client.put(f"/api/recordings/{rid}/segments/0/chunks/{len(chunks)}", content=b"late")
    repeat = await client.post(f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [len(chunks)]})

    assert late.status_code == 409
    assert late.json()["error"]["code"] == "recording_closed"
    assert repeat.status_code == 200
    assert repeat.json()["status"] == "finished"


async def test_a_recording_of_the_same_audio_is_caught_as_a_duplicate(client, webm, fixture_bytes) -> None:
    """A recorded chapter gets the same duplicate check as an uploaded one."""
    book_id = await new_book(client)
    first = await start(client, book_id, chapter_number=1)
    chunks = pieces(webm("book_ch1.mp3"))
    await send(client, first["recording_id"], 0, chunks)
    await client.post(
        f"/api/recordings/{first['recording_id']}/finish", json={"chunks_per_segment": [len(chunks)]}
    )

    second = await start(client, book_id, chapter_number=2)
    await send(client, second["recording_id"], 0, chunks)
    body = (
        await client.post(
            f"/api/recordings/{second['recording_id']}/finish", json={"chunks_per_segment": [len(chunks)]}
        )
    ).json()

    upload = (await client.get(f"/api/uploads/{body['upload_id']}")).json()
    # Byte-identical after encoding, so it is an exact copy and adds nothing to the book.
    assert upload["duplicate"]["is_duplicate"] is True
    assert len((await client.get(f"/api/books/{book_id}")).json()["chapters"]) == 1


async def test_damaged_audio_fails_and_can_be_reopened(client) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id))["recording_id"]
    await send(client, rid, 0, [b"this is not audio" * 100])

    body = (await client.post(f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [1]})).json()

    assert body["status"] == "failed"
    assert body["error"]
    reopened = await client.post(f"/api/recordings/{rid}/reopen")
    assert reopened.json()["status"] == "recording"


async def test_discard_removes_the_recording_and_its_audio(client, webm, settings) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id))["recording_id"]
    await send(client, rid, 0, pieces(webm("book_ch1.mp3"))[:3])

    response = await client.delete(f"/api/recordings/{rid}")

    assert response.status_code == 204
    assert (await client.get(f"/api/recordings/{rid}")).status_code == 404
    assert not (settings.audio_dir / "recordings" / rid).exists()


async def test_deleting_the_book_removes_its_recordings(client, webm, settings) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id))["recording_id"]
    await send(client, rid, 0, pieces(webm("book_ch1.mp3"))[:2])

    assert (await client.delete(f"/api/books/{book_id}")).status_code == 204

    assert (await client.get(f"/api/recordings/{rid}")).status_code == 404
    assert not (settings.audio_dir / "recordings" / rid).exists()


async def test_recording_needs_a_known_book_and_a_supported_format(client) -> None:
    unknown = await client.post(
        "/api/recordings", json={"book_id": "no-such-book", "mime_type": "audio/webm"}
    )
    book_id = await new_book(client)
    video = await client.post("/api/recordings", json={"book_id": book_id, "mime_type": "video/x-matroska"})

    assert unknown.status_code == 404
    assert video.status_code == 422
    assert video.json()["error"]["code"] == "unsupported_recording_format"


async def test_the_chapter_can_be_named_before_and_after_recording(client, webm) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id, chapter_number=1))["recording_id"]

    named = await client.patch(f"/api/recordings/{rid}", json={"chapter_title": "The Gate"})
    assert named.status_code == 200, named.text
    assert named.json()["chapter_title"] == "The Gate"

    chunks = pieces(webm("book_ch1.mp3"))
    await send(client, rid, 0, chunks)
    finished = await client.post(f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [len(chunks)]})
    assert finished.json()["status"] == "finished", finished.text
    [chapter] = (await client.get(f"/api/books/{book_id}")).json()["chapters"]
    assert chapter["chapter_title"] == "The Gate"

    # Renaming after it is saved renames the chapter it became.
    renamed = await client.patch(f"/api/recordings/{rid}", json={"chapter_title": "The Garden Gate"})
    assert renamed.status_code == 200, renamed.text
    [chapter] = (await client.get(f"/api/books/{book_id}")).json()["chapters"]
    assert chapter["chapter_title"] == "The Garden Gate"


async def test_a_lost_chunk_keeps_what_came_before_it_and_recording_goes_on(client, webm) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id, chapter_number=1))["recording_id"]
    chunks = pieces(webm("book_ch1.mp3"))
    assert len(chunks) > 5
    # Chunk 3 never arrives (the tab closed offline and the browser's copy is gone).
    await send(client, rid, 0, chunks[:3])
    for seq in range(4, len(chunks)):
        await client.put(
            f"/api/recordings/{rid}/segments/0/chunks/{seq}",
            content=chunks[seq],
            params={"elapsed_ms": (seq + 1) * 5000},
        )

    state = (await client.get(f"/api/recordings/{rid}")).json()
    assert state["has_gaps"] is True
    assert state["segments"][0]["saved_chunks"] == 3
    assert state["checkpoint_seconds"] == 15.0
    assert state["lost_seconds"] == (len(chunks) - 3) * 5.0
    refused = await client.post(f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [len(chunks)]})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "recording_incomplete"

    trimmed = await client.post(f"/api/recordings/{rid}/trim")
    assert trimmed.status_code == 200, trimmed.text
    body = trimmed.json()
    assert body["has_gaps"] is False
    assert body["segments"] == [
        {"segment": 0, "chunks": 3, "bytes": sum(map(len, chunks[:3])), "saved_chunks": 3, "complete": True}
    ]
    assert body["saved_seconds"] == 15.0
    assert body["next_segment"] == 1

    # The narrator hears where it stopped, then records on in a new segment.
    tail = await client.get(f"/api/recordings/{rid}/tail", params={"seconds": 2})
    assert tail.status_code == 200, tail.text
    assert tail.headers["content-type"] == "audio/mpeg"
    assert len(tail.content) > 1000
    second = pieces(webm("book_ch2.mp3"))
    await send(client, rid, 1, second)
    finished = await client.post(
        f"/api/recordings/{rid}/finish", json={"chunks_per_segment": [3, len(second)]}
    )
    assert finished.json()["status"] == "finished", finished.text


async def test_tail_needs_saved_audio(client) -> None:
    book_id = await new_book(client)
    rid = (await start(client, book_id))["recording_id"]

    response = await client.get(f"/api/recordings/{rid}/tail")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "nothing_saved"


async def test_audio_added_to_the_end_of_a_chapter_replaces_it_and_can_be_undone(client, webm) -> None:
    book_id = await new_book(client)
    uploaded = await client.post(
        "/api/upload",
        files={"file": ("one.mp3", (FIXTURES / "book_ch1.mp3").read_bytes(), "audio/mpeg")},
        data={"book_id": book_id, "chapter_number": "1", "chapter_title": "The Gate"},
    )
    assert uploaded.status_code in (200, 201), uploaded.text
    original = uploaded.json()
    first_seconds = original["duration"]["seconds"]

    recording = await start(client, book_id, extends_upload_id=original["upload_id"])
    assert recording["extends_upload_id"] == original["upload_id"]
    assert (recording["chapter_number"], recording["chapter_title"]) == (1, "The Gate")
    # Before anything is recorded, the cue is the end of the chapter itself.
    cue = await client.get(f"/api/recordings/{recording['recording_id']}/tail", params={"seconds": 2})
    assert cue.status_code == 200, cue.text

    more = pieces(webm("book_ch2.mp3"))
    await send(client, recording["recording_id"], 0, more)
    finished = await client.post(
        f"/api/recordings/{recording['recording_id']}/finish", json={"chunks_per_segment": [len(more)]}
    )
    assert finished.json()["status"] == "finished", finished.text

    [chapter] = (await client.get(f"/api/books/{book_id}")).json()["chapters"]
    assert chapter["status"] == "active"  # no review against its own earlier version
    assert chapter["review_id"] is None
    assert chapter["chapter_number"] == 1
    assert chapter["chapter_title"] == "The Gate"
    assert chapter["replaces_upload_id"] == original["upload_id"]
    assert chapter["filename"].endswith("-extended.mp3")
    added = (FIXTURES / "book_ch2.mp3").read_bytes()
    second = await client.post("/api/upload", files={"file": ("two.mp3", added, "audio/mpeg")})
    expected = first_seconds + second.json()["duration"]["seconds"]
    assert chapter["duration_s"] == pytest.approx(expected, abs=0.6)

    restored = await client.post(f"/api/books/{book_id}/chapters/{chapter['upload_id']}/restore-previous")
    assert restored.status_code == 200, restored.text
    [back] = restored.json()["chapters"]
    assert back["upload_id"] == original["upload_id"]
    assert back["duration_s"] == pytest.approx(first_seconds, abs=0.01)
    again = await client.post(f"/api/books/{book_id}/chapters/{original['upload_id']}/restore-previous")
    assert again.status_code == 409


async def test_only_a_settled_chapter_of_the_book_can_be_added_to(client) -> None:
    book_id = await new_book(client)
    other = await new_book(client, "Other Book")
    uploaded = await client.post(
        "/api/upload",
        files={"file": ("one.mp3", (FIXTURES / "book_ch1.mp3").read_bytes(), "audio/mpeg")},
        data={"book_id": other, "chapter_number": "1"},
    )
    body = {"book_id": book_id, "mime_type": "audio/webm", "extends_upload_id": uploaded.json()["upload_id"]}

    response = await client.post("/api/recordings", json=body)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "chapter_not_found"
