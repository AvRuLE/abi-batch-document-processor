from typing import Literal, Self

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

AppEnvironment = Literal["local", "test", "staging", "production"]
HTTPS_ENVIRONMENTS = frozenset({"staging", "production"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: AppEnvironment = "local"
    database_url: SecretStr | None = None
    postgres_db: str = Field(default="abi", min_length=1)
    postgres_user: str = Field(default="abi", min_length=1)
    postgres_password: SecretStr = Field(default=SecretStr("abi"), min_length=1)
    database_pool_size: int = Field(default=4, ge=1)
    database_pool_timeout: float = Field(default=5, gt=0, allow_inf_nan=False)
    metrics_enabled: bool | None = None
    otel_service_name: str = Field(default="abi-batch-document-processor", min_length=1)
    otel_traces_sampler_arg: float = Field(default=1, ge=0, le=1, allow_inf_nan=False)
    otel_exporter_otlp_traces_endpoint: AnyHttpUrl | None = None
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
    def validate_environment(self) -> Self:
        if self.requires_https and any(
            origin.scheme != "https" for origin in self.cors_origins
        ):
            raise ValueError("CORS_ORIGINS must use HTTPS in staging and production")
        if self.database_url is None and self.app_env == "local":
            url = URL.create(
                "postgresql",
                username=self.postgres_user,
                password=self.postgres_password.get_secret_value(),
                host="127.0.0.1",
                port=5432,
                database=self.postgres_db,
            )
            self.database_url = SecretStr(url.render_as_string(hide_password=False))
        if not self.database_url:
            raise ValueError("DATABASE_URL is required")
        return self

    @property
    def requires_https(self) -> bool:
        return self.app_env in HTTPS_ENVIRONMENTS

    @property
    def cors_allow_origins(self) -> list[str]:
        if self.app_env == "local":
            return ["*"]
        return [str(origin).rstrip("/") for origin in self.cors_origins]

    @property
    def expose_metrics(self) -> bool:
        if self.metrics_enabled is not None:
            return self.metrics_enabled
        return self.app_env in {"local", "test"}

    @property
    def database_conninfo(self) -> str:
        assert self.database_url is not None
        return self.database_url.get_secret_value()
