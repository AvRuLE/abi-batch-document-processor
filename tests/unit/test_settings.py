from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import make_url

from abi_batch_document_processor.config import AppEnvironment, Settings

DATABASE_URL = "postgresql://abi:abi@localhost:5432/abi_test"
LOCAL_DATABASE_URL = "postgresql://abi:abi@127.0.0.1:5432/abi"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_DB", raising=False)
    monkeypatch.delenv("POSTGRES_USER", raising=False)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)


def test_local_defaults() -> None:
    settings = Settings()

    assert settings.app_env == "local"
    assert settings.database_conninfo == LOCAL_DATABASE_URL


def test_local_database_url_uses_compose_credentials(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        "POSTGRES_DB=batches\nPOSTGRES_USER=processor\nPOSTGRES_PASSWORD='p@ss:/word%#'\n"
    )
    url = make_url(Settings().database_conninfo)

    assert url.database == "batches"
    assert url.username == "processor"
    assert url.password == "p@ss:/word%#"


@pytest.mark.parametrize("environment", ["test", "staging", "production"])
def test_nonlocal_requires_database_url(
    monkeypatch: pytest.MonkeyPatch, environment: AppEnvironment
) -> None:
    monkeypatch.setenv("APP_ENV", environment)

    with pytest.raises(ValidationError, match="DATABASE_URL is required"):
        Settings()

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    assert Settings().database_conninfo == DATABASE_URL


def test_environment_overrides_dotenv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (tmp_path / ".env").write_text(f"APP_ENV=staging\nDATABASE_URL={DATABASE_URL}\n")
    assert Settings().database_conninfo == DATABASE_URL

    monkeypatch.setenv("DATABASE_URL", LOCAL_DATABASE_URL)
    assert Settings().database_conninfo == LOCAL_DATABASE_URL


@pytest.mark.parametrize(
    "origin", ["*", "https://*.example.com", "https://ui.example.com/path"]
)
def test_cors_requires_an_exact_http_origin(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", f'["{origin}"]')

    with pytest.raises(ValidationError, match="cors_origins"):
        Settings()


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_deployed_cors_requires_https_origins(
    monkeypatch: pytest.MonkeyPatch, environment: AppEnvironment
) -> None:
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv(
        "CORS_ORIGINS", '["https://ui.example.com", "http://other.example.com"]'
    )

    with pytest.raises(ValidationError, match="CORS_ORIGINS must use HTTPS"):
        Settings()


@pytest.mark.parametrize(
    ("environment", "default"),
    [("local", True), ("test", True), ("staging", False), ("production", False)],
)
def test_metrics_defaults_and_override(
    monkeypatch: pytest.MonkeyPatch, environment: AppEnvironment, default: bool
) -> None:
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.delenv("METRICS_ENABLED", raising=False)

    assert Settings().expose_metrics is default
    monkeypatch.setenv("METRICS_ENABLED", str(not default))
    assert Settings().expose_metrics is not default


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("OTEL_TRACES_SAMPLER_ARG", "1.1"),
        ("OTEL_TRACES_SAMPLER_ARG", "-0.1"),
        ("OTEL_TRACES_SAMPLER_ARG", "nan"),
        ("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "ftp://otel.example.com/v1/traces"),
    ],
)
def test_invalid_otel_settings(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValidationError, match=variable.lower()):
        Settings()
