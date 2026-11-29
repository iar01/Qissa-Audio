"""Checks on POST /api/upload that run before the body is read, so a rejected chapter is not
received first (FastAPI reads a form body before it runs route dependencies).

UploadSizeLimitMiddleware: rejects oversized uploads from the Content-Length header. The size
is enforced again while the file is copied, for clients that send no Content-Length.

UploadGateMiddleware: the session cookie and the per-user upload rate limit.
"""

import json

from starlette.requests import cookie_parser
from starlette.types import ASGIApp, Receive, Scope, Send

from app import metrics
from app.api.auth import check_upload_rate, user_for_cookie
from app.api.errors import error_body

# Room for the multipart boundaries and the small text fields.
FORM_OVERHEAD_BYTES = 64 * 1024


class UploadSizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int, path: str = "/api/upload") -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == self.path:
            length = dict(scope["headers"]).get(b"content-length")
            if length and length.isdigit() and int(length) > self.max_bytes + FORM_OVERHEAD_BYTES:
                await self._reject(send)
                return
        await self.app(scope, receive, send)

    async def _reject(self, send: Send) -> None:
        limit_mb = self.max_bytes // (1024 * 1024)
        await reject(send, 413, "file_too_large", f"The file is larger than the {limit_mb} MB limit.")


class UploadGateMiddleware:
    def __init__(self, app: ASGIApp, path: str = "/api/upload") -> None:
        self.app = app
        self.path = path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != self.path or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return
        application = scope["app"]
        cookies = cookie_parser(dict(scope["headers"]).get(b"cookie", b"").decode("latin-1"))
        user = await user_for_cookie(application, cookies.get(application.state.settings.session_cookie_name))
        if user is None:
            await reject(send, 401, "not_signed_in", "Sign in to continue.")
            return
        verdict = await check_upload_rate(application, user)
        if not verdict.allowed:
            metrics.RATE_LIMITED.labels("uploads").inc()
            metrics.UPLOADS.labels("rate_limited").inc()
            await reject(
                send,
                429,
                "rate_limited",
                f"Too many uploads at once. Try again in {verdict.retry_after} seconds.",
                [(b"retry-after", str(verdict.retry_after).encode())],
            )
            return
        # The route's require_user finds the user here instead of looking it up again.
        scope.setdefault("state", {})["user"] = user
        await self.app(scope, receive, send)


async def reject(
    send: Send, status: int, code: str, message: str, headers: list[tuple[bytes, bytes]] | None = None
) -> None:
    body = json.dumps(error_body(code, message)).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                # The client may still be sending the file; close rather than read it.
                (b"connection", b"close"),
                *(headers or []),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
