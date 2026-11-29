"""Runs the storage cleanup now, instead of waiting for the worker's nightly run.

    docker compose exec worker python scripts/cleanup.py --dry-run
    docker compose exec worker python scripts/cleanup.py

--dry-run only counts what would go. See app/services/cleanup.py for what is removed, and
CLEANUP_GRACE_SECONDS / RETIRED_RETENTION_DAYS to change how old things must be.
"""

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
from app.db.session import create_engine, create_sessionmaker
from app.services.cleanup import Cleanup


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--dry-run", action="store_true", help="count only, remove nothing")
    args = parser.parse_args()

    settings = get_settings()
    engine = create_engine(settings)
    try:
        report = await Cleanup(create_sessionmaker(engine), settings).run(dry_run=args.dry_run)
    finally:
        await engine.dispose()
    print(report.summary())
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
