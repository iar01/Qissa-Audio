import json
import logging

from app.observability import ContextFilter, JsonFormatter, TextFormatter, new_request_id, request_id_var


def record(msg: str = "hello %s", *args: object, **extra: object) -> logging.LogRecord:
    rec = logging.makeLogRecord({"name": "app.test", "levelname": "INFO", "msg": msg, "args": args, **extra})
    ContextFilter().filter(rec)
    return rec


def test_json_lines_carry_the_request_id_and_extra_fields() -> None:
    token = request_id_var.set("req-1")
    try:
        line = JsonFormatter().format(record("hello %s", "world", status=201, route="/api/upload"))
    finally:
        request_id_var.reset(token)
    entry = json.loads(line)
    assert entry["msg"] == "hello world"
    assert entry["level"] == "info"
    assert entry["logger"] == "app.test"
    assert entry["request_id"] == "req-1"
    assert entry["status"] == 201 and entry["route"] == "/api/upload"
    assert "job" not in entry


def test_json_lines_include_the_traceback() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        rec = record("failed", exc_info=sys.exc_info())
    entry = json.loads(JsonFormatter().format(rec))
    assert "ValueError: boom" in entry["exc"]


def test_text_lines_show_the_context() -> None:
    token = request_id_var.set("req-2")
    try:
        line = TextFormatter().format(record("plain"))
    finally:
        request_id_var.reset(token)
    assert "app.test [request_id=req-2]: plain" in line


def test_a_sane_request_id_is_kept_and_anything_else_replaced() -> None:
    assert new_request_id("abc-123_DEF.4:5") == "abc-123_DEF.4:5"
    for bad in (None, "", "has space", "x" * 65, "new\nline"):
        made = new_request_id(bad)
        assert made != bad and len(made) == 32
