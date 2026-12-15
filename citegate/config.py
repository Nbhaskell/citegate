"""Settings read from environment variables (and a local .env file). See docs/TRD.md section 9.

Only the settings that exist so far are here; each phase adds the ones it uses.
"""

from decimal import Decimal

from pydantic import Field, SecretStr, field_validator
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

    @field_validator("ollama_url", "otlp_endpoint")
    @classmethod
    def http_only(cls, value: str | None) -> str | None:
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("the URL must start with http:// or https://")
        return value.rstrip("/")

    @property
    def global_daily_limit_microusd(self) -> int:
        return int(self.global_daily_limit_usd * MICRO)  # Decimal, so no float rounding
