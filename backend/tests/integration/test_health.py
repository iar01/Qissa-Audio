import httpx
import pytest

from app.config import Settings
from app.main import create_app


async def test_health_reports_database_ok(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}


async def test_health_returns_503_when_database_is_down(settings: Settings) -> None:
    # Port 1 refuses connections, so the ping fails.
    broken = settings.model_copy(update={"database_url": "postgresql+asyncpg://qissa:qissa@127.0.0.1:1/none"})
    app = create_app(broken)

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await http.get("/api/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "unavailable"}


@pytest.mark.parametrize(
    ("path", "code"),
    [
        ("/api/does-not-exist", "not_found"),
        ("/api/books/nothing-here", "book_not_found"),
        ("/api/uploads/00000000-0000-4000-8000-000000000000/audio", "audio_not_found"),
        ("/api/reviews/00000000-0000-0000-0000-000000000000", "review_not_found"),
    ],
)
async def test_unknown_things_are_404_in_the_shared_error_shape(
    client: httpx.AsyncClient, path: str, code: str
) -> None:
    response = await client.get(path)

    assert response.status_code == 404
    assert set(response.json()["error"]) == {"code", "message"}
    assert response.json()["error"]["code"] == code
