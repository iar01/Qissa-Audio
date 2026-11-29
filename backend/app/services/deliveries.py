"""Where a book stands with each retailer, as the person reports it back from the portal.

None of these retailers has an upload API, so Qissa cannot see a submission. The person marks
the book sent, in review, live, rejected (with the reason) or needing a resend, and ticks off
the portal steps as they go. Every change is kept in the row's history.

Whether the book is ready is not stored: the readiness check works it out from the book as it
is now. What is stored is which chapters were sent, so the page can say when the book has
changed since and the retailer has an old version.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.errors import AppError
from app.db.models import DELIVERY_STATUSES, AudioFile, Book, Delivery, Upload
from app.services.retailers import RETAILERS

MAX_HISTORY = 200


@dataclass(frozen=True)
class DeliveryView:
    book: Book
    retailer: str
    row: Delivery | None
    changed_since_sent: bool


def _now() -> str:
    return datetime.now(UTC).isoformat()


async def _book(session: AsyncSession, book_id: str) -> Book:
    book = await session.get(Book, book_id)
    if book is None:
        raise AppError(404, "book_not_found", f"There is no book with the ID '{book_id}'.")
    return book


async def chapter_hashes(session: AsyncSession, book_id: str) -> list[str]:
    """The book's active chapters, in order, as content hashes."""
    rows = await session.scalars(
        select(AudioFile.sha256)
        .join(Upload, Upload.audio_file_id == AudioFile.id)
        .where(Upload.book_id == book_id, Upload.status == "active")
        .order_by(Upload.chapter_number.asc().nulls_last(), Upload.created_at)
    )
    return list(rows)


def sent_chapters(row: Delivery | None) -> list[str] | None:
    """The chapters in the latest send, or None if the book was never marked sent."""
    if row is None:
        return None
    for entry in reversed(row.history):
        if entry.get("status") == "sent" and "chapters" in entry:
            return list(entry["chapters"])
    return None


async def _row(session: AsyncSession, book_id: str, retailer: str) -> Delivery:
    """The row for this book and retailer, made if it does not exist yet. Safe under races."""
    await session.execute(
        insert(Delivery)
        .values(book_id=book_id, retailer=retailer)
        .on_conflict_do_nothing(index_elements=["book_id", "retailer"])
    )
    row = await session.scalar(
        select(Delivery).where(Delivery.book_id == book_id, Delivery.retailer == retailer).with_for_update()
    )
    assert row is not None
    return row


def _append(row: Delivery, entry: dict[str, Any]) -> None:
    # A new list, so SQLAlchemy sees the JSONB change.
    row.history = [*row.history, {"at": _now(), **entry}][-MAX_HISTORY:]


async def for_book(session: AsyncSession, book_id: str) -> list[DeliveryView]:
    """One entry per retailer, including the ones nothing has happened with yet."""
    book = await _book(session, book_id)
    rows = {r.retailer: r for r in await session.scalars(select(Delivery).where(Delivery.book_id == book_id))}
    current = await chapter_hashes(session, book_id)
    views = []
    for slug in RETAILERS:
        row = rows.get(slug)
        sent = sent_chapters(row)
        views.append(DeliveryView(book, slug, row, sent is not None and sent != current))
    return views


async def view(session: AsyncSession, book_id: str, retailer: str) -> DeliveryView:
    return next(v for v in await for_book(session, book_id) if v.retailer == retailer)


async def set_status(
    session: AsyncSession, book_id: str, retailer: str, status: str | None, note: str | None
) -> None:
    """Records what the retailer did. `status=None` clears it (for example, marked sent by
    mistake); the history keeps the change."""
    if status is not None and status not in DELIVERY_STATUSES:
        raise AppError(422, "invalid_status", f"'{status}' is not a delivery status.")
    note = (note or "").strip() or None
    if status == "rejected" and note is None:
        raise AppError(
            422,
            "reason_required",
            "Say why the retailer rejected the book, so it can be fixed before resending.",
        )
    await _book(session, book_id)
    row = await _row(session, book_id, retailer)
    entry: dict[str, Any] = {"event": "status", "status": status, "note": note}
    if status == "sent":
        row.sent_at = datetime.now(UTC)
        entry["chapters"] = await chapter_hashes(session, book_id)
    row.status = status
    row.note = note
    _append(row, entry)
    await session.commit()


async def set_steps(session: AsyncSession, book_id: str, retailer: str, done: list[int]) -> None:
    count = len(RETAILERS[retailer].steps)
    if any(i < 0 or i >= count for i in done):
        raise AppError(422, "invalid_step", f"{RETAILERS[retailer].name} has steps 0 to {count - 1}.")
    await _book(session, book_id)
    row = await _row(session, book_id, retailer)
    row.steps_done = sorted(set(done))
    await session.commit()


async def record_package(session: AsyncSession, book_id: str, retailer: str, issues: int) -> None:
    """Notes a package download, and how many checks failed at the time."""
    row = await _row(session, book_id, retailer)
    row.package_at = datetime.now(UTC)
    row.package_issues = issues
    _append(row, {"event": "package", "issues": issues})
    await session.commit()


async def list_all(
    session: AsyncSession, status: str | None = None, *, limit: int = 100, offset: int = 0
) -> tuple[list[DeliveryView], int]:
    """Books and retailers with something recorded, most recently changed first: one page, and
    how many there are in all."""
    filters = []
    if status == "none":
        filters.append(Delivery.status.is_(None))
    elif status is not None:
        filters.append(Delivery.status == status)
    total = await session.scalar(select(func.count()).select_from(Delivery).where(*filters)) or 0
    query = (
        select(Delivery, Book)
        .join(Book, Book.id == Delivery.book_id)
        .where(*filters)
        .order_by(Delivery.updated_at.desc(), Delivery.id)
        .limit(limit)
        .offset(offset)
    )
    rows = (await session.execute(query)).all()
    hashes: dict[str, list[str]] = {}
    views = []
    for row, book in rows:
        sent = sent_chapters(row)
        changed = False
        if sent is not None:
            if book.id not in hashes:
                hashes[book.id] = await chapter_hashes(session, book.id)
            changed = sent != hashes[book.id]
        views.append(DeliveryView(book, row.retailer, row, changed))
    return views, total
