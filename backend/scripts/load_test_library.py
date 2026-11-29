"""Load test with a real audiobook library: every book in a folder tree, uploaded in parallel.

Point it at a folder of audiobooks (any depth of sub-folders). Each folder that holds MP3s becomes
one book, and its MP3s become chapters in natural filename order (chapter 2 before chapter 10).
With --book-depth N, everything below the folder N levels down is one book instead (for example
--book-depth 1 makes each top-level folder a book, whatever sub-folders it has).

The library itself needs no duplicates: the test makes its own copies of real files. It runs seven
test cases and writes a report (Markdown and JSON) to --out:

  TC1  Parallel upload     every file, CONCURRENCY at a time across all books; every request
                           must be answered with 200 or 201 (no 5xx, no dropped connection)
  TC2  Health under load   GET /api/health every 2 s while TC1 runs; every probe must answer 200
  TC3  Background checks   every chapter left "processing" must be settled within --wait seconds
  TC4  Exact duplicates    a sample of files sent again in three ways, all in parallel: renamed,
                           re-tagged (a new ID3 title in front) and renamed into another book.
                           Every copy must come back as a duplicate (200) of its original
  TC5  Near-duplicates     a few files re-encoded with ffmpeg at another bitrate (new bytes, same
                           recording) and sent for the same chapter. Each must open a review with
                           match type "near" that names the original
  TC6  Race                RACE copies of one brand-new file sent at the same instant must give
                           exactly one original (201) and RACE-1 duplicates (200)
  TC7  One file per chapter  no book may end with two active files for the same chapter number

Run it on an empty database: a file stored by an earlier run comes back as a duplicate, which
leaves TC4 and TC5 nothing new to copy. A separate Compose project ("-p qissa-lt") gets its own
empty volumes, so your normal data is kept. Stop the normal stack first (it frees the ports and
keeps its data), start the test project with the upload limit off, run the test in Docker with the
library mounted read-only, then remove the test project and its volumes:

    docker compose down
    $env:UPLOADS_PER_MINUTE=0; docker compose -p qissa-lt up -d --build --scale api=3 --scale worker=3
    docker compose -p qissa-lt --profile test run --rm --build `
        -v "D:\\books:/audio:ro" -v "${PWD}\\load-test-results:/results" `
        tests python scripts/load_test_library.py --url http://lb:8000 --root /audio --out /results
    docker compose -p qissa-lt down -v; Remove-Item Env:UPLOADS_PER_MINUTE; docker compose up -d

Add --dry-run to only list the books it would create. Exits with status 1 if any test case fails.
"""

import argparse
import asyncio
import contextlib
import json
import os
import re
import statistics
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
from signin import add_arguments, sign_in

MAX_RATE_LIMIT_WAITS = 20


ALREADY_STORED = (
    "Every file was already stored by an earlier run, so nothing new could be copied."
    " Run it on an empty database: see the commands at the top of this script."
)


def natural_key(path: Path) -> list:
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", str(path))]


@dataclass
class Book:
    title: str
    files: list[Path]
    book_id: str = ""


@dataclass
class Sent:
    book: Book
    path: Path
    chapter: int
    status_code: int = 0
    seconds: float = 0.0
    body: dict | None = None
    error: str | None = None


@dataclass
class Case:
    code: str
    name: str
    passed: bool = False
    details: list[str] = field(default_factory=list)


def find_books(root: Path, depth: int) -> list[Book]:
    files = sorted(
        (p for p in root.rglob("*") if p.is_file() and p.suffix.lower() == ".mp3"), key=natural_key
    )
    groups: dict[Path, list[Path]] = {}
    for path in files:
        relative = path.relative_to(root)
        key = Path(*relative.parts[:depth]) if depth and len(relative.parts) > depth else relative.parent
        groups.setdefault(key, []).append(path)
    books = []
    for key, paths in sorted(groups.items(), key=lambda kv: natural_key(kv[0])):
        title = " / ".join(key.parts) if key.parts else root.name
        books.append(Book(title=title[:200], files=sorted(paths, key=natural_key)))
    return books


