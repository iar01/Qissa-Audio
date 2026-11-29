"""Signs a script's HTTP client in, the way the browser does: POST /api/auth/login sets the
session cookie and httpx keeps it for every later request.

The account comes from --email and --password, or QISSA_EMAIL and QISSA_PASSWORD. The tests
service in docker-compose.yml sets those to the ADMIN_EMAIL account from .env.
"""

import argparse
import os
import sys

import httpx


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--email", default=os.environ.get("QISSA_EMAIL"), help="default: $QISSA_EMAIL")
    parser.add_argument(
        "--password", default=os.environ.get("QISSA_PASSWORD"), help="default: $QISSA_PASSWORD"
    )


async def sign_in(client: httpx.AsyncClient, args: argparse.Namespace) -> bool:
    if not (args.email and args.password):
        print(
            "Sign in first: pass --email and --password, or set QISSA_EMAIL and QISSA_PASSWORD.",
            file=sys.stderr,
        )
        return False
    response = await client.post("/api/auth/login", json={"email": args.email, "password": args.password})
    if response.status_code != 200:
        print(
            f"Could not sign in as {args.email}: HTTP {response.status_code} {response.text[:200]}",
            file=sys.stderr,
        )
        return False
    return True
