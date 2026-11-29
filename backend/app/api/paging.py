"""Offset paging for list routes that answer with a plain JSON array.

The body stays an array, so existing clients keep working; the page size is capped, and the
headers say how many match in all:

    X-Total-Count: 312
    Link: </api/books?limit=100&offset=100>; rel="next"     (only when there is more)
"""

from typing import Annotated

from fastapi import Query, Request, Response

MAX_LIMIT = 500

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description=f"Items per page, at most {MAX_LIMIT}.")]
Offset = Annotated[
    int, Query(ge=0, description="Items to skip. The X-Total-Count header says how many match.")
]


def page_headers(request: Request, response: Response, *, total: int, limit: int, offset: int) -> None:
    response.headers["X-Total-Count"] = str(total)
    if offset + limit < total:
        url = request.url.include_query_params(limit=limit, offset=offset + limit)
        response.headers["Link"] = f'<{url.path}?{url.query}>; rel="next"'
