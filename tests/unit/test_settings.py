import pytest
from pydantic import ValidationError
from sqlalchemy import make_url

from abi_batch_document_processor.config import Settings

DATABASE_URL = "postgresql://abi:abi@localhost:5432/abi_test"
LOCAL_DATABASE_URL = "postgresql://abi:abi@127.0.0.1:5432/abi"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_DB", raising=False)
    monkeypatch.delenv("POSTGRES_USER", raising=False)
    monkeypatch.delenv("POSTGRES_PASSWORD", raising=False)
    monkeypatch.delenv("CORS_ORIGINS", raising=False)


def test_local_defaults():
    settings = Settings()

    assert settings.app_env == "local"
    assert settings.database_conninfo == LOCAL_DATABASE_URL


def test_local_database_url_uses_compose_credentials(tmp_path):
    (tmp_path / ".env").write_text(
        "POSTGRES_DB=batches\nPOSTGRES_USER=processor\nPOSTGRES_PASSWORD='p@ss:/word%#'\n"
    )
    url = make_url(Settings().database_conninfo)

    assert url.database == "batches"
    assert url.username == "processor"
    assert url.password == "p@ss:/word%#"


@pytest.mark.parametrize("environment", ["test", "staging", "production"])
def test_nonlocal_requires_database_url(monkeypatch, environment):
    monkeypatch.setenv("APP_ENV", environment)

    with pytest.raises(ValidationError, match="DATABASE_URL is required"):
        Settings()

    monkeypatch.setenv("DATABASE_URL", DATABASE_URL)
    assert Settings().database_conninfo == DATABASE_URL


def test_environment_overrides_dotenv(monkeypatch, tmp_path):
    (tmp_path / ".env").write_text(f"APP_ENV=staging\nDATABASE_URL={DATABASE_URL}\n")
    assert Settings().database_conninfo == DATABASE_URL

    monkeypatch.setenv("DATABASE_URL", LOCAL_DATABASE_URL)
    assert Settings().database_conninfo == LOCAL_DATABASE_URL


@pytest.mark.parametrize(
    "origin", ["*", "https://*.example.com", "https://ui.example.com/path"]
)
def test_cors_requires_an_exact_http_origin(monkeypatch, origin):
    monkeypatch.setenv("CORS_ORIGINS", f'["{origin}"]')

    with pytest.raises(ValidationError, match="cors_origins"):
        Settings()
