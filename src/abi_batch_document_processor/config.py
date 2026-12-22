from typing import Literal, Self

from pydantic import AnyHttpUrl, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

AppEnvironment = Literal["local", "test", "staging", "production"]
LOCAL_DATABASE_URL = "postgresql://abi:abi@127.0.0.1:5432/abi"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: AppEnvironment = "local"
    database_url: SecretStr | None = None
    cors_origins: tuple[AnyHttpUrl, ...] = ()

    @field_validator("cors_origins")
    @classmethod
    def validate_origins(
        cls, origins: tuple[AnyHttpUrl, ...]
    ) -> tuple[AnyHttpUrl, ...]:
        for origin in origins:
            if (
                "*" in str(origin)
                or origin.path not in (None, "/")
                or origin.query is not None
                or origin.fragment is not None
                or origin.username is not None
                or origin.password is not None
            ):
                raise ValueError("CORS_ORIGINS must contain exact HTTP(S) origins")
        return origins

    @model_validator(mode="after")
    def require_database_url(self) -> Self:
        if self.database_url is None and self.app_env == "local":
            self.database_url = SecretStr(LOCAL_DATABASE_URL)
        if not self.database_url:
            raise ValueError("DATABASE_URL is required")
        return self

    @property
    def database_conninfo(self) -> str:
        assert self.database_url is not None
        return self.database_url.get_secret_value()
