from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All runtime configuration, read from environment variables (or backend/.env)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    database_url: str = "postgresql+asyncpg://qissa:qissa@localhost:5432/qissa"
    db_pool_size: int = 5
    db_max_overflow: int = 10
    # True when DATABASE_URL points at PgBouncer in transaction mode (docker-compose does).
    # Each transaction may then run on a different Postgres connection, so asyncpg must not
    # keep prepared statements of its own between them.
    db_pgbouncer: bool = False

    # Where uploaded MP3s are stored, content-addressed by SHA-256.
    audio_dir: Path = Path("data/audio")
    max_upload_mb: int = 300

    # Duration outlier rules (app/analysis/outlier.py).
    outlier_min_seconds: int = 60
    outlier_max_seconds: int = 7200
    outlier_book_min_chapters: int = 3
    outlier_book_low_ratio: float = 0.5
    outlier_book_high_ratio: float = 2.0

    # Near-duplicate detection with Chromaprint (app/analysis/alignment.py). Needs the fpcalc binary;
    # without it uploads still work and only this check is skipped.
    fpcalc_path: str = "fpcalc"
    # 0 fingerprints the whole file, so an edit is found wherever it is in the chapter.
    fingerprint_seconds: int = 0
    fingerprint_concurrency: int = 2  # fpcalc processes at once, per worker
    fingerprint_timeout_seconds: int = 240  # a two-hour chapter takes about 20 seconds
    # Share of audio two files have in common (app/analysis/alignment.py), from 0 to 1.
    near_duplicate_threshold: float = 0.95  # at or above: the same recording
    partial_match_threshold: float = 0.70  # at or above: a revised version of the chapter
    # Experimental, on thin evidence (see the app/analysis/voice.py docstring): a match only
    # opens a review. The same text read again: how much better than chance two takes
    # line up, from 0 to 1. Synthetic narration: re-reads with noise, a different pitch or a
    # 15-20% faster pace scored 0.37 to 0.85, different texts 0.04 at most. A real narrator
    # reading the same text again into a laptop mic (2026-11-29) scored 0.26 to 0.57, and
    # different texts 0.01 at most. 0.15 sits between them with room on both sides.
    retake_threshold: float = 0.15
    retake_candidates: int = 12  # chapters a new take is compared with, nearest length first
    take_matching: bool = True

    # Recording in the browser (app/services/recordings.py). The browser sends a chunk every few
    # seconds; ffmpeg joins them into one retail-spec MP3 when the narrator finishes.
    ffmpeg_path: str = "ffmpeg"
    recording_chunk_max_mb: int = 16
    recording_bitrate_kbps: int = 192
    recording_sample_rate_hz: int = 44100
    recording_timeout_seconds: int = 600  # encoding a two-hour chapter takes about a minute

    # Background work and live events. Redis runs in Docker; outside Docker the default points
    # at a local Redis (for example the one in WSL, which Windows reaches on localhost).
    redis_url: str = "redis://localhost:6379/0"
    # Pub/sub channels ignore the Redis database number, so tests use their own channel name.
    events_channel: str = "qissa:events"
    worker_concurrency: int = 4  # uploads one worker process analyses at once
    job_max_tries: int = 3
    job_timeout_seconds: int = 300
    # An upload still "processing" after this long is queued again by the worker's sweep
    # (covers a failed enqueue, or Redis losing its data).
    stale_processing_seconds: int = 120
    # Tests run the background step inside the request, so results are immediate.
    inline_jobs: bool = False

    # Logs and metrics (app/observability.py, app/metrics.py). "json" writes one JSON object per
    # line, for a log collector; "text" is easier to read in a terminal.
    log_format: str = "text"
    log_level: str = "INFO"
    # When set, GET /metrics needs "Authorization: Bearer <token>".
    metrics_token: str | None = None
    worker_metrics_port: int = 9100  # each worker container's own /metrics; 0 turns it off

    # Storage cleanup (app/services/cleanup.py), run by the worker every night at 03:30 UTC.
    # A file older than the grace period that nothing points to is removed; younger ones may
    # belong to an upload that is still being saved.
    cleanup_grace_seconds: int = 3600
    # Superseded and rejected chapter files are deleted this many days after they were replaced,
    # with their upload rows. Until then a replaced chapter can be restored. 0 keeps them forever.
    retired_retention_days: int = 30

    # Sign-in (app/services/auth.py). Every route except /api/health and /api/auth/login needs a
    # signed-in user. When the users table is empty at startup and both of these are set, that
    # admin is created, so a fresh install can be signed in to; add more with scripts/create_user.py.
    admin_email: str | None = None
    admin_password: str | None = None
    admin_name: str = "Admin"
    session_cookie_name: str = "qissa_session"
    session_days: int = 14  # sliding: each visit pushes the expiry out again
    # Send the cookie over HTTPS only. Off by default because the local stack is plain HTTP;
    # turn it on wherever the site is served over HTTPS.
    cookie_secure: bool = False
    password_min_length: int = 10

    # Rate limits, counted in Redis per fixed window. If Redis is down the limits are skipped
    # rather than blocking everyone. 0 turns a limit off.
    rate_limit_prefix: str = "qissa:rl"
    # Wrong guesses: per address and email, and per address across all emails.
    login_attempts_per_email: int = 10
    login_attempts_per_ip: int = 50
    login_window_seconds: int = 900
    # Chapter uploads per user. A whole book dropped in at once is a few hundred files; the
    # browser waits out a 429 and carries on, so this slows a flood down without failing it.
    uploads_per_minute: int = 300

    @property
    def recording_chunk_max_bytes(self) -> int:
        return self.recording_chunk_max_mb * 1024 * 1024

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
