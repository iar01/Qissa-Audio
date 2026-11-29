"""Getting a book to retailers: what each accepts, whether the book is ready, and its package."""

import contextlib
import time
import uuid
from datetime import datetime
from pathlib import Path as FsPath
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.api.errors import AppError
from app.api.paging import Limit, Offset, page_headers
from app.db.models import Delivery
from app.db.session import get_session
from app.services import deliveries
from app.services.packages import PackageError, build_package
from app.services.readiness import Readiness, check_book
from app.services.retailers import RETAILERS, RetailerSpec
from app.storage import LocalStorage

router = APIRouter(tags=["delivery"])

BOOK_ID_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
ERROR_EXAMPLE = {"application/json": {"example": {"error": {"code": "book_not_ready", "message": "..."}}}}
RetailerSlug = Literal["acx", "apple", "spotify"]
DeliveryStatus = Literal["sent", "in_review", "live", "rejected", "needs_resend"]


class RetailerOut(BaseModel):
    slug: RetailerSlug
    name: str
    portal: str
    portal_url: str
    note: str
    min_bitrate_kbps: int
    sample_rate_hz: int
    max_chapter_minutes: int
    peak_max_db: float
    rms_range_db: tuple[float, float]
    noise_floor_max_db: float
    cover_min_px: int
    requires_isbn: bool


class ChapterRefOut(BaseModel):
    upload_id: str
    chapter_number: int | None
    title: str
    detail: str = Field(description="What is wrong with this chapter and how to fix it.")


class CheckOut(BaseModel):
    id: str
    group: Literal["book", "audio"]
    label: str
    status: Literal["pass", "warn", "fail"]
    detail: str
    chapters: list[ChapterRefOut]


class ReadinessOut(BaseModel):
    book_id: str
    retailer: RetailerOut
    ready: bool = Field(description="True when no check fails. Warnings do not block a package.")
    failing: int
    warnings: int
    checks: list[CheckOut]


def _retailer_out(spec: RetailerSpec) -> RetailerOut:
    return RetailerOut(
        slug=spec.slug,  # type: ignore[arg-type]
        name=spec.name,
        portal=spec.portal,
        portal_url=spec.portal_url,
        note=spec.note,
        min_bitrate_kbps=spec.min_bitrate_kbps,
        sample_rate_hz=spec.sample_rate_hz,
        max_chapter_minutes=spec.max_chapter_minutes,
        peak_max_db=spec.peak_max_db,
        rms_range_db=(spec.rms_min_db, spec.rms_max_db),
        noise_floor_max_db=spec.noise_floor_max_db,
        cover_min_px=spec.cover_min_px,
        requires_isbn=spec.requires_isbn,
    )


def _readiness_out(result: Readiness) -> ReadinessOut:
    return ReadinessOut(
        book_id=result.book.id,
        retailer=_retailer_out(result.retailer),
        ready=result.ready,
        failing=result.count("fail"),
        warnings=result.count("warn"),
        checks=[
            CheckOut(
                id=c.id,
                group=c.group,
                label=c.label,
                status=c.status,
                detail=c.detail,
                chapters=[ChapterRefOut(**ref.__dict__) for ref in c.chapters],
            )
            for c in result.checks
        ],
    )


async def _check(request: Request, session: AsyncSession, book_id: str, retailer: str) -> Readiness:
    settings = request.app.state.settings
    return await check_book(session, LocalStorage(settings.audio_dir), settings, book_id, RETAILERS[retailer])


@router.get(
    "/retailers", response_model=list[RetailerOut], summary="The retailers a book can be prepared for"
)
async def list_retailers() -> list[RetailerOut]:
    return [_retailer_out(spec) for spec in RETAILERS.values()]


