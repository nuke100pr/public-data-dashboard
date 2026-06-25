"""Single source of runtime configuration (12-factor: environment variables / .env)."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://pdd:pdd@localhost:5432/pdd"
    db_schema: str = "pdd"

    ogd_api_key: str = ""
    ogd_base_url: str = "https://api.data.gov.in"
    ogd_resource_id: str = ""
    ogd_throttle_seconds: float = 1.0
    ogd_timeout_seconds: float = 60.0
    ogd_max_retries: int = 5

    raw_store_uri: str = "file:///tmp/pdd/raw"
    lake_store_uri: str = "file:///tmp/pdd/lake"
    export_store_uri: str = "file:///tmp/pdd/exports"
    s3_endpoint_url: str | None = None
    aws_region: str = "ap-south-1"

    jwt_secret: str = "dev-only-insecure-secret-change-me"
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    cors_origins: str = "http://localhost:5173"
    public_base_url: str = "http://localhost:8000"
    admin_emails: str = ""
    cookie_secure: bool = False

    alert_webhook_url: str | None = None
    code_version: str = Field(default="dev", description="git SHA, injected at build time")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def admin_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
