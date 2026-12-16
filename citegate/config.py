"""Settings read from environment variables (and a local .env file). See docs/TRD.md section 9.

Only the settings that exist so far are here; each phase adds the ones it uses.
"""

from decimal import Decimal
from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MICRO = 1_000_000


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    ollama_url: str = Field(
        default="http://127.0.0.1:11434", validation_alias="CITEGATE_OLLAMA_URL"
    )
    # Cloudflare Access service token for the tunnel to the home PC (Phase 6); both or neither.
    ollama_access_id: SecretStr | None = Field(
        default=None, validation_alias="CITEGATE_OLLAMA_ACCESS_ID"
    )
    ollama_access_secret: SecretStr | None = Field(
        default=None, validation_alias="CITEGATE_OLLAMA_ACCESS_SECRET"
    )
    # Hosted calls send prompt text to a third party and cost money, so they are opt-in.
    allow_hosted: bool = Field(default=False, validation_alias="CITEGATE_ALLOW_HOSTED")
    # Without a database the /v1 routes answer 503: keys and limits live there.
    database_url: SecretStr | None = Field(default=None, validation_alias="CITEGATE_DATABASE_URL")
    global_daily_limit_usd: Decimal = Field(
        default=Decimal("1.00"), ge=0, validation_alias="CITEGATE_GLOBAL_DAILY_LIMIT_USD"
    )
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    # Empty: spans and metrics are not sent (tracing off). Local collector: http://127.0.0.1:4318
    otlp_endpoint: str | None = Field(default=None, validation_alias="CITEGATE_OTLP_ENDPOINT")
    otlp_headers: SecretStr | None = Field(default=None, validation_alias="CITEGATE_OTLP_HEADERS")
    # The one dashboard login (D-029): an argon2 hash from `python -m citegate.db hash-password`.
    # Empty: the admin login answers 503 and the dashboard cannot be used.
    admin_password_hash: SecretStr | None = Field(
        default=None, validation_alias="CITEGATE_ADMIN_PASSWORD_HASH"
    )
    # Signs the session cookie. Empty (local only): a random key at each start, so sessions end
    # when the API restarts.
    session_secret: SecretStr | None = Field(
        default=None, min_length=32, validation_alias="CITEGATE_SESSION_SECRET"
    )
    # The built dashboard (web/dist) to serve at /; set in the container image. Empty: not served
    # (locally the Vite dev server shows it).
    web_dir: Path | None = Field(default=None, validation_alias="CITEGATE_WEB_DIR")
    # True in the cloud: secure cookies, and the session secret and admin hash are required.
    deployed: bool = Field(default=False, validation_alias="CITEGATE_DEPLOYED")

    @field_validator("ollama_url", "otlp_endpoint")
    @classmethod
    def http_only(cls, value: str | None) -> str | None:
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("the URL must start with http:// or https://")
        return value.rstrip("/")

    @model_validator(mode="after")
    def access_token_pair(self) -> "Settings":
        if (self.ollama_access_id is None) != (self.ollama_access_secret is None):
            raise ValueError("set both CITEGATE_OLLAMA_ACCESS_ID and CITEGATE_OLLAMA_ACCESS_SECRET")
        return self

    @property
    def ollama_headers(self) -> dict[str, str]:
        # Never over plain HTTP: the secret would travel in clear text.
        if self.ollama_access_id is None or self.ollama_access_secret is None:
            return {}
        if not self.ollama_url.startswith("https://"):
            return {}
        return {
            "CF-Access-Client-Id": self.ollama_access_id.get_secret_value(),
            "CF-Access-Client-Secret": self.ollama_access_secret.get_secret_value(),
        }

    @model_validator(mode="after")
    def deployed_needs_secrets(self) -> "Settings":
        if self.deployed and (self.session_secret is None or self.admin_password_hash is None):
            raise ValueError(
                "CITEGATE_DEPLOYED needs CITEGATE_SESSION_SECRET and CITEGATE_ADMIN_PASSWORD_HASH"
            )
        return self

    @property
    def global_daily_limit_microusd(self) -> int:
        return int(self.global_daily_limit_usd * MICRO)  # Decimal, so no float rounding