@router.get(
    "/books/{book_id}/readiness",
    response_model=ReadinessOut,
    summary="Check a book against a retailer's requirements",
    responses={404: {"description": "Unknown book", "content": ERROR_EXAMPLE}},
)
async def readiness(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    retailer: Annotated[RetailerSlug, Query()],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ReadinessOut:
    """Every rule that would get the book rejected, with the chapters that break it and what to
    fix. Audio levels are measured the first time a file is checked, so the first check of a
    long book can take a few seconds."""
    return _readiness_out(await _check(request, session, book_id, retailer))


async def _make_package(
    request: Request, session: AsyncSession, book_id: str, retailer: str, accept_issues: bool
) -> FsPath:
    result = await _check(request, session, book_id, retailer)
    if not result.chapters:
        raise AppError(409, "no_chapters", "The book has no chapters to package yet.")
    if not result.ready and not accept_issues:
        raise AppError(
            409,
            "book_not_ready",
            f"The book does not meet {result.retailer.name}'s requirements yet"
            f" ({result.count('fail')} checks fail). Fix them first, or download it anyway.",
        )
    settings = request.app.state.settings
    try:
        path = await run_in_threadpool(build_package, result, LocalStorage(settings.audio_dir), settings)
    except PackageError as exc:
        raise AppError(500, "package_failed", f"The package could not be made: {exc}") from exc
    await deliveries.record_package(session, book_id, retailer, result.count("fail"))
    await request.app.state.events.publish("delivery.changed", book_id=book_id, retailer=retailer)
    return path


# Packages ------------------------------------------------------------------------------------
# Two steps: POST makes the package (errors come back as JSON the page can show; a plain link
# to a zip would make the browser save an error as a file), then the browser downloads it from
# a one-time link. A prepared package is deleted once it is
# downloaded, or after PACKAGE_TTL_SECONDS if it never is.

PACKAGE_TTL_SECONDS = 3600
TOKEN_PATTERN = r"^[0-9a-f]{32}$"


class PreparedPackageOut(BaseModel):
    url: str = Field(description="GET it to download the zip. Works once, for an hour.")
    filename: str
    failing: int = Field(description="Checks that failed when it was made (0 when the book was ready).")


def _packages_dir(request: Request) -> FsPath:
    folder = request.app.state.settings.audio_dir / "tmp" / "packages"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _sweep(folder: FsPath) -> None:
    cutoff = time.time() - PACKAGE_TTL_SECONDS
    for old in folder.glob("*.zip"):
        with contextlib.suppress(OSError):
            if old.stat().st_mtime < cutoff:
                old.unlink()


@router.post(
    "/books/{book_id}/package",
    response_model=PreparedPackageOut,
    status_code=201,
    summary="Make the upload package and get a one-time download link",
    responses={
        404: {"description": "Unknown book", "content": ERROR_EXAMPLE},
        409: {
            "description": "The book fails the readiness check (without accept_issues), or has no chapters",
            "content": ERROR_EXAMPLE,
        },
    },
)
async def prepare_package(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    retailer: Annotated[RetailerSlug, Query()],
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    accept_issues: Annotated[bool, Query(description="Make it even though checks fail.")] = False,
) -> PreparedPackageOut:
    folder = _packages_dir(request)
    await run_in_threadpool(_sweep, folder)
    path = await _make_package(request, session, book_id, retailer, accept_issues)
    token = uuid.uuid4().hex
    filename = f"{book_id}-{retailer}.zip"
    await run_in_threadpool(path.replace, folder / f"{token}--{filename}")
    failing = await session.scalar(
        select(Delivery.package_issues).where(Delivery.book_id == book_id, Delivery.retailer == retailer)
    )
    return PreparedPackageOut(url=f"/api/packages/{token}", filename=filename, failing=failing or 0)


@router.get(
    "/packages/{token}",
    response_class=FileResponse,
    summary="Download a prepared package (once)",
    responses={
        200: {"content": {"application/zip": {}}},
        404: {"description": "Unknown, already downloaded or expired", "content": ERROR_EXAMPLE},
    },
)
async def download_package(
    token: Annotated[str, Path(pattern=TOKEN_PATTERN)], request: Request
) -> FileResponse:
    matches = list(_packages_dir(request).glob(f"{token}--*.zip"))
    if not matches:
        raise AppError(
            404, "package_gone", "This package was already downloaded or has expired. Make it again."
        )
    path = matches[0]
    return FileResponse(
        path,
        media_type="application/zip",
        filename=path.name.split("--", 1)[1],
        background=BackgroundTask(path.unlink, missing_ok=True),
    )


# Status --------------------------------------------------------------------------------------


class HistoryOut(BaseModel):
    at: datetime
    event: Literal["status", "package"]
    status: DeliveryStatus | None = None
    note: str | None = None
    issues: int | None = Field(None, description="For a package: how many checks failed when it was made.")


class DeliveryOut(BaseModel):
    book_id: str
    retailer: RetailerSlug
    retailer_name: str
    status: DeliveryStatus | None = Field(description="Null until the book is marked sent.")
    note: str | None = Field(description="The latest note, such as the reason for a rejection.")
    steps: list[str] = Field(description="The retailer's upload steps, in order.")
    steps_done: list[int] = Field(description="Indexes into steps that are ticked off.")
    sent_at: datetime | None
    package_at: datetime | None
    package_issues: int | None
    changed_since_sent: bool = Field(description="The chapters differ from the ones last marked sent.")
    history: list[HistoryOut] = Field(description="Newest first.")


class DeliveryRowOut(DeliveryOut):
    book_title: str | None
    author: str | None
    updated_at: datetime


class StatusIn(BaseModel):
    status: DeliveryStatus | None
    note: Annotated[str, StringConstraints(max_length=2000)] | None = None


class StepsIn(BaseModel):
    done: list[Annotated[int, Field(ge=0, le=50)]] = Field(max_length=50)


def _delivery_out(v: deliveries.DeliveryView) -> DeliveryOut:
    spec = RETAILERS[v.retailer]
    row = v.row
    return DeliveryOut(
        book_id=v.book.id,
        retailer=v.retailer,  # type: ignore[arg-type]
        retailer_name=spec.name,
        status=row.status if row else None,  # type: ignore[arg-type]
        note=row.note if row else None,
        steps=list(spec.steps),
        steps_done=list(row.steps_done) if row else [],
        sent_at=row.sent_at if row else None,
        package_at=row.package_at if row else None,
        package_issues=row.package_issues if row else None,
        changed_since_sent=v.changed_since_sent,
        history=[
            HistoryOut(**{k: e.get(k) for k in ("at", "event", "status", "note", "issues")})
            for e in reversed(row.history if row else [])
        ],
    )


@router.get(
    "/books/{book_id}/deliveries",
    response_model=list[DeliveryOut],
    summary="Where a book stands with each retailer",
    responses={404: {"description": "Unknown book", "content": ERROR_EXAMPLE}},
)
async def book_deliveries(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> list[DeliveryOut]:
    """One entry per retailer, including the ones nothing has happened with yet."""
    return [_delivery_out(v) for v in await deliveries.for_book(session, book_id)]


@router.put(
    "/books/{book_id}/deliveries/{retailer}",
    response_model=DeliveryOut,
    summary="Record what happened with a retailer: sent, in review, live, rejected or needs resend",
    responses={
        404: {"description": "Unknown book", "content": ERROR_EXAMPLE},
        422: {"description": "A rejection without a reason", "content": ERROR_EXAMPLE},
    },
)
async def set_delivery_status(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    retailer: Annotated[RetailerSlug, Path()],
    body: StatusIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DeliveryOut:
    """The upload happens in the retailer's portal, so this is what the person reports back.
    A null status clears it. A rejection needs the retailer's reason in `note`."""
    await deliveries.set_status(session, book_id, retailer, body.status, body.note)
    await request.app.state.events.publish("delivery.changed", book_id=book_id, retailer=retailer)
    return _delivery_out(await deliveries.view(session, book_id, retailer))


@router.put(
    "/books/{book_id}/deliveries/{retailer}/steps",
    response_model=DeliveryOut,
    summary="Tick off the retailer's upload steps",
    responses={404: {"description": "Unknown book", "content": ERROR_EXAMPLE}},
)
async def set_delivery_steps(
    book_id: Annotated[str, Path(max_length=64, pattern=BOOK_ID_PATTERN)],
    retailer: Annotated[RetailerSlug, Path()],
    body: StepsIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> DeliveryOut:
    """`done` replaces the ticked steps: send every ticked index each time."""
    await deliveries.set_steps(session, book_id, retailer, body.done)
    await request.app.state.events.publish("delivery.changed", book_id=book_id, retailer=retailer)
    return _delivery_out(await deliveries.view(session, book_id, retailer))


@router.get(
    "/deliveries",
    response_model=list[DeliveryRowOut],
    summary="Every book with something recorded for a retailer, most recently changed first",
)
async def list_deliveries(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    status: Annotated[
        DeliveryStatus | Literal["none"] | None,
        Query(description="Only this status; 'none' for packages downloaded but not marked sent."),
    ] = None,
    limit: Limit = 100,
    offset: Offset = 0,
) -> list[DeliveryRowOut]:
    """One page of `limit` rows; `X-Total-Count` says how many match in all."""
    views, total = await deliveries.list_all(session, status, limit=limit, offset=offset)
    page_headers(request, response, total=total, limit=limit, offset=offset)
    rows = []
    for v in views:
        assert v.row is not None
        rows.append(
            DeliveryRowOut(
                **_delivery_out(v).model_dump(),
                book_title=v.book.title,
                author=v.book.author,
                updated_at=v.row.updated_at,
            )
        )
    return rows
