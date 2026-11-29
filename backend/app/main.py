import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq import ArqRedis
from fastapi import Depends, FastAPI, Request, Response
from redis.asyncio import Redis
from sqlalchemy.exc import SQLAlchemyError

from app import metrics
from app.analysis.fingerprint import Fingerprinter
from app.api import (
    auth,
    authors,
    books,
    delivery,
    events,
    health,
    recordings,
    reviews,
    upload,
    uploads,
)
from app.api.auth import require_user
from app.api.errors import AppError, register_error_handlers
from app.api.limits import UploadGateMiddleware, UploadSizeLimitMiddleware
from app.config import Settings, get_settings
from app.db.session import create_engine, create_sessionmaker
from app.events import EventHub, EventPublisher
from app.observability import RequestContextMiddleware, configure_logging
from app.services.auth import bootstrap_admin
from app.services.processing import JobQueue

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """App factory. Tests pass their own settings; production reads the environment."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_format, settings.log_level)
        settings.audio_dir.mkdir(parents=True, exist_ok=True)
        engine = create_engine(settings)
        app.state.settings = settings
        app.state.engine = engine
        app.state.sessionmaker = create_sessionmaker(engine)
        try:
            if await bootstrap_admin(app.state.sessionmaker, settings):
                log.info("created the first admin, %s", settings.admin_email)
        except (SQLAlchemyError, OSError) as exc:
            # Database down or not migrated yet: start anyway, /api/health reports it.
            log.warning("could not check for the first admin: %s", exc)
        # One per worker process, so its semaphore caps fpcalc runs per worker.
        app.state.fingerprinter = Fingerprinter(
            settings.fpcalc_path,
            settings.fingerprint_seconds,
            settings.fingerprint_concurrency,
            settings.fingerprint_timeout_seconds,
        )
        # Short timeouts: an upload must not hang because Redis is slow or down.
        redis = ArqRedis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=5)
        app.state.redis = redis
        app.state.jobs = JobQueue(redis)
        app.state.events = EventPublisher(redis, settings.events_channel)
        # The live-event subscription blocks while waiting, so it gets its own connection with
        # no read timeout; health checks notice a dead connection instead.
        hub_redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2, health_check_interval=30)
        app.state.event_hub = EventHub(hub_redis, settings.events_channel)
        app.state.event_hub.start()
        try:
            yield
        finally:
            await app.state.event_hub.stop()
            await hub_redis.aclose()
            await redis.aclose()
            await engine.dispose()

    app = FastAPI(
        title="Qissa Audio: chapter intake",
        description="Checks audiobook chapters on upload: duration, quality score and duplicates.",
        version="0.1.0",
        lifespan=lifespan,
    )
    register_error_handlers(app)
    # The last added runs first: size, then sign-in and rate limit, all before the body is read.
    app.add_middleware(UploadGateMiddleware)
    app.add_middleware(UploadSizeLimitMiddleware, max_bytes=settings.max_upload_bytes)
    # Outermost: every response gets an X-Request-ID, an access log line and its metrics.
    app.add_middleware(RequestContextMiddleware)

    @app.get("/metrics", include_in_schema=False)
    async def metrics_endpoint(request: Request) -> Response:
        """Prometheus scrape target (app/metrics.py). Outside /api: the website never proxies it."""
        token = settings.metrics_token
        if token and request.headers.get("authorization") != f"Bearer {token}":
            raise AppError(401, "not_signed_in", "This needs the metrics token.")
        body, content_type = metrics.render()
        return Response(body, media_type=content_type)

    # Open to everyone: the health check (Docker and the load balancer use it) and sign-in.
    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    # Everything else needs a signed-in user.
    signed_in = [Depends(require_user)]
    for module in (upload, books, authors, recordings, delivery, reviews, uploads, events):
        app.include_router(module.router, prefix="/api", dependencies=signed_in)
    return app


app = create_app()
