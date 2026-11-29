"""audio-only hash for duplicates, and sound levels in the quality score

audio_files.audio_sha256: SHA-256 of the audio frames without ID3/APE tags, unique, so a copy
whose only change is a tag (title, cover art) is an exact duplicate. Existing files are hashed
here from AUDIO_DIR when it is readable; when two existing files share their audio (copies made
before this, such as the load test's tagged uploads), only the oldest gets the hash.

audio_files.sound_checked: the score covers the format only until the sound levels are measured
and counted in. Existing scores are brought up to date the next time their levels are read.

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-29 19:00:00
"""

from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

from app.analysis.tags import AudioDigest
from app.config import get_settings

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _audio_hash(path: Path) -> str | None:
    digest = AudioDigest()
    try:
        with path.open("rb") as source:
            while block := source.read(1024 * 1024):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def upgrade() -> None:
    op.add_column("audio_files", sa.Column("audio_sha256", sa.String(64), nullable=True))
    op.add_column(
        "audio_files",
        sa.Column("sound_checked", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )

    root = get_settings().audio_dir
    conn = op.get_bind()
    seen: set[str] = set()
    rows = conn.execute(sa.text("SELECT id, storage_key FROM audio_files ORDER BY created_at")).all()
    for row_id, storage_key in rows:
        digest = _audio_hash(root / storage_key)
        if digest is None or digest in seen:
            continue
        seen.add(digest)
        conn.execute(
            sa.text("UPDATE audio_files SET audio_sha256 = :digest WHERE id = :id"),
            {"digest": digest, "id": row_id},
        )

    op.create_index(
        "ux_audio_files_audio_sha256",
        "audio_files",
        ["audio_sha256"],
        unique=True,
        postgresql_where=sa.text("audio_sha256 IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ux_audio_files_audio_sha256", table_name="audio_files")
    op.drop_column("audio_files", "sound_checked")
    op.drop_column("audio_files", "audio_sha256")
