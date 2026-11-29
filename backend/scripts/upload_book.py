"""Real-data test: uploads a folder of chapter MP3s into one book, as a narrator would.

Every MP3 in the folder becomes a chapter, in natural filename order (chapter 2 before chapter
10), with its filename as the chapter title. Uploads run N at a time through the API (or the
load balancer). Then it waits for the background step (fingerprints, retake check, loudness)
to finish for every file and reports:

- upload throughput (files/s and MB/s) and latency,
- how long the background step took for the whole book,
- what each file became: active chapter, exact duplicate, near-duplicate or retake (waiting
  for a choice), and which files were flagged as duration outliers,
- whether the book passes the retail readiness check for ACX, and what fails.

Run it twice on the same folder: the second run must report every file as an exact duplicate.
Uploads over the per-user limit (UPLOADS_PER_MINUTE) wait out the 429 and are sent again, so
the throughput figures include that wait; start the API with UPLOADS_PER_MINUTE=0 to measure
the raw speed.

Usage (start the stack first; the folder is mounted read-only at /audio):
    docker compose --profile test run --rm -v "<folder>:/audio:ro" tests \\
        python scripts/upload_book.py --url http://lb:8000 --folder /audio --title "Load test book"
"""

import argparse
import asyncio
import re
import statistics
import sys
import time
from collections import Counter
from pathlib import Path

import httpx
from signin import add_arguments, sign_in

MAX_RATE_LIMIT_WAITS = 10


def natural_key(path: Path) -> list:
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name)]


def ms_line(seconds: list[float]) -> str:
    ms = sorted(s * 1000 for s in seconds)
    if not ms:
        return "no data"
    if len(ms) < 2:
        return f"{ms[0]:.0f} ms"
    cuts = statistics.quantiles(ms, n=100, method="inclusive")
    return f"p50 {cuts[49]:.0f} ms   p95 {cuts[94]:.0f} ms   max {ms[-1]:.0f} ms"


async def upload_all(
    client: httpx.AsyncClient, files: list[Path], book_id: str, concurrency: int
) -> list[tuple[Path, int, float, dict | None, str | None]]:
    slots = asyncio.Semaphore(concurrency)
    results: list[tuple[Path, int, float, dict | None, str | None]] = []

    async def one(number: int, path: Path) -> None:
        async with slots:
            started = time.perf_counter()
            for _ in range(MAX_RATE_LIMIT_WAITS + 1):
                try:
                    with path.open("rb") as handle:  # streamed, never read whole into memory
                        response = await client.post(
                            "/api/upload",
                            files={"file": (path.name, handle, "audio/mpeg")},
                            data={
                                "book_id": book_id,
                                "chapter_number": str(number),
                                "chapter_title": path.stem[:200],
                            },
                        )
                except httpx.HTTPError as exc:
                    error = f"{type(exc).__name__}: {exc}"
                    results.append((path, 0, time.perf_counter() - started, None, error))
                    return
                if response.status_code != 429:
                    break
                # Over the per-user upload limit: wait as the browser does, then send it again.
                await asyncio.sleep(int(response.headers.get("retry-after", "5")))
            elapsed = time.perf_counter() - started
            ok = response.status_code in (200, 201)
            body = response.json() if ok else None
            error = None if ok else f"HTTP {response.status_code}: {response.text[:200]}"
            results.append((path, response.status_code, elapsed, body, error))

    await asyncio.gather(*(one(i, p) for i, p in enumerate(files, start=1)))
    return results


