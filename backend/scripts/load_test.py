"""Load test for POST /api/upload: many parallel uploads, then a check that nothing went wrong.

Runs in two phases against a running API:

1. Mixed load. TOTAL uploads, CONCURRENCY at a time. Most are new content; a share
   (--duplicate-ratio) re-sends a file already sent, as a narrator re-uploading would.
2. Race. RACE copies of one brand-new file sent at the same instant. Exactly one must be
   stored as the original (201); every other copy must be reported as its duplicate (200).

Each upload is the source MP3 with 64 random bytes after its last frame, so every payload is
new content (a different tag would not do: tags are left out of the duplicate check) and still
plays as the same audio; decoders skip bytes that are not a frame.

Usage (inside Docker, nothing to install on the host; start the stack first). Uploads need a
signed-in user, and the default limit of UPLOADS_PER_MINUTE per user would turn most of a burst
this size into 429s, so start the API with the limit off:
    $env:UPLOADS_PER_MINUTE=0; docker compose up -d --build
    docker compose --profile test run --rm --build tests python scripts/load_test.py --url http://lb:8000

Or from a local venv with httpx installed:
    python scripts/load_test.py --url http://localhost:8000 --total 300 --concurrency 30 \
        --email admin@example.com --password ...

Exits with status 1 if any request failed or a correctness check did not hold.
"""

import argparse
import asyncio
import os
import statistics
import sys
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from signin import add_arguments, sign_in

DEFAULT_SOURCE = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "good_192k_cbr.mp3"


def with_random_tail(audio: bytes) -> bytes:
    """Appends 64 random bytes, which changes the audio hash as well as the file's."""
    return audio + os.urandom(64)


@dataclass
class Result:
    status: int  # 0 when the request never got a response
    seconds: float
    body: dict | None = None
    error: str | None = None


@dataclass
class Phase:
    name: str
    results: list[Result] = field(default_factory=list)
    wall_seconds: float = 0.0
    expected_new: int = 1  # how many 201s are right for this phase


async def send(client: httpx.AsyncClient, payload: bytes, name: str) -> Result:
    started = time.perf_counter()
    try:
        response = await client.post("/api/upload", files={"file": (name, payload, "audio/mpeg")})
    except httpx.HTTPError as exc:
        return Result(0, time.perf_counter() - started, error=f"{type(exc).__name__}: {exc}")
    elapsed = time.perf_counter() - started
    try:
        body = response.json()
    except ValueError:
        body = None
    error = (
        None if response.status_code in (200, 201) else f"HTTP {response.status_code}: {response.text[:200]}"
    )
    return Result(response.status_code, elapsed, body, error)


