"""Request IDs, the access log and GET /metrics (app/observability.py, app/metrics.py)."""

import logging

import httpx
import pytest
from fastapi import FastAPI


async def test_every_response_has_a_request_id(anon_client: httpx.AsyncClient) -> None:
    response = await anon_client.get("/api/health")
    assert len(response.headers["x-request-id"]) == 32

    response = await anon_client.get("/api/health", headers={"X-Request-ID": "lb-7f3a"})
    assert response.headers["x-request-id"] == "lb-7f3a"

    response = await anon_client.get("/api/health", headers={"X-Request-ID": "not ok"})
    assert response.headers["x-request-id"] != "not ok"


async def test_each_request_writes_one_access_line(client, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.access"):
        response = await client.get("/api/books/no-such-book", headers={"X-Request-ID": "trace-me"})
    lines = [r for r in caplog.records if r.name == "app.access"]
    assert len(lines) == 1
    line = lines[0]
    assert line.request_id == "trace-me"
    assert line.status == response.status_code == 404
    assert line.route == "/api/books/{book_id}"
    assert line.user_id is not None
    assert line.duration_ms >= 0


async def test_metrics_count_requests_by_route_template(
    client, anon_client: httpx.AsyncClient, fixture_bytes
) -> None:
    await client.get("/api/books/one-book")
    await client.post("/api/upload", files={"file": ("ch1.mp3", fixture_bytes("book_ch1.mp3"), "audio/mpeg")})
    response = await anon_client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    text = response.text
    assert 'qissa_http_requests_total{method="GET",route="/api/books/{book_id}",status="404"}' in text
    assert "one-book" not in text  # real paths never become labels
    assert 'qissa_uploads_total{result="created"}' in text
    assert "qissa_http_request_duration_seconds_bucket" in text


async def test_metrics_token(app: FastAPI, anon_client: httpx.AsyncClient) -> None:
    settings = app.state.settings
    original = settings.metrics_token
    settings.metrics_token = "s3cret"  # read on each scrape
    try:
        assert (await anon_client.get("/metrics")).status_code == 401
        ok = await anon_client.get("/metrics", headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 200
    finally:
        settings.metrics_token = original
