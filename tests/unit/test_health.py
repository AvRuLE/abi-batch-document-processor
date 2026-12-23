from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from abi_batch_document_processor.api.health import get_postgres
from abi_batch_document_processor.config import AppEnvironment, Settings
from abi_batch_document_processor.main import create_app

DATABASE_URL = SecretStr("postgresql://abi:abi@localhost:5432/abi_test")
UI_ORIGIN = "https://ui.example.com"
HTTP_UI_ORIGIN = "http://ui.example.com"
OTHER_ORIGIN = "https://other.example.com"


@pytest.fixture(autouse=True)
def ignore_dotenv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)


class UnavailablePostgres:
    async def is_ready(self) -> bool:
        return False


async def test_live_and_unready_when_postgres_is_unavailable() -> None:
    app = create_app(Settings(app_env="local", database_url=DATABASE_URL))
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
    ("environment", "cors_origins", "origin", "expected_status", "allowed_origin"),
    [
        ("local", "[]", OTHER_ORIGIN, 200, "*"),
        ("local", f'["{UI_ORIGIN}"]', OTHER_ORIGIN, 200, "*"),
        ("test", "[]", UI_ORIGIN, 405, None),
        ("test", f'["{HTTP_UI_ORIGIN}"]', HTTP_UI_ORIGIN, 200, HTTP_UI_ORIGIN),
        ("test", f'["{UI_ORIGIN}"]', OTHER_ORIGIN, 400, None),
        ("staging", f'["{UI_ORIGIN}"]', UI_ORIGIN, 200, UI_ORIGIN),
        ("staging", f'["{UI_ORIGIN}"]', OTHER_ORIGIN, 400, None),
        ("production", "[]", UI_ORIGIN, 405, None),
        ("production", f'["{UI_ORIGIN}"]', UI_ORIGIN, 200, UI_ORIGIN),
        ("production", f'["{UI_ORIGIN}"]', OTHER_ORIGIN, 400, None),
    ],
)
async def test_cors_preflight(
    monkeypatch: pytest.MonkeyPatch,
    environment: AppEnvironment,
    cors_origins: str,
    origin: str,
    expected_status: int,
    allowed_origin: str | None,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", cors_origins)
    settings = Settings(app_env=environment, database_url=DATABASE_URL)
    app = create_app(settings)
    scheme = "https" if settings.requires_https else "http"

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url=f"{scheme}://test"
    ) as client:
        response = await client.options(
            "/api/v1/health/ready",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )

    assert response.status_code == expected_status
    assert response.headers.get("Access-Control-Allow-Origin") == allowed_origin


@pytest.mark.parametrize("environment", ["staging", "production"])
async def test_http_is_rejected_before_body_and_cors_preflight(
    monkeypatch: pytest.MonkeyPatch, environment: AppEnvironment
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", f'["{UI_ORIGIN}"]')
    app = create_app(Settings(app_env=environment, database_url=DATABASE_URL))

    async def unread_body() -> AsyncIterator[bytes]:
        pytest.fail("HTTPS enforcement read the HTTP request body")
        yield b"{}"

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        submit = await client.post(
            "/api/v1/batches",
            headers={
                "Content-Type": "application/json",
                "Forwarded": "proto=https",
                "X-Forwarded-Proto": "https",
            },
            content=unread_body(),
        )
        preflight = await client.options(
            "/api/v1/health/live",
            headers={"Origin": UI_ORIGIN, "Access-Control-Request-Method": "GET"},
        )
        live = await client.get("https://test/api/v1/health/live")

    for rejected in (submit, preflight):
        assert rejected.status_code == 403
        assert rejected.json()["code"] == "HTTPS_REQUIRED"
        assert rejected.headers["Cache-Control"] == "no-store"
        assert "Location" not in rejected.headers
    assert "Access-Control-Allow-Origin" not in preflight.headers
    assert live.status_code == 200


async def test_cors_allows_request_telemetry_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    origin = UI_ORIGIN
    monkeypatch.setenv("CORS_ORIGINS", f'["{origin}"]')
    app = create_app(Settings(app_env="test", database_url=DATABASE_URL))
    path = "/api/v1/health/live"
    parent = "00-0123456789abcdef0123456789abcdef-fedcba9876543210-01"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        preflight = await client.options(
            path,
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "x-request-id,traceparent,tracestate",
            },
        )
        response = await client.get(
            path,
            headers={
                "Origin": origin,
                "X-Request-ID": "browser-request",
                "traceparent": parent,
                "tracestate": "vendor=example",
            },
        )

    assert preflight.status_code == 200
    assert preflight.headers["Access-Control-Allow-Origin"] == origin
    allowed = preflight.headers["Access-Control-Allow-Headers"].lower()
    assert {"x-request-id", "traceparent", "tracestate"} <= {
        header.strip() for header in allowed.split(",")
    }
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.headers["Access-Control-Expose-Headers"] == "X-Request-ID"
    assert response.headers["X-Request-ID"] == "browser-request"
