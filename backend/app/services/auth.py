"""Users, passwords and sign-in sessions.

Passwords are hashed with scrypt from the standard library (memory-hard, so guessing on a GPU
is slow) and a random salt per user. The stored form, `scrypt$n$r$p$salt$hash`, carries its own
parameters, so they can be raised later without breaking existing passwords.

A sign-in creates a random 32-byte token. The browser keeps it in an HttpOnly cookie; the
database keeps only its SHA-256, so a leaked table or backup cannot be used to sign in.
Sessions slide: each visit pushes the expiry out, written at most every few minutes.
"""

import base64
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.models import USER_ROLES, User, UserSession

SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
SALT_BYTES = 16
TOKEN_BYTES = 32
# Writing last_seen_at on every request would turn every read into a write.
TOUCH_EVERY = timedelta(minutes=5)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=32)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = _unb64(digest)
        actual = hashlib.scrypt(
            password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# Checked against when the email is unknown, so a wrong email takes as long as a wrong password
# and response times do not reveal who has an account.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_email(email: str) -> str:
    return email.strip().lower()


class UserExistsError(Exception):
    pass


@dataclass(frozen=True)
class SignedIn:
    user: User
    token: str
    expires_at: datetime


class AuthService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def create_user(self, email: str, name: str, password: str, role: str = "member") -> User:
        if role not in USER_ROLES:
            raise ValueError(f"role must be one of {USER_ROLES}")
        email = normalize_email(email)
        exists = await self.session.scalar(select(User.id).where(User.email == email))
        if exists is not None:
            raise UserExistsError(email)
        user = User(email=email, name=name.strip(), password_hash=hash_password(password), role=role)
        self.session.add(user)
        await self.session.commit()
        return user

    async def authenticate(self, email: str, password: str) -> User | None:
        user = await self.session.scalar(select(User).where(User.email == normalize_email(email)))
        if user is None:
            verify_password(password, _DUMMY_HASH)
            return None
        return user if verify_password(password, user.password_hash) else None

    async def sign_in(self, user: User, user_agent: str | None = None) -> SignedIn:
        token = secrets.token_urlsafe(TOKEN_BYTES)
        now = datetime.now(UTC)
        expires_at = now + timedelta(days=self.settings.session_days)
        self.session.add(
            UserSession(
                token_hash=hash_token(token),
                user_id=user.id,
                expires_at=expires_at,
                last_seen_at=now,
                user_agent=(user_agent or "")[:200] or None,
            )
        )
        user.last_login_at = now
        # Expired sessions of this user are no use to anyone; clear them while we are here.
        await self.session.execute(
            delete(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at < now)
        )
        await self.session.commit()
        return SignedIn(user, token, expires_at)

    async def user_for_token(self, token: str) -> User | None:
        """The signed-in user for a cookie token, or None. Slides the expiry forward."""
        row = await self.session.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(UserSession.token_hash == hash_token(token))
        )
        found = row.first()
        if found is None:
            return None
        user_session, user = found
        now = datetime.now(UTC)
        if user_session.expires_at <= now:
            await self.session.delete(user_session)
            await self.session.commit()
            return None
        if now - user_session.last_seen_at >= TOUCH_EVERY:
            user_session.last_seen_at = now
            user_session.expires_at = now + timedelta(days=self.settings.session_days)
            await self.session.commit()
        return user

    async def sign_out(self, token: str) -> None:
        await self.session.execute(delete(UserSession).where(UserSession.token_hash == hash_token(token)))
        await self.session.commit()

    async def sign_out_everywhere(self, user_id: uuid.UUID) -> None:
        await self.session.execute(delete(UserSession).where(UserSession.user_id == user_id))
        await self.session.commit()

    async def list_users(self) -> list[User]:
        return list(await self.session.scalars(select(User).order_by(User.created_at)))


async def bootstrap_admin(sessionmaker: async_sessionmaker[AsyncSession], settings: Settings) -> bool:
    """Creates the ADMIN_EMAIL user when there are no users yet. True when it did.

    Several API processes start at once, so the insert is guarded by the unique email index and
    a second process simply finds the row already there.
    """
    if not (settings.admin_email and settings.admin_password):
        return False
    async with sessionmaker() as session:
        if await session.scalar(select(func.count()).select_from(User)):
            return False
        result = await session.execute(
            insert(User)
            .values(
                email=normalize_email(settings.admin_email),
                name=settings.admin_name,
                password_hash=hash_password(settings.admin_password),
                role="admin",
            )
            .on_conflict_do_nothing(index_elements=["email"])
        )
        await session.commit()
        return bool(result.rowcount)