async def mixed_load(
    client: httpx.AsyncClient, audio: bytes, total: int, concurrency: int, dup_ratio: float
) -> Phase:
    phase = Phase("Mixed load")
    every = round(1 / dup_ratio) if dup_ratio > 0 else 0
    payloads: list[bytes] = []
    for i in range(total):
        # Every Nth upload repeats an earlier payload, the rest are new content.
        if every and i % every == every - 1 and payloads:
            payloads.append(payloads[i // 2])
        else:
            payloads.append(with_random_tail(audio))

    slots = asyncio.Semaphore(concurrency)

    async def one(i: int, payload: bytes) -> None:
        async with slots:
            phase.results.append(await send(client, payload, f"load-{i:05d}.mp3"))

    started = time.perf_counter()
    await asyncio.gather(*(one(i, p) for i, p in enumerate(payloads)))
    phase.wall_seconds = time.perf_counter() - started

    phase.expected_new = len(set(payloads))
    return phase


async def race(client: httpx.AsyncClient, audio: bytes, copies: int) -> Phase:
    phase = Phase("Race")
    payload = with_random_tail(audio)
    started = time.perf_counter()
    phase.results = list(
        await asyncio.gather(*(send(client, payload, f"race-{i:03d}.mp3") for i in range(copies)))
    )
    phase.wall_seconds = time.perf_counter() - started
    return phase


def latency_line(seconds: list[float]) -> str:
    ms = sorted(s * 1000 for s in seconds)
    if len(ms) < 2:
        return f"{ms[0]:.0f} ms" if ms else "no data"
    cuts = statistics.quantiles(ms, n=100, method="inclusive")
    return f"p50 {cuts[49]:.0f} ms   p95 {cuts[94]:.0f} ms   p99 {cuts[98]:.0f} ms   max {ms[-1]:.0f} ms"


def report(phase: Phase) -> list[str]:
    """Prints the phase and returns the problems found."""
    results = phase.results
    ok = [r for r in results if r.status in (200, 201)]
    codes = Counter(r.status for r in results)
    print(f"\n{phase.name}: {len(results)} uploads in {phase.wall_seconds:.1f} s")
    print(f"  throughput  {len(results) / phase.wall_seconds:.1f} uploads/s")
    print(f"  latency     {latency_line([r.seconds for r in ok])}")
    summary = ", ".join(f"{code or 'no response'}: {n}" for code, n in sorted(codes.items()))
    print(f"  responses   {summary}")

    problems = [f"{phase.name}: {r.error}" for r in results if r.error][:10]

    # Every duplicate must point at an upload that really was stored as new content.
    originals = {r.body["upload_id"] for r in ok if r.status == 201 and r.body}
    for r in ok:
        if r.status == 200 and r.body and r.body["duplicate"]["original_upload_id"] not in originals:
            problems.append(f"{phase.name}: a duplicate points at an original from outside this run")
            break

    # Same content must be stored once however many copies arrive together.
    expected_dupes = len(results) - phase.expected_new
    if codes[201] != phase.expected_new or codes[200] != expected_dupes:
        problems.append(
            f"{phase.name}: expected {phase.expected_new} new (201) and {expected_dupes} duplicates (200), "
            f"got {codes[201]} and {codes[200]}"
        )
    return problems


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--url", default="http://localhost:8000", help="API base URL")
    parser.add_argument("--total", type=int, default=200, help="uploads in the mixed phase")
    parser.add_argument("--concurrency", type=int, default=20, help="uploads in flight at once")
    parser.add_argument(
        "--duplicate-ratio", type=float, default=0.2, help="share of uploads that repeat a file"
    )
    parser.add_argument("--race", type=int, default=20, help="identical uploads sent at the same instant")
    parser.add_argument("--file", type=Path, default=DEFAULT_SOURCE, help="source MP3")
    add_arguments(parser)
    args = parser.parse_args()

    audio = args.file.read_bytes()
    limits = httpx.Limits(max_connections=max(args.concurrency, args.race))
    async with httpx.AsyncClient(base_url=args.url, timeout=120, limits=limits) as client:
        try:
            (await client.get("/api/health")).raise_for_status()
        except httpx.HTTPError as exc:
            print(f"The API at {args.url} is not healthy: {exc}", file=sys.stderr)
            return 1
        if not await sign_in(client, args):
            return 1

        print(
            f"Target {args.url}. Source {args.file.name} ({len(audio) / 1024:.0f} KB). "
            f"{args.total} uploads, {args.concurrency} at a time, {args.duplicate_ratio:.0%} repeats; "
            f"race of {args.race}."
        )
        phases = [
            await mixed_load(client, audio, args.total, args.concurrency, args.duplicate_ratio),
            await race(client, audio, args.race),
        ]

    problems = [problem for phase in phases for problem in report(phase)]
    if problems:
        print("\nFAILED")
        for problem in problems:
            print(f"  - {problem}")
        if any(result.status == 429 for phase in phases for result in phase.results):
            print("  Some uploads hit the per-user rate limit. Start the API with UPLOADS_PER_MINUTE=0.")
        return 1
    print("\nPASSED: no failed requests, every duplicate detected, exactly one original in the race.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