async def wait_for_processing(
    client: httpx.AsyncClient, ids: list[str], limit_seconds: float
) -> dict[str, dict]:
    """Polls each upload until none is processing, or the timeout passes."""
    latest: dict[str, dict] = {}
    pending = set(ids)
    deadline = time.monotonic() + limit_seconds
    while pending and time.monotonic() < deadline:
        for upload_id in list(pending):
            response = await client.get(f"/api/uploads/{upload_id}")
            if response.status_code == 200:
                latest[upload_id] = response.json()
                if latest[upload_id]["status"] != "processing":
                    pending.discard(upload_id)
        if pending:
            print(f"  {len(pending)} still processing...", flush=True)
            await asyncio.sleep(5)
    return latest


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--title", default="Load test book")
    parser.add_argument("--book-id", help="add to this existing book instead of creating one")
    parser.add_argument("--concurrency", type=int, default=6, help="uploads in flight at once")
    parser.add_argument(
        "--match", default="*.mp3", help='only files matching this pattern, e.g. "Chapter *.mp3"'
    )
    parser.add_argument("--limit", type=int, default=0, help="only the first N files (0: all)")
    parser.add_argument("--wait", type=float, default=1800, help="seconds to wait for the background step")
    add_arguments(parser)
    args = parser.parse_args()

    files = sorted((p for p in args.folder.glob(args.match) if p.suffix.lower() == ".mp3"), key=natural_key)
    if args.limit:
        files = files[: args.limit]
    if not files:
        print(f"No .mp3 files in {args.folder}")
        return 1
    total_mb = sum(p.stat().st_size for p in files) / 1024 / 1024

    timeout = httpx.Timeout(600, connect=10)
    async with httpx.AsyncClient(base_url=args.url, timeout=timeout) as client:
        if not await sign_in(client, args):
            return 1
        book_id = args.book_id
        if not book_id:
            response = await client.post("/api/books", json={"title": args.title})
            response.raise_for_status()
            book_id = response.json()["book_id"]
        print(f"Book '{book_id}': {len(files)} files, {total_mb:.0f} MB, {args.concurrency} at a time")

        started = time.perf_counter()
        results = await upload_all(client, files, book_id, args.concurrency)
        wall = time.perf_counter() - started
        codes = Counter(code for _, code, _, _, _ in results)
        print(f"\nUploads: {len(results)} in {wall:.1f} s")
        print(f"  throughput  {len(results) / wall:.1f} files/s, {total_mb / wall:.1f} MB/s")
        print(f"  latency     {ms_line([s for _, code, s, _, _ in results if code in (200, 201)])}")
        print("  responses   " + ", ".join(f"{c or 'no response'}: {n}" for c, n in sorted(codes.items())))
        errors = [f"{path.name}: {error}" for path, _, _, _, error in results if error]
        for line in errors[:10]:
            print(f"  FAILED {line}")

        bodies = {body["upload_id"]: (path, body) for path, _, _, body, _ in results if body}
        exact = [(path, body) for path, body in bodies.values() if body["duplicate"]["match_type"] == "exact"]
        print(f"\nBackground step for {len(bodies) - len(exact)} new files:")
        started = time.perf_counter()
        latest = await wait_for_processing(
            client, [i for i, (_, b) in bodies.items() if b["status"] == "processing"], args.wait
        )
        print(f"  done in {time.perf_counter() - started:.0f} s")
        final = {i: latest.get(i, body) for i, (_, body) in bodies.items()}

        statuses = Counter(b["status"] for b in final.values())
        print("\nWhat each file became: " + ", ".join(f"{s}: {n}" for s, n in sorted(statuses.items())))
        for upload_id, body in final.items():
            match = body["duplicate"]["match_type"]
            if match:
                original = body["duplicate"].get("original_chapter_title") or body["duplicate"].get(
                    "original_filename"
                )
                similarity = body["duplicate"].get("similarity")
                score = f" ({similarity:.2f})" if similarity is not None else ""
                print(f"  {match:<8}{score:<7} {bodies[upload_id][0].name}  ->  {original}")
        outliers = [
            (bodies[i][0].name, b["duration"]) for i, b in final.items() if b["duration"]["is_outlier"]
        ]
        print(f"\nDuration outliers: {len(outliers)}")
        for name, duration in outliers[:20]:
            print(f"  {duration['formatted']:>8}  {name}: {duration['outlier_reason']}")
        scores = Counter(b["quality"]["score"] for b in final.values())
        print("Quality scores: " + ", ".join(f"{s}/10: {n}" for s, n in sorted(scores.items(), reverse=True)))

        readiness = await client.get(
            f"/api/books/{book_id}/readiness", params={"retailer": "acx"}, timeout=1800
        )
        if readiness.status_code == 200:
            data = readiness.json()
            print(f"\nACX readiness: {'READY' if data['ready'] else 'NOT READY'} ({data['failing']} failing)")
            for check in data["checks"]:
                if check["status"] == "fail":
                    print(f"  - {check['label']}: {check['detail']} ({len(check['chapters'])} chapters)")

    print("\nPASSED: every upload answered" if not errors else f"\nFAILED: {len(errors)} uploads failed")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
