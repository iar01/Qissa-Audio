"""Prometheus metrics.

The API serves them at GET /metrics (outside /api, so the website never proxies it; set
METRICS_TOKEN to require `Authorization: Bearer <token>`). Uvicorn runs several worker processes,
so the Docker image sets PROMETHEUS_MULTIPROC_DIR and each scrape adds up all of them. Each
background worker container serves its own job metrics on WORKER_METRICS_PORT (9100), the usual
Prometheus way to scrape scaled containers one by one.

Labels stay low-cardinality: routes are templates ("/api/books/{book_id}"), never real paths.
"""

import os

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)

HTTP_REQUESTS = Counter("qissa_http_requests_total", "HTTP requests answered.", ["method", "route", "status"])
HTTP_DURATION = Histogram(
    "qissa_http_request_duration_seconds",
    "Time to answer an HTTP request (an upload includes receiving the file).",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120),
)
HTTP_IN_PROGRESS = Gauge(
    "qissa_http_requests_in_progress", "HTTP requests being answered now.", multiprocess_mode="livesum"
)
UPLOADS = Counter(
    "qissa_uploads_total",
    "Chapter uploads by result: created, duplicate, or the error code it was refused with.",
    ["result"],
)
RATE_LIMITED = Counter("qissa_rate_limited_total", "Requests refused by a rate limit.", ["limit"])
JOBS = Counter("qissa_jobs_total", "Background jobs run, by job and result.", ["job", "result"])
JOB_DURATION = Histogram(
    "qissa_job_duration_seconds",
    "Time a background job ran.",
    ["job"],
    buckets=(0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600),
)


def render() -> tuple[bytes, str]:
    """The current values in the Prometheus text format, summed over all API processes."""
    if os.environ.get("PROMETHEUS_MULTIPROC_DIR"):
        registry = CollectorRegistry()
        multiprocess.MultiProcessCollector(registry)
        return generate_latest(registry), CONTENT_TYPE_LATEST
    return generate_latest(), CONTENT_TYPE_LATEST
