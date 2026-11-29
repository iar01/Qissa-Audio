"""Shared fixtures. Integration tests run against a real Postgres.

Start one with:  docker compose --profile test up -d db-test
It listens on localhost:5433. Override with TEST_DATABASE_URL.

Production queries go through PgBouncer in transaction mode. The tests-pgbouncer service in
docker-compose.yml runs this suite that way: TEST_DATABASE_URL points at PgBouncer,
TEST_DB_PGBOUNCER=1 sets the app up for it, and TEST_MIGRATION_DATABASE_URL lets the
migrations go straight to Postgres, as the migrate service does.

Redis (for the live-event tests) defaults to localhost:6379 database 1, which outside Docker is
the WSL Redis. Override with TEST_REDIS_URL. Without Redis those tests are skipped.

Every route but health and sign-in needs a signed-in user, so `client` is signed in as a
member. `anon_client` is not; tests/integration/test_auth.py covers signing in itself.
"""

import os
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from redis.exceptions import RedisError
from sqlalchemy import text

from app.config import Settings
from app.db.models import User
from app.main import create_app
from app.services.auth import AuthService, hash_password

BACKEND_DIR = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://qissa:qissa@localhost:5433/qissa_test"
)
TEST_MIGRATION_DATABASE_URL = os.environ.get("TEST_MIGRATION_DATABASE_URL", TEST_DATABASE_URL)
TEST_DB_PGBOUNCER = os.environ.get("TEST_DB_PGBOUNCER") == "1"
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/1")
TEST_EMAIL = "narrator@example.com"
TEST_PASSWORD = "a long test password"


@pytest.fixture(scope="session")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    return Settings(
        _env_file=None,  # ignore any backend/.env during tests
        database_url=TEST_DATABASE_URL,
        db_pgbouncer=TEST_DB_PGBOUNCER,
        audio_dir=tmp_path_factory.mktemp("audio"),
        # The fixture MP3s are a few seconds long, so lower the absolute minimum.
        # The 60-second default is covered by the unit tests.
        outlier_min_seconds=1,
        max_upload_mb=1,  # keeps the oversized-upload test small
        redis_url=TEST_REDIS_URL,
        events_channel="qissa:test-events",
        # Run the background step inside the request, so each test sees the final result.
        # tests/integration/test_processing.py covers the queued path.
        inline_jobs=True,
        rate_limit_prefix="qissa:test-rl",
    )


@pytest.fixture(scope="session")
def password_hash() -> str:
    # scrypt is slow on purpose; hash the test password once, not once per test.
    return hash_password(TEST_PASSWORD)


@pytest.fixture(scope="session")
def migrated_db(settings: Settings) -> None:
    """Rebuild the schema from the migrations once per test run, which also tests the migrations."""
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    config.set_main_option("sqlalchemy.url", TEST_MIGRATION_DATABASE_URL.replace("%", "%%"))
    command.downgrade(config, "base")
    command.upgrade(config, "head")


@pytest.fixture
async def app(settings: Settings, migrated_db: None) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        await reset(application)
        yield application


async def reset(application: FastAPI) -> None:
    """Empties every table, and forgets the sign-in attempts and uploads counted so far."""
    async with application.state.engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE recording_chunks, recordings, duplicate_reviews, uploads, audio_files, books,"
                " authors, user_sessions, users"
                " RESTART IDENTITY CASCADE"
            )
        )
    redis = application.state.redis
    prefix = application.state.settings.rate_limit_prefix
    try:
        keys = [key async for key in redis.scan_iter(match=f"{prefix}:*")]
        if keys:
            await redis.delete(*keys)
    except (RedisError, OSError, TimeoutError):
        pass  # no Redis: the limits are skipped anyway


async def sign_in(application: FastAPI, password_hash: str, *, role: str = "member") -> tuple[User, str]:
    """Adds a user and a session for them, without the slow password check. Returns the token."""
    async with application.state.sessionmaker() as session:
        user = User(email=TEST_EMAIL, name="Test Narrator", password_hash=password_hash, role=role)
        session.add(user)
        await session.flush()
        signed_in = await AuthService(session, application.state.settings).sign_in(user, "pytest")
    return user, signed_in.token


def signed_in_client(application: FastAPI, token: str) -> httpx.AsyncClient:
    cookies = {application.state.settings.session_cookie_name: token}
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://test", cookies=cookies
    )


@pytest.fixture
async def user_token(app: FastAPI, password_hash: str) -> str:
    _, token = await sign_in(app, password_hash)
    return token


@pytest.fixture
async def client(app: FastAPI, user_token: str) -> AsyncIterator[httpx.AsyncClient]:
    async with signed_in_client(app, user_token) as http:
        yield http


@pytest.fixture
async def anon_client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
        yield http


@pytest.fixture
def fixture_bytes():
    """Reads a file from tests/fixtures."""

    def read(name: str) -> bytes:
        return (FIXTURES / name).read_bytes()

    return read
