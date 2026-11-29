"""Adds someone who can sign in, or sets a new password for an existing account.

    docker compose exec api python scripts/create_user.py --email narrator@example.com --name "Sara Khan"
    docker compose exec api python scripts/create_user.py --email admin@example.com --role admin
    docker compose exec api python scripts/create_user.py --email narrator@example.com --reset-password

The password is asked for at the prompt (not echoed), or read from QISSA_NEW_PASSWORD.
"""

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.config import get_settings
from app.db.models import User
from app.db.session import create_engine, create_sessionmaker
from app.services.auth import AuthService, UserExistsError, hash_password, normalize_email


def read_password(min_length: int) -> str:
    password = os.environ.get("QISSA_NEW_PASSWORD") or getpass.getpass("Password: ")
    if len(password) < min_length:
        sys.exit(f"Use at least {min_length} characters.")
    if "QISSA_NEW_PASSWORD" not in os.environ and getpass.getpass("Again: ") != password:
        sys.exit("The passwords do not match.")
    return password


async def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", help="shown in the header; defaults to the part before @")
    parser.add_argument("--role", choices=("admin", "member"), default="member")
    parser.add_argument(
        "--reset-password", action="store_true", help="set a new password and sign out everywhere"
    )
    args = parser.parse_args()

    settings = get_settings()
    engine = create_engine(settings)
    try:
        async with create_sessionmaker(engine)() as session:
            service = AuthService(session, settings)
            if args.reset_password:
                user = await session.scalar(select(User).where(User.email == normalize_email(args.email)))
                if user is None:
                    print(f"No account for {args.email}.")
                    return 1
                user.password_hash = hash_password(read_password(settings.password_min_length))
                await session.commit()
                await service.sign_out_everywhere(user.id)
                print(f"New password set for {user.email}. Their other sign-ins have ended.")
                return 0
            password = read_password(settings.password_min_length)
            name = args.name or args.email.split("@")[0]
            try:
                user = await service.create_user(args.email, name, password, args.role)
            except UserExistsError:
                print(f"{args.email} already has an account. Use --reset-password to change it.")
                return 1
            print(f"Added {user.email} ({user.role}).")
            return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