def percentiles(seconds: list[float]) -> dict[str, float]:
    ms = sorted(s * 1000 for s in seconds)
    if not ms:
        return {}
    if len(ms) == 1:
        return {"p50": ms[0], "p95": ms[0], "p99": ms[0], "max": ms[0]}
    cuts = statistics.quantiles(ms, n=100, method="inclusive")
    return {"p50": cuts[49], "p95": cuts[94], "p99": cuts[98], "max": ms[-1]}


def ms_text(p: dict[str, float]) -> str:
    return ", ".join(f"{k} {v:,.0f} ms" for k, v in p.items()) if p else "no data"


async def post_file(client: httpx.AsyncClient, name: str, content, data: dict) -> httpx.Response:
    """POST /api/upload, waiting out a 429 as the browser does."""
    for _ in range(MAX_RATE_LIMIT_WAITS + 1):
        if hasattr(content, "seek"):
            content.seek(0)
        response = await client.post("/api/upload", files={"file": (name, content, "audio/mpeg")}, data=data)
        if response.status_code != 429:
            return response
        await asyncio.sleep(int(response.headers.get("retry-after", "5")))
    return response


async def upload_one(client: httpx.AsyncClient, item: Sent, slots: asyncio.Semaphore) -> None:
    async with slots:
        started = time.perf_counter()
        try:
            with item.path.open("rb") as handle:  # streamed, never read whole into memory
                response = await post_file(
                    client,
                    item.path.name,
                    handle,
                    {
                        "book_id": item.book.book_id,
                        "chapter_number": str(item.chapter),
                        "chapter_title": item.path.stem[:200],
                    },
                )
        except httpx.HTTPError as exc:
            item.seconds = time.perf_counter() - started
            item.error = f"{type(exc).__name__}: {exc}"
            return
        item.seconds = time.perf_counter() - started
        item.status_code = response.status_code
        if response.status_code in (200, 201):
            item.body = response.json()
        else:
            item.error = f"HTTP {response.status_code}: {response.text[:200]}"


async def probe_health(
    client: httpx.AsyncClient, stop: asyncio.Event, results: list[tuple[int, float]]
) -> None:
    while not stop.is_set():
        started = time.perf_counter()
        try:
            code = (await client.get("/api/health", timeout=10)).status_code
        except httpx.HTTPError:
            code = 0
        results.append((code, time.perf_counter() - started))
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), 2)


async def wait_for_processing(client: httpx.AsyncClient, ids: list[str], limit: float) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    pending = set(ids)
    deadline = time.monotonic() + limit
    last_print = 0.0
    while pending and time.monotonic() < deadline:
        for upload_id in list(pending):
            response = await client.get(f"/api/uploads/{upload_id}")
            if response.status_code == 200:
                latest[upload_id] = response.json()
                if latest[upload_id]["status"] != "processing":
                    pending.discard(upload_id)
        if pending:
            if time.monotonic() - last_print > 30:
                print(f"  {len(pending)} still being checked...", flush=True)
                last_print = time.monotonic()
            await asyncio.sleep(5)
    return latest


def retagged(audio: bytes) -> bytes:
    """The same audio with a new ID3v2 title in front: other bytes, same audio-only hash."""
    title = b"\x00Load test copy"
    frame = b"TIT2" + len(title).to_bytes(4, "big") + b"\x00\x00" + title
    size = len(frame)
    synchsafe = bytes([(size >> 21) & 0x7F, (size >> 14) & 0x7F, (size >> 7) & 0x7F, size & 0x7F])
    return b"ID3\x03\x00\x00" + synchsafe + frame + audio


