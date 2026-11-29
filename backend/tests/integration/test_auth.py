"""Signing in, signing out, admin-only routes and the rate limits.

The rate-limit tests need Redis (the limits are skipped without it, by design) and are skipped
when it is not reachable.
"""

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from fastapi import FastAPI
from redis.exceptions import RedisError
from sqlalchemy import func, select

from app.config import Settings
from app.db.models import Upload, UserSession
from app.main import create_app
from app.services.auth import hash_password, verify_password
from tests.conftest import TEST_EMAIL, TEST_PASSWORD, reset, sign_in, signed_in_client


async def login(http: httpx.AsyncClient, email: str = TEST_EMAIL, password: str = TEST_PASSWORD):
    return await http.post("/api/auth/login", json={"email": email, "password": password})


async def upload(http: httpx.AsyncClient, fixture_bytes, name: str = "good_192k_cbr.mp3") -> httpx.Response:
    return await http.post("/api/upload", files={"file": (name, fixture_bytes(name), "audio/mpeg")})


async def require_redis(application: FastAPI) -> None:
    try:
        await application.state.redis.ping()
    except (RedisError, OSError, TimeoutError):
        pytest.skip("Redis is not reachable, so rate limits are off")


def test_password_hash_round_trip() -> None:
    stored = hash_password("correct horse battery")

    assert stored.startswith("scrypt$")
    assert "correct horse" not in stored
    assert verify_password("correct horse battery", stored)
    assert not verify_password("correct horse batterY", stored)
    assert not verify_password("anything", "not-a-hash")
    assert hash_password("same") != hash_password("same")  # a new salt each time


async def test_protected_routes_need_a_session(anon_client: httpx.AsyncClient, fixture_bytes) -> None:
    for response in (
        await anon_client.get("/api/books"),
        await anon_client.get("/api/auth/me"),
        await upload(anon_client, fixture_bytes),
    ):
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "not_signed_in"

    health = await anon_client.get("/api/health")
    assert health.status_code == 200


async def test_a_made_up_cookie_is_refused(app: FastAPI) -> None:
    async with signed_in_client(app, "not-a-real-token") as http:
        response = await http.get("/api/books")

    assert response.status_code == 401


async def test_sign_in_sets_an_http_only_cookie(
    app: FastAPI, anon_client: httpx.AsyncClient, password_hash: str
) -> None:
    await sign_in(app, password_hash)

    response = await login(anon_client, email="  Narrator@Example.com ")

    assert response.status_code == 200
    assert response.json()["email"] == TEST_EMAIL
    assert "password_hash" not in response.json()
    cookie = response.headers["set-cookie"]
    assert cookie.startswith("qissa_session=")
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    me = await anon_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["name"] == "Test Narrator"
    assert me.json()["last_login_at"] is not None


async def test_wrong_password_and_unknown_email_look_the_same(
    app: FastAPI, anon_client: httpx.AsyncClient, password_hash: str
) -> None:
    await sign_in(app, password_hash)

    wrong_password = await login(anon_client, password="not it")
    unknown_email = await login(anon_client, email="nobody@example.com")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert "set-cookie" not in wrong_password.headers


async def test_sign_out_ends_the_session(app: FastAPI, client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/auth/me")).status_code == 200

    response = await client.post("/api/auth/logout")

    assert response.status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401
    async with app.state.sessionmaker() as session:
        assert await session.scalar(select(func.count()).select_from(UserSession)) == 0


async def test_uploads_record_who_sent_them(app: FastAPI, client: httpx.AsyncClient, fixture_bytes) -> None:
    response = await upload(client, fixture_bytes)

    assert response.status_code == 201
    async with app.state.sessionmaker() as session:
        row = await session.get(Upload, uuid.UUID(response.json()["upload_id"]))
        me = (await client.get("/api/auth/me")).json()
        assert str(row.uploaded_by) == me["id"]


async def test_only_an_admin_can_add_users(app: FastAPI, password_hash: str) -> None:
    body = {"email": "second@example.com", "name": "Second Narrator", "password": "another long one"}
    _, token = await sign_in(app, password_hash)  # a member
    async with signed_in_client(app, token) as http:
        as_member = await http.post("/api/users", json=body)
        async with app.state.engine.begin() as conn:
            await conn.exec_driver_sql("UPDATE users SET role = 'admin'")
        # The role is read on every request, so the same session is now an admin's.
        short = await http.post("/api/users", json={**body, "password": "short"})
        created = await http.post("/api/users", json=body)
        again = await http.post("/api/users", json={**body, "email": "SECOND@example.com"})
        listed = await http.get("/api/users")

    assert as_member.status_code == 403
    assert as_member.json()["error"]["code"] == "admin_only"
    assert short.status_code == 422
    assert short.json()["error"]["code"] == "password_too_short"
    assert created.status_code == 201
    assert created.json()["role"] == "member"
    assert again.status_code == 409
    assert [user["email"] for user in listed.json()] == [TEST_EMAIL, "second@example.com"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        assert (await login(http, "second@example.com", "another long one")).status_code == 200


@pytest.fixture
async def strict_app(settings: Settings, migrated_db: None) -> AsyncIterator[FastAPI]:
    application = create_app(
        settings.model_copy(
            update={"login_attempts_per_email": 3, "login_attempts_per_ip": 5, "uploads_per_minute": 2}
        )
    )
    async with application.router.lifespan_context(application):
        await reset(application)
        yield application


async def test_repeated_wrong_passwords_are_slowed_down(strict_app: FastAPI, password_hash: str) -> None:
    await require_redis(strict_app)
    await sign_in(strict_app, password_hash)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=strict_app), base_url="http://test"
    ) as http:
        guesses = [(await login(http, password=f"guess {n}")).status_code for n in range(4)]
        right_password = await login(http)

    assert guesses == [401, 401, 401, 429]
    assert right_password.status_code == 429  # still locked until the window ends
    assert right_password.json()["error"]["code"] == "rate_limited"
    assert int(right_password.headers["retry-after"]) > 0


async def test_attempts_from_one_address_are_capped_across_emails(strict_app: FastAPI) -> None:
    await require_redis(strict_app)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=strict_app), base_url="http://test"
    ) as http:
        codes = [(await login(http, email=f"user{n}@example.com")).status_code for n in range(6)]

    assert codes == [401, 401, 401, 401, 401, 429]


async def test_uploads_per_minute_are_capped_per_user(
    strict_app: FastAPI, password_hash: str, fixture_bytes
) -> None:
    await require_redis(strict_app)
    _, token = await sign_in(strict_app, password_hash)
    async with signed_in_client(strict_app, token) as http:
        codes = [(await upload(http, fixture_bytes)).status_code for _ in range(3)]
        limited = await upload(http, fixture_bytes)

    assert codes == [201, 200, 429]  # the second is an exact duplicate of the first
    assert limited.json()["error"]["code"] == "rate_limited"
    assert 0 < int(limited.headers["retry-after"]) <= 60
