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


def test_settings_use_local_defaults_without_configuration() -> None:
    # Given an empty configuration.
    # When settings are loaded.
    settings = Settings()

    # Then the local environment and database URL are used.
    assert settings.app_env == "local"
    assert settings.database_conninfo == LOCAL_DATABASE_URL


def test_local_database_url_preserves_compose_credentials(tmp_path: Path) -> None:
    # Given PostgreSQL credentials in the dotenv file.
    (tmp_path / ".env").write_text(
        "POSTGRES_DB=batches\nPOSTGRES_USER=processor\nPOSTGRES_PASSWORD='p@ss:/word%#'\n"
    )

    # When the local database URL is built.
    url = make_url(Settings().database_conninfo)

    # Then the URL preserves the original credentials.
    assert url.database == "batches"
    assert url.username == "processor"
    assert url.password == "p@ss:/word%#"


@pytest.mark.parametrize("environment", ["test", "staging", "production"])
def test_settings_require_a_database_url_outside_local(
    monkeypatch: pytest.MonkeyPatch, environment: AppEnvironment
) -> None:
    # Given a non-local environment with no database URL.
    monkeypatch.setenv("APP_ENV", environment)

    # When settings are loaded, then the missing URL is rejected.
    with pytest.raises(ValidationError, match="DATABASE_URL is required"):
        Settings()

    # Given an explicit database URL.
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)

    # When settings are reloaded, then that URL is used.
    assert Settings().database_conninfo == DATABASE_URL


def test_environment_database_url_takes_precedence_over_dotenv(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Given a database URL in the dotenv file.
    (tmp_path / ".env").write_text(f"APP_ENV=staging\nDATABASE_URL={DATABASE_URL}\n")

    # When settings are loaded, then the file value is used.
    assert Settings().database_conninfo == DATABASE_URL

    # Given a conflicting environment variable.
    monkeypatch.setenv("DATABASE_URL", LOCAL_DATABASE_URL)

    # When settings are reloaded, then the environment value wins.
    assert Settings().database_conninfo == LOCAL_DATABASE_URL


@pytest.mark.parametrize(
    "origin", ["*", "https://*.example.com", "https://ui.example.com/path"]
)
def test_cors_requires_an_exact_http_origin(
    monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    # Given a wildcard or URL with a path.
    monkeypatch.setenv("CORS_ORIGINS", f'["{origin}"]')

    # When settings are loaded, then the CORS value is rejected.
    with pytest.raises(ValidationError, match="cors_origins"):
        Settings()


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_staging_and_production_cors_reject_http_origins(
    monkeypatch: pytest.MonkeyPatch, environment: AppEnvironment
) -> None:
    # Given a deployed environment with an HTTP origin in the allowlist.
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv(
        "CORS_ORIGINS", '["https://ui.example.com", "http://other.example.com"]'
    )

    # When settings are loaded, then the insecure origin is rejected.
    with pytest.raises(ValidationError, match="CORS_ORIGINS must use HTTPS"):
        Settings()


@pytest.mark.parametrize(
    ("environment", "default"),
    [("local", True), ("test", True), ("staging", False), ("production", False)],
)
def test_metrics_use_the_environment_default_unless_overridden(
    monkeypatch: pytest.MonkeyPatch, environment: AppEnvironment, default: bool
) -> None:
    # Given an environment without a metrics override.
    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    monkeypatch.setenv("APP_ENV", environment)
    monkeypatch.delenv("METRICS_ENABLED", raising=False)

    # When settings are loaded, then metrics use the environment default.
    assert Settings().expose_metrics is default

    # Given an explicit override.
    monkeypatch.setenv("METRICS_ENABLED", str(not default))

    # When settings are reloaded, then the override wins.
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
def test_settings_reject_invalid_telemetry_configuration(
    monkeypatch: pytest.MonkeyPatch, variable: str, value: str
) -> None:
    # Given an invalid trace sample ratio or exporter URL.
    monkeypatch.setenv(variable, value)

    # When settings are loaded, then the invalid variable is reported.
    with pytest.raises(ValidationError, match=variable.lower()):
        Settings()
