"""Logs that a machine can read, and a request ID that ties them together.

- Every request gets an ID: the caller's `X-Request-ID` when it sends a sane one (a proxy or
  load balancer usually does), otherwise a new one. It is sent back in the `X-Request-ID`
  response header, added to every log line written while the request runs, and passed on to the
  background job the request queues, so one ID finds an upload's whole story across the API and
  the worker.
- LOG_FORMAT=json (the default in Docker Compose) writes one JSON object per line:
  {"ts", "level", "logger", "msg", "request_id" or "job", ...extra fields}. LOG_FORMAT=text
  keeps the plain format for reading in a terminal.
- RequestContextMiddleware writes one access line per request (method, route, status,
  duration_ms, user_id) and counts it in the metrics (app/metrics.py). Uvicorn's own access log
  is switched off, so each request is logged once.
"""

import json
import logging
import re
import sys
import time
import traceback
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app import metrics
from app.api.errors import error_body

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
job_var: ContextVar[str | None] = ContextVar("job", default=None)

REQUEST_ID_HEADER = "x-request-id"
# What a caller may send as its own request ID; anything else is replaced.
_REQUEST_ID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
# Polled all the time: logged at DEBUG so they don't drown the rest.
_QUIET_PATHS = ("/api/health", "/metrics")

# Attributes every LogRecord has; anything else was passed with `extra=` and goes in the JSON.
_STANDARD = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "request_id", "job"}

access_log = logging.getLogger("app.access")


class ContextFilter(logging.Filter):
    """Adds the current request ID and job to every record, for both formats."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get()
        record.job = job_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("request_id", "job"):
            if value := getattr(record, key, None):
                entry[key] = value
        for key, value in record.__dict__.items():
            if key not in _STANDARD and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["exc"] = "".join(traceback.format_exception(*record.exc_info)).rstrip()
        return json.dumps(entry, default=str)


class TextFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s%(context)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        parts = [f"{k}={v}" for k in ("request_id", "job") if (v := getattr(record, k, None))]
        record.context = f" [{' '.join(parts)}]" if parts else ""
        return super().format(record)


def configure_logging(log_format: str = "text", level: str = "INFO") -> None:
    """Sends every logger (the app's, uvicorn's, arq's) through one handler on the root logger.
    Safe to call more than once: it replaces only the handler it added before, so pytest's
    log capture keeps working."""
    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, "_qissa", False)]:
        root.removeHandler(handler)
    handler = logging.StreamHandler(sys.stdout)
    handler._qissa = True  # type: ignore[attr-defined]
    handler.setFormatter(JsonFormatter() if log_format == "json" else TextFormatter())
    handler.addFilter(ContextFilter())
    root.addHandler(handler)
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "arq"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    # RequestContextMiddleware writes the access line instead, with the request ID and route.
    logging.getLogger("uvicorn.access").disabled = True


def new_request_id(sent: str | None) -> str:
    return sent if sent and _REQUEST_ID_OK.match(sent) else uuid.uuid4().hex


def _route_template(scope: Scope) -> str:
    """ "/api/books/{book_id}" rather than the real path, so metrics don't get one series per book.

    A route of an included router knows only its own part ("/books/{book_id}"), so the literal
    prefix it was included under ("/api") is taken back from the real path."""
    route = scope.get("route")
    template = getattr(route, "path", None)
    if not template:
        return "unmatched"
    regex = getattr(route, "path_regex", None)
    path: str = scope["path"]
    if regex is not None and not regex.match(path):
        for i, char in enumerate(path):
            if char == "/" and i and regex.match(path[i:]):
                return path[:i] + template
    return template


class RequestContextMiddleware:
    """Outermost middleware: request ID, access log line and request metrics."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        sent = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"x-request-id"), None)
        request_id = new_request_id(sent)
        token = request_id_var.set(request_id)
        status = 500
        started = False
        start = time.perf_counter()

        async def send_with_id(message: Message) -> None:
            nonlocal status, started
            if message["type"] == "http.response.start":
                status = message["status"]
                started = True
                message["headers"] = [*message.get("headers", []), (b"x-request-id", request_id.encode())]
            await send(message)

        metrics.HTTP_IN_PROGRESS.inc()
        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            status = 500
            access_log.exception("unhandled error", extra={"path": scope["path"]})
            if started:
                raise  # too late for an error response; the server closes the connection
            # The same error shape as every other failure, with the ID to quote.
            await send_with_id(
                {
                    "type": "http.response.start",
                    "status": 500,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            body = error_body("internal_error", f"Something went wrong on our side (request {request_id}).")
            await send({"type": "http.response.body", "body": json.dumps(body).encode()})
        finally:
            metrics.HTTP_IN_PROGRESS.dec()
            seconds = time.perf_counter() - start
            route = _route_template(scope)
            method = scope["method"]
            metrics.HTTP_REQUESTS.labels(method, route, str(status)).inc()
            metrics.HTTP_DURATION.labels(method, route).observe(seconds)
            user = scope.get("state", {}).get("user")
            level = logging.DEBUG if scope["path"] in _QUIET_PATHS and status < 400 else logging.INFO
            access_log.log(
                level,
                "%s %s %d",
                method,
                scope["path"],
                status,
                extra={
                    "request_id": request_id,
                    "method": method,
                    "path": scope["path"],
                    "route": route,
                    "status": status,
                    "duration_ms": round(seconds * 1000, 1),
                    "user_id": str(user.id) if user is not None else None,
                },
            )
            request_id_var.reset(token)