def with_random_tail(audio: bytes) -> bytes:
    """New content that still plays as the same audio: decoders skip bytes that aren't a frame."""
    return audio + os.urandom(64)


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--root", type=Path, required=True, help="the library folder")
    parser.add_argument("--out", type=Path, default=Path("."), help="where the report is written")
    parser.add_argument("--book-depth", type=int, default=0, help="0: each folder with MP3s is a book")
    parser.add_argument("--concurrency", type=int, default=12, help="uploads in flight at once")
    parser.add_argument("--duplicates", type=int, default=25, help="files copied three ways in TC4")
    parser.add_argument("--near", type=int, default=5, help="files re-encoded in TC5")
    parser.add_argument("--race", type=int, default=20, help="identical copies sent at once in TC6")
    parser.add_argument("--wait", type=float, default=3600, help="seconds to wait for TC3")
    parser.add_argument("--dry-run", action="store_true", help="only list the books")
    add_arguments(parser)
    args = parser.parse_args()

    books = find_books(args.root, args.book_depth)
    all_files = [p for b in books for p in b.files]
    if not all_files:
        print(f"No .mp3 files under {args.root}")
        return 1
    total_bytes = sum(p.stat().st_size for p in all_files)
    print(f"{len(books)} books, {len(all_files)} files, {total_bytes / 1024**3:.2f} GB")
    for book in books:
        print(f"  {len(book.files):>4} files  {book.title}")
    if args.dry_run:
        return 0

    run = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    cases: list[Case] = []
    report: dict = {"run": run, "url": args.url, "concurrency": args.concurrency}

    timeout = httpx.Timeout(900, connect=15)
    limits = httpx.Limits(max_connections=args.concurrency + 10)
    async with httpx.AsyncClient(base_url=args.url, timeout=timeout, limits=limits) as client:
        if not await sign_in(client, args):
            return 1

        for i, book in enumerate(books, start=1):
            book.book_id = f"lt-{run[2:8]}-{run[9:]}-{i:03d}"
            response = await client.post("/api/books", json={"title": book.title, "book_id": book.book_id})
            if response.status_code != 201:
                print(f"Could not create book {book.title}: {response.status_code} {response.text[:200]}")
                return 1

        # TC1 and TC2: every file in parallel, with a health probe alongside.
        items = [Sent(book, path, n) for book in books for n, path in enumerate(book.files, start=1)]
        print(f"\nTC1: uploading {len(items)} files, {args.concurrency} at a time...")
        slots = asyncio.Semaphore(args.concurrency)
        stop = asyncio.Event()
        probes: list[tuple[int, float]] = []
        prober = asyncio.create_task(probe_health(client, stop, probes))
        started = time.perf_counter()
        await asyncio.gather(*(upload_one(client, item, slots) for item in items))
        wall = time.perf_counter() - started
        stop.set()
        await prober

        codes = Counter(item.status_code for item in items)
        errors = [f"{item.path.name}: {item.error}" for item in items if item.error]
        latency = percentiles([item.seconds for item in items if item.body])
        tc1 = Case("TC1", "Parallel upload", passed=not errors)
        tc1.details += [
            f"{len(items)} files, {total_bytes / 1024**3:.2f} GB in {wall:.1f} s",
            f"Throughput: {len(items) / wall:.1f} files/s, {total_bytes / 1024**2 / wall:.1f} MB/s",
            f"Latency per upload: {ms_text(latency)}",
            "Responses: " + ", ".join(f"{c or 'no response'}: {n}" for c, n in sorted(codes.items())),
            *(f"FAILED {e}" for e in errors[:10]),
        ]
        cases.append(tc1)
        report["upload"] = {
            "files": len(items),
            "bytes": total_bytes,
            "seconds": wall,
            "files_per_second": len(items) / wall,
            "mb_per_second": total_bytes / 1024**2 / wall,
            "latency_ms": latency,
            "responses": {str(k): v for k, v in codes.items()},
            "errors": errors,
        }

        bad_probes = [code for code, _ in probes if code != 200]
        tc2 = Case("TC2", "Health under load", passed=bool(probes) and not bad_probes)
        tc2.details += [
            f"{len(probes)} probes, {len(bad_probes)} not 200",
            f"Latency: {ms_text(percentiles([s for _, s in probes]))}",
        ]
        cases.append(tc2)

        # TC3: the background checks finish.
        processing = [
            item.body["upload_id"] for item in items if item.body and item.body["status"] == "processing"
        ]
        print(f"\nTC3: waiting for the background checks on {len(processing)} chapters...")
        started = time.perf_counter()
        latest = await wait_for_processing(client, processing, args.wait)
        background = time.perf_counter() - started
        for item in items:
            if item.body and item.body["upload_id"] in latest:
                item.body = latest[item.body["upload_id"]]
        left = [i for i in items if i.body and i.body["status"] == "processing"]
        tc3 = Case("TC3", "Background checks", passed=not left)
        tc3.details += [
            f"{len(processing)} chapters checked in {background:.0f} s"
            + (f" ({len(processing) / background:.1f} per second)" if background else ""),
            f"Still processing after {args.wait:.0f} s: {len(left)}",
        ]
        cases.append(tc3)

        final = [item.body for item in items if item.body]
        statuses = Counter(b["status"] for b in final)
        matches = Counter(b["duplicate"]["match_type"] for b in final if b["duplicate"]["match_type"])
        outliers = [b for b in final if b["duration"]["is_outlier"]]
        scores = Counter(b["quality"]["score"] for b in final)
        spec = sum(1 for b in final if b["quality"]["meets_retail_spec"])
        report["outcomes"] = {
            "statuses": dict(statuses),
            "matches": dict(matches),
            "outliers": len(outliers),
            "quality_scores": {str(k): v for k, v in sorted(scores.items())},
            "meets_retail_spec": spec,
            "background_seconds": background,
        }

        # TC4: real files copied three ways, sent in parallel; each copy is a duplicate of its original.
        originals = [item for item in items if item.body and item.body["status"] != "duplicate"]
        step = max(1, len(originals) // max(1, args.duplicates))
        sample = originals[::step][: args.duplicates]
        other_book = f"lt-{run[2:8]}-{run[9:]}-other"
        await client.post("/api/books", json={"title": "Load test other book", "book_id": other_book})
        print(f"\nTC4: sending {len(sample)} files again, renamed, re-tagged and into another book...")
        dup_slots = asyncio.Semaphore(args.concurrency)
        wrong: list[str] = []
        kinds = Counter()

        async def copy(item: Sent, kind: str) -> None:
            async with dup_slots:
                name = f"{kind}-copy-of-{item.path.name}"
                book = other_book if kind == "other-book" else item.book.book_id
                if kind == "retagged":
                    content = retagged(item.path.read_bytes())
                    response = await post_file(client, name, content, {"book_id": book})
                else:
                    with item.path.open("rb") as handle:
                        response = await post_file(client, name, handle, {"book_id": book})
            body = response.json() if response.status_code in (200, 201) else {}
            dup = body.get("duplicate") or {}
            original = item.body["duplicate"].get("original_upload_id") or item.body["upload_id"]
            if response.status_code != 200 or not dup.get("is_duplicate"):
                wrong.append(f"{kind} {item.path.name}: HTTP {response.status_code}, not a duplicate")
            elif dup.get("original_upload_id") not in (item.body["upload_id"], original):
                wrong.append(f"{kind} {item.path.name}: points to another upload")
            elif kind == "other-book" and dup.get("original_book_id") != item.book.book_id:
                wrong.append(f"{kind} {item.path.name}: names book {dup.get('original_book_id')}")
            else:
                kinds[kind] += 1

        await asyncio.gather(
            *(copy(item, kind) for item in sample for kind in ("renamed", "retagged", "other-book"))
        )
        other = await client.get(f"/api/books/{other_book}")
        added = len(other.json()["chapters"]) if other.status_code == 200 else -1
        if added:
            wrong.append(f"the other book got {added} chapters; copies must not be added")
        tc4 = Case("TC4", "Exact duplicates", passed=bool(sample) and not wrong)
        tc4.details += [
            f"{len(sample) * 3} copies of {len(sample)} files sent in parallel",
            "Caught: "
            + ", ".join(f"{k} {kinds[k]}/{len(sample)}" for k in ("renamed", "retagged", "other-book")),
            "Nothing stored twice, and nothing added to the other book" if not added else "",
        ]
        tc4.details = [d for d in tc4.details if d] + [f"FAILED {w}" for w in wrong[:10]]
        if not originals:
            tc4.details.append(ALREADY_STORED)
        cases.append(tc4)

        # TC5: the same recording re-encoded (new bytes) for the same chapter opens a review.
        settled = [i for i in originals if i.body["status"] == "active" and i.body["chapter_number"]]
        settled.sort(key=lambda i: abs(i.path.stat().st_size - 15 * 1024**2))  # about 15 MB: quick
        near_sample = settled[: args.near]
        print(f"\nTC5: re-encoding {len(near_sample)} files and sending them for the same chapter...")
        near_sent: list[tuple[Sent, dict | None, str | None]] = []
        with tempfile.TemporaryDirectory() as tmp:
            for item in near_sample:
                bitrate = 128 if (item.body["quality"]["signals"]["bitrate_kbps"] or 0) >= 160 else 192
                target = Path(tmp) / f"reencoded-{item.path.stem}.mp3"
                encode = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-v", "error", "-y", "-i", str(item.path), "-map", "0:a",
                    "-codec:a", "libmp3lame", "-b:a", f"{bitrate}k", str(target),
                )  # fmt: skip
                if await encode.wait() != 0:
                    near_sent.append((item, None, "ffmpeg could not re-encode it"))
                    continue
                with target.open("rb") as handle:
                    response = await post_file(
                        client,
                        target.name,
                        handle,
                        {"book_id": item.book.book_id, "chapter_number": str(item.chapter)},
                    )
                ok = response.status_code in (200, 201)
                near_sent.append((item, response.json() if ok else None, None if ok else response.text[:200]))
        near_ids = [b["upload_id"] for _, b, _ in near_sent if b and b["status"] == "processing"]
        near_latest = await wait_for_processing(client, near_ids, args.wait)
        near_wrong: list[str] = []
        similarities: list[float] = []
        for item, body, error in near_sent:
            if body is None:
                near_wrong.append(f"{item.path.name}: {error}")
                continue
            body = near_latest.get(body["upload_id"], body)
            dup = body["duplicate"]
            if body["status"] != "pending_review" or dup["match_type"] != "near":
                near_wrong.append(f"{item.path.name}: became {body['status']} with match {dup['match_type']}")
            elif dup["original_upload_id"] != item.body["upload_id"]:
                near_wrong.append(f"{item.path.name}: matched another chapter")
            else:
                similarities.append(dup["similarity"] or 0)
        tc5 = Case("TC5", "Near-duplicates", passed=bool(near_sent) and not near_wrong)
        tc5.details += [
            f"{len(near_sent) - len(near_wrong)} of {len(near_sent)} re-encoded copies opened a review"
            " against their original",
        ]
        if similarities:
            tc5.details.append(
                f"Shared audio: {min(similarities):.0%} to {max(similarities):.0%}"
                " (95% or more means the same recording)"
            )
        tc5.details += [f"FAILED {w}" for w in near_wrong[:10]]
        if not originals:
            tc5.details.append(ALREADY_STORED)
        cases.append(tc5)

        # TC6: one new file sent many times at once.
        smallest = min(all_files, key=lambda p: p.stat().st_size)
        payload = with_random_tail(smallest.read_bytes())
        race_book = f"lt-{run[2:8]}-{run[9:]}-race"
        await client.post("/api/books", json={"title": "Load test race", "book_id": race_book})
        print(f"\nTC6: sending {args.race} identical new files at the same instant...")
        responses = await asyncio.gather(
            *(post_file(client, f"race-{n}.mp3", payload, {"book_id": race_book}) for n in range(args.race)),
            return_exceptions=True,
        )
        race_codes = Counter(r.status_code if isinstance(r, httpx.Response) else 0 for r in responses)
        created = [
            r.json()["upload_id"] for r in responses if isinstance(r, httpx.Response) and r.status_code == 201
        ]
        pointing = {
            r.json()["duplicate"]["original_upload_id"]
            for r in responses
            if isinstance(r, httpx.Response) and r.status_code == 200
        }
        race_ok = race_codes == Counter({201: 1, 200: args.race - 1}) and pointing == set(created)
        tc6 = Case("TC6", "Race", passed=race_ok)
        tc6.details += [
            f"{args.race} copies of a {len(payload) / 1024**2:.1f} MB file: "
            + ", ".join(f"{c or 'no response'}: {n}" for c, n in sorted(race_codes.items())),
            "Every duplicate points to the one original"
            if pointing == set(created)
            else "Duplicates disagree",
        ]
        cases.append(tc6)

        # TC7: at most one active file per chapter, in every book.
        print("\nTC7: checking every book's chapters...")
        clashes = []
        for book in books:
            response = await client.get(f"/api/books/{book.book_id}")
            if response.status_code != 200:
                clashes.append(f"{book.title}: HTTP {response.status_code}")
                continue
            active = Counter(
                c["chapter_number"] for c in response.json()["chapters"] if c["status"] == "active"
            )
            clashes += [f"{book.title}: chapter {n} has {k} active files" for n, k in active.items() if k > 1]
        tc7 = Case("TC7", "One file per chapter", passed=not clashes)
        tc7.details += [f"{len(books)} books checked, {len(clashes)} problems", *clashes[:10]]
        cases.append(tc7)

    # The report.
    passed = all(c.passed for c in cases)
    lines = [
        f"# Load test, {datetime.now(UTC):%Y-%m-%d %H:%M} UTC",
        "",
        f"Library: {len(books)} books, {len(all_files)} MP3 files, {total_bytes / 1024**3:.2f} GB. "
        f"API: {args.url}, {args.concurrency} uploads in flight.",
        "",
        "| Test case | Result | Details |",
        "|---|---|---|",
    ]
    for case in cases:
        details = "<br>".join(d.replace("|", "/") for d in case.details)
        lines.append(f"| {case.code} {case.name} | {'PASSED' if case.passed else 'FAILED'} | {details} |")
    lines += [
        "",
        "## What the files became",
        "",
        "Statuses: " + ", ".join(f"{s} {n}" for s, n in sorted(statuses.items())),
        "",
        "Matches found: " + (", ".join(f"{m} {n}" for m, n in sorted(matches.items())) or "none"),
        "",
        f"Duration outliers: {len(outliers)}. Meets the retail spec: {spec} of {len(final)}.",
        "",
        "Quality scores: " + ", ".join(f"{s}/10: {n}" for s, n in sorted(scores.items(), reverse=True)),
        "",
        f"**Overall: {'PASSED' if passed else 'FAILED'}**",
    ]
    report["cases"] = [
        {"code": c.code, "name": c.name, "passed": c.passed, "details": c.details} for c in cases
    ]
    report["books"] = [{"title": b.title, "book_id": b.book_id, "files": len(b.files)} for b in books]
    report["passed"] = passed

    args.out.mkdir(parents=True, exist_ok=True)
    md_path = args.out / f"load-test-{run}.md"
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (args.out / f"load-test-{run}.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("\n" + "\n".join(lines))
    print(f"\nReport: {md_path} (and .json)")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
