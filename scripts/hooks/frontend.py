"""Runs a frontend check from a pre-commit hook (see .pre-commit-config.yaml).

    python scripts/hooks/frontend.py eslint|prettier|tsc|test [files...]

pre-commit passes paths from the repository root ("frontend/lib/api.ts"); the tools run inside
frontend/ with paths relative to it. Python rather than a shell script, so it behaves the same in
PowerShell, Git Bash and CI.
"""

import shutil
import subprocess
import sys
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def npx(*args: str) -> int:
    exe = shutil.which("npx")
    if exe is None:
        print("npx was not found. Install Node.js 22 and run `npm ci` in frontend/.", file=sys.stderr)
        return 1
    return subprocess.run([exe, "--no-install", *args], check=False, cwd=FRONTEND).returncode


def main(tool: str, files: list[str]) -> int:
    if not (FRONTEND / "node_modules").is_dir():
        print("frontend/node_modules is missing: run `npm ci` in frontend/ first.", file=sys.stderr)
        return 1
    paths = [str(Path(f).relative_to("frontend")) for f in files if Path(f).parts[:1] == ("frontend",)]
    if tool == "eslint":
        return npx("eslint", "--max-warnings=0", *paths) if paths else 0
    if tool == "prettier":
        return npx("prettier", "--check", "--ignore-unknown", *paths) if paths else 0
    if tool == "tsc":
        # Route types (LayoutProps, PageProps) come from `next typegen`; `next dev` makes them too.
        if not any((FRONTEND / ".next" / d / "types").is_dir() for d in ("", "dev")):
            code = npx("next", "typegen")
            if code:
                return code
        return npx("tsc", "--noEmit")
    if tool == "test":
        return npx("vitest", "run")
    print(f"unknown tool: {tool}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2:]))
