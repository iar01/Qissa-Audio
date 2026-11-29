"""Blocks audio files from being committed, except the small synthetic test fixtures.

Real audiobooks (used for local experiments in backend/tests/fixtures) are copyrighted and far
too large for git. Allowed: lower-case names such as book_ch1.mp3, inside backend/tests/fixtures,
under 2.5 MB. Make new fixtures with backend/scripts/make_fixtures.sh.
"""

import re
import sys
from pathlib import Path

AUDIO = {".mp3", ".wav", ".m4a", ".m4b", ".aac", ".flac", ".ogg", ".opus", ".webm", ".wma", ".aiff"}
FIXTURES = ("backend", "tests", "fixtures")
FIXTURE_NAME = re.compile(r"^[a-z0-9_]+\.mp3$")
MAX_BYTES = 2_500_000


def problem(path: Path) -> str | None:
    if path.suffix.lower() not in AUDIO:
        return None
    if path.parts[:3] != FIXTURES or not FIXTURE_NAME.match(path.name):
        return "audio outside the test fixtures (or not a lower_case fixture name)"
    if path.exists() and path.stat().st_size > MAX_BYTES:
        return "fixture larger than 2.5 MB"
    return None


def main(files: list[str]) -> int:
    bad = [(f, reason) for f in files if (reason := problem(Path(f)))]
    for f, reason in bad:
        print(f"{f}: {reason}")
    if bad:
        print("Unstage these with `git restore --staged <file>`. Real audiobooks never go in git.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
