import pytest
from httpx import ASGITransport, AsyncClient

from abi_batch_document_processor.api.health import get_postgres
from abi_batch_document_processor.config import Settings
from abi_batch_document_processor.main import create_app


class UnavailablePostgres:
    async def is_ready(self) -> bool:
        return False


async def test_live_and_unready_when_postgres_is_unavailable():
    app = create_app()
    app.dependency_overrides[get_postgres] = UnavailablePostgres

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        live = await client.get("/api/v1/health/live")
        ready = await client.get("/api/v1/health/ready")

    assert live.status_code == 200
    assert live.json() == {"status": "ok"}
    assert ready.status_code == 503
    assert ready.json() == {"status": "unready"}


@pytest.mark.parametrize(
    ("cors_origins", "origin", "expected_status"),
    [
        ("[]", "https://ui.example.com", 405),
        ('["https://ui.example.com"]', "https://ui.example.com", 200),
        ('["https://ui.example.com"]', "https://other.example.com", 400),
    ],
)
async def test_cors_preflight(monkeypatch, cors_origins, origin, expected_status):
    monkeypatch.setenv("CORS_ORIGINS", cors_origins)
    app = create_app(Settings(_env_file=None, app_env="local"))

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.options(
            "/api/v1/health/ready",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )

    assert response.status_code == expected_status
    if expected_status == 200:
        assert response.headers["Access-Control-Allow-Origin"] == origin
    else:
        assert "Access-Control-Allow-Origin" not in response.headers
