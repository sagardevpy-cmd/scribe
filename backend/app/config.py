from __future__ import annotations

import hashlib
import hmac
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_APP_SECRET = "dev-insecure-app-secret-change-me"
DEFAULT_DATABASE_URL = "postgresql://scribe_app:scribe_app_dev@localhost:5432/scribe"
DEFAULT_MIGRATION_URL = "postgresql://scribe_owner:scribe_owner_dev@localhost:5432/scribe"

AppEnv = Literal["development", "test", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    app_env: AppEnv = "development"
    app_base_url: str = "http://localhost:8000"
    app_secret: SecretStr = SecretStr(DEFAULT_APP_SECRET)
    database_url: str = DEFAULT_DATABASE_URL
    database_migration_url: str = DEFAULT_MIGRATION_URL
    app_db_role: str = "scribe_app"
    db_pool_size: int = 5
    artifact_root: Path = Path("/data/artifacts")
    frontend_dist: Path = Path("/app/frontend_dist")
    trust_proxy_headers: bool = False
    log_level: str = "INFO"

    sms_otp_provider: Literal["", "log", "twilio", "test"] = ""
    otp_hmac_secret: SecretStr | None = None
    twilio_account_sid: str = ""
    twilio_auth_token: SecretStr = SecretStr("")
    twilio_verify_service_sid: str = ""
    otp_phone_hourly_limit: int = 5
    otp_ip_hourly_limit: int = 20
    sample_ip_hourly_limit: int = 20
    session_ttl_days: int = 30

    gemini_api_key: SecretStr = SecretStr("")
    sarvam_api_key: SecretStr = SecretStr("")
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")

    worker_heartbeat_seconds: float = Field(default=10.0, gt=0)
    worker_poll_seconds: float = Field(default=1.0, gt=0)

    @model_validator(mode="after")
    def _production_guards(self) -> Settings:
        if self.app_env == "production":
            secret = self.app_secret.get_secret_value()
            if secret == DEFAULT_APP_SECRET or len(secret) < 32:
                raise ValueError("APP_SECRET must be set to a non-default value of at least 32 characters")
        return self

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def effective_sms_provider(self) -> Literal["log", "twilio", "test"] | None:
        p = self.sms_otp_provider
        if p == "twilio":
            if (
                self.twilio_account_sid
                and self.twilio_auth_token.get_secret_value()
                and (self.twilio_verify_service_sid)
            ):
                return "twilio"
            return None
        if p == "log":
            return None if self.is_production else "log"
        if p == "test":
            return "test" if self.app_env == "test" else None
        return None

    def otp_hmac_key(self) -> bytes:
        if self.otp_hmac_secret is not None and self.otp_hmac_secret.get_secret_value():
            return self.otp_hmac_secret.get_secret_value().encode()
        return hmac.new(self.app_secret.get_secret_value().encode(), b"otp-hmac", hashlib.sha256).digest()


@lru_cache
def get_settings() -> Settings:
    return Settings()


def sqlalchemy_url(url: str) -> str:
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url
