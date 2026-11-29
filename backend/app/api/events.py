import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app.events import EventHub

router = APIRouter(tags=["events"])

HEARTBEAT_SECONDS = 15


@router.get(
    "/events",
    summary="Live updates (Server-Sent Events)",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def events(request: Request) -> StreamingResponse:
    """A `text/event-stream` of what changes while the page is open:

    - `upload.processed`: the background check finished; `status` and `review_id` say how.
    - `review.resolved`: someone chose which file to keep.
    - `book.changed`: a book was created or edited (`book_id`).
    - `recording.finished`: a recording became a chapter (`recording_id`, `upload_id`).
    - `recording.failed`: a recording could not be saved as a chapter (`error`); its audio is kept.
    - `delivery.changed`: a retailer status, step or package download was recorded (`book_id`, `retailer`).

    `ready` opens the stream and `heartbeat` follows every 15 seconds; both carry `live`, which
    is false while the server cannot reach Redis (then poll instead). Each event is a hint:
    refetch the upload, book or review it names for the full state.
    """
    hub: EventHub = request.app.state.event_hub

    async def stream() -> AsyncIterator[str]:
        # Tell the browser how soon to reconnect if the connection drops.
        yield "retry: 3000\n\n"
        yield f"event: ready\ndata: {json.dumps({'live': hub.connected.is_set()})}\n\n"
        async with hub.subscribe() as queue:
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(queue.get(), HEARTBEAT_SECONDS)
                except TimeoutError:
                    # Keeps proxies from closing the stream, and tells the page whether events
                    # are flowing (false while this process has lost its Redis subscription).
                    yield f"event: heartbeat\ndata: {json.dumps({'live': hub.connected.is_set()})}\n\n"
                    continue
                yield f"event: {event.get('type', 'message')}\ndata: {json.dumps(event)}\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # stop nginx-style proxies from buffering the stream
        },
    )
