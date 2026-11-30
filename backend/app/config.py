from __future__ import annotations

import hashlib
import hmac
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_APP_SECRET = "dev-insecure-app-secret-change-me"
DEFAULT_DATABASE_URL = "postgresql://scribe_app:scribe_app_dev@localhost:5432/scribe"
DEFAULT_MIGRATION_URL = "postgresql://scribe_owner:scribe_owner_dev@localhost:5432/scribe"

AppEnv = Literal["development", "test", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False, env_ignore_empty=True)

    app_env: AppEnv = "development"
    # Render injects RENDER_EXTERNAL_URL (https://<service>.onrender.com); an explicit APP_BASE_URL wins.
    app_base_url: str = Field(
        default="http://localhost:8000", validation_alias=AliasChoices("app_base_url", "render_external_url")
    )
    app_secret: SecretStr = SecretStr(DEFAULT_APP_SECRET)
    database_url: str = DEFAULT_DATABASE_URL
    database_migration_url: str = DEFAULT_MIGRATION_URL
    app_db_role: str = "scribe_app"
    db_pool_size: int = 5
    artifact_root: Path = Path("/data/artifacts")
    # local = private volume (Compose); postgres = bytea rows in artifact_blob for hosts without a durable disk (D35).
    artifact_backend: Literal["local", "postgres"] = "local"
    # Run the durable job loop inside the web process (single-service hosts such as Render free, D35).
    run_worker_in_process: bool = False
    frontend_dist: Path = Path("/app/frontend_dist")
    trust_proxy_headers: bool = False
    # Trusted proxies appending to X-Forwarded-For; the client IP is the entry this many hops from the right.
    trusted_proxy_hops: int = Field(default=1, ge=1, le=5)
    log_level: str = "INFO"

    sms_otp_provider: Literal["", "log", "twilio", "test"] = ""
    otp_hmac_secret: SecretStr | None = None
    twilio_account_sid: str = ""
    twilio_auth_token: SecretStr = SecretStr("")
    twilio_verify_service_sid: str = ""
    otp_phone_hourly_limit: int = 5
    otp_ip_hourly_limit: int = 20
    sample_ip_hourly_limit: int = Field(
        default=20,
        gt=0,
        validation_alias=AliasChoices("sample_session_rate_limit_per_hour", "sample_ip_hourly_limit"),
    )
    session_ttl_days: int = 30
    # D38: phone SMS OTP is off until an SMS provider can reach arbitrary numbers; email + password is the default.
    phone_otp_enabled: bool = False
    login_failure_limit: int = Field(default=10, gt=0)
    login_failure_window_minutes: int = Field(default=15, gt=0)
    signup_ip_hourly_limit: int = Field(default=20, gt=0)

    gemini_api_key: SecretStr = SecretStr("")
    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_stt_model: str = "saaras:v4"
    sarvam_timeout_seconds: float = Field(default=30.0, gt=0)
    gemini_model: str = "gemini-3.8-flash"
    # Gemini 3+ models take a thinking level; 2.5 models ignore it (they use a thinking budget instead).
    gemini_thinking_level: Literal["minimal", "low", "medium", "high"] = "low"
    gemini_timeout_seconds: float = Field(default=60.0, gt=0)
    ffmpeg_path: str = ""
    voice_auto_record: bool = True
    # Set on a secondary deployment (D43) to send every visitor to the primary service, e.g. https://x.onrender.com
    canonical_url: str = ""
    # D39: master switch for the WhatsApp channel; credentials alone never turn it on.
    whatsapp_enabled: bool = False
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")
    whatsapp_waba_id: str = Field(
        default="", validation_alias=AliasChoices("whatsapp_business_account_id", "whatsapp_waba_id")
    )
    whatsapp_display_number: str = ""
    # Graph API v26.0 released 2026-07-29 (developers.facebook.com/docs/graph-api/changelog/version26.0).
    whatsapp_graph_version: str = "v26.0"
    whatsapp_graph_base_url: str = "https://graph.facebook.com"
    whatsapp_max_body_bytes: int = Field(default=262_144, gt=0)
    whatsapp_send_timeout_seconds: float = Field(default=10.0, gt=0)
    # Approved utility template with one body text parameter, used outside the 24-hour service window.
    whatsapp_template_name: str = ""
    whatsapp_template_language: str = "en"
    # Approved template with a DOCUMENT header and one body text parameter, for documents outside the window.
    whatsapp_document_template_name: str = ""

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

    @property
    def whatsapp_inbound_configured(self) -> bool:
        return self.whatsapp_enabled and bool(
            self.whatsapp_app_secret.get_secret_value() and self.whatsapp_phone_number_id
        )

    @property
    def whatsapp_outbound_configured(self) -> bool:
        return self.whatsapp_enabled and bool(
            self.whatsapp_access_token.get_secret_value() and self.whatsapp_phone_number_id
        )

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
