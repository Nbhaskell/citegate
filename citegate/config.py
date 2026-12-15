"""Settings read from environment variables (and a local .env file). See docs/TRD.md section 9.

Only the settings that exist so far are here; each phase adds the ones it uses.
"""

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    @field_validator("ollama_url")
    @classmethod
    def http_only(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("CITEGATE_OLLAMA_URL must start with http:// or https://")
        return value.rstrip("/")
