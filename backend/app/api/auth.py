"""Sign-in, sign-out, the current user, and user management for admins.

Every other router is mounted with `require_user` (app/main.py), so a request without a valid
session cookie gets 401 `not_signed_in` before it reaches the route. POST /api/upload is checked
earlier still, by UploadGateMiddleware (app/api/limits.py), because FastAPI reads a form body
before it runs dependencies and a rejected upload should not be received first.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app import metrics
from app.api.errors import AppError
from app.config import Settings
from app.db.models import User
from app.db.session import get_session
from app.services.auth import AuthService, UserExistsError
from app.services.ratelimit import RateLimiter, Verdict

router = APIRouter(tags=["auth"])

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class UserOut(BaseModel):
    id: str
    email: str
    name: str
    role: Literal["admin", "member"]
    created_at: datetime
    last_login_at: datetime | None

    @classmethod
    def of(cls, user: User) -> "UserOut":
        return cls(
            id=str(user.id),
            email=user.email,
            name=user.name,
            role=user.role,  # type: ignore[arg-type]
            created_at=user.created_at,
            last_login_at=user.last_login_at,
        )


class UserIn(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL_PATTERN)
    name: str = Field(min_length=1, max_length=100)
    password: str = Field(max_length=200)
    role: Literal["admin", "member"] = "member"


def _limiter(request: Request) -> RateLimiter:
    settings: Settings = request.app.state.settings
    return RateLimiter(request.app.state.redis, settings.rate_limit_prefix)


def _client_ip(request: Request) -> str:
    # Uvicorn takes the address from X-Forwarded-For behind the load balancer.
    return request.client.host if request.client else "unknown"


def _too_many(retry_after: int, message: str) -> AppError:
    metrics.RATE_LIMITED.labels("login").inc()
    return AppError(
        status.HTTP_429_TOO_MANY_REQUESTS, "rate_limited", message, headers={"Retry-After": str(retry_after)}
    )


async def user_for_cookie(app: Any, token: str | None) -> User | None:
    """The user a session cookie belongs to. Uses its own short database session, so a
    long-lived response such as the live event stream does not hold a connection open."""
    if not token:
        return None
    async with app.state.sessionmaker() as session:
        return await AuthService(session, app.state.settings).user_for_token(token)


async def require_user(request: Request) -> User:
    """Dependency for every protected route: the signed-in user, or 401."""
    user = getattr(request.state, "user", None)  # already checked by UploadGateMiddleware
    if user is None:
        settings: Settings = request.app.state.settings
        user = await user_for_cookie(request.app, request.cookies.get(settings.session_cookie_name))
    if user is None:
        raise AppError(status.HTTP_401_UNAUTHORIZED, "not_signed_in", "Sign in to continue.")
    request.state.user = user
    return user


async def require_admin(user: Annotated[User, Depends(require_user)]) -> User:
    if user.role != "admin":
        raise AppError(status.HTTP_403_FORBIDDEN, "admin_only", "Only an admin can do this.")
    return user


async def check_upload_rate(app: Any, user: User) -> Verdict:
    """One more chapter upload for this user this minute. The browser waits out Retry-After."""
    settings: Settings = app.state.settings
    limiter = RateLimiter(app.state.redis, settings.rate_limit_prefix)
    return await limiter.hit(f"upload:{user.id}", settings.uploads_per_minute, 60)


def _set_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_days * 24 * 3600,
        httponly=True,  # page scripts cannot read it
        samesite="lax",  # not sent on cross-site POSTs, which blocks CSRF from other sites
        secure=settings.cookie_secure,
        path="/",
    )


@router.post("/auth/login", response_model=UserOut, summary="Sign in with email and password")
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserOut:
    """Sets the session cookie. Wrong email and wrong password give the same 401, so the answer
    does not reveal who has an account. Attempts are limited per address and email."""
    settings: Settings = request.app.state.settings
    limiter = _limiter(request)
    ip = _client_ip(request)
    email = body.email.strip().lower()
    for key, limit in (
        (f"login:{ip}:{email}", settings.login_attempts_per_email),
        (f"login:{ip}", settings.login_attempts_per_ip),
    ):
        verdict = await limiter.hit(key, limit, settings.login_window_seconds)
        if not verdict.allowed:
            minutes = max(1, round(verdict.retry_after / 60))
            raise _too_many(verdict.retry_after, f"Too many sign-in attempts. Try again in {minutes} min.")

    service = AuthService(session, settings)
    user = await service.authenticate(email, body.password)
    if user is None:
        raise AppError(status.HTTP_401_UNAUTHORIZED, "invalid_credentials", "Wrong email or password.")
    signed_in = await service.sign_in(user, request.headers.get("user-agent"))
    await limiter.clear(f"login:{ip}:{email}")
    _set_cookie(response, settings, signed_in.token)
    return UserOut.of(user)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Sign out this browser")
async def logout(request: Request, session: Annotated[AsyncSession, Depends(get_session)]) -> Response:
    settings: Settings = request.app.state.settings
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        await AuthService(session, settings).sign_out(token)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        settings.session_cookie_name, path="/", httponly=True, samesite="lax", secure=settings.cookie_secure
    )
    return response


@router.get("/auth/me", response_model=UserOut, summary="The signed-in user")
async def me(user: Annotated[User, Depends(require_user)]) -> UserOut:
    return UserOut.of(user)


@router.get("/users", response_model=list[UserOut], summary="Everyone who can sign in (admin)")
async def list_users(
    request: Request,
    _: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[UserOut]:
    users = await AuthService(session, request.app.state.settings).list_users()
    return [UserOut.of(user) for user in users]


@router.post(
    "/users", response_model=UserOut, status_code=status.HTTP_201_CREATED, summary="Add a user (admin)"
)
async def create_user(
    body: UserIn,
    request: Request,
    _: Annotated[User, Depends(require_admin)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> UserOut:
    settings: Settings = request.app.state.settings
    if len(body.password) < settings.password_min_length:
        raise AppError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "password_too_short",
            f"Use at least {settings.password_min_length} characters.",
        )
    try:
        user = await AuthService(session, settings).create_user(
            body.email, body.name, body.password, body.role
        )
    except UserExistsError:
        raise AppError(status.HTTP_409_CONFLICT, "user_exists", "Someone already has this email.") from None
    return UserOut.of(user)
