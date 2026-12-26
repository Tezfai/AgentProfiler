"""Validated configuration for AgentProfiler. No external services are contacted here."""

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings with safe offline defaults and secret-safe validation."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        frozen=True,
        hide_input_in_errors=True,
    )

    app_env: Literal["development", "test", "production"] = "development"
    debug_mode: bool = False
    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)

    database_url: SecretStr | None = None

    llm_provider: Literal["mock", "openai"] = "mock"
    llm_model: str = "gpt-4o-mini"
    openai_api_key: SecretStr | None = None
    llm_seed: int | None = 42
    llm_max_calls_per_run: int = Field(default=25, ge=1, le=10_000)
    llm_max_tokens_per_run: int = Field(default=50_000, ge=1, le=10_000_000)
    llm_max_input_tokens_per_run: int = Field(default=40_000, ge=1, le=10_000_000)
    llm_max_output_tokens_per_run: int = Field(default=10_000, ge=1, le=10_000_000)

    similarity_mode: Literal["exact_only", "difflib", "minilm"] = "difflib"
    similarity_threshold: float = Field(default=0.90, ge=0.0, le=1.0)
    rate_card_version: str = "llm-usd-v1"
    trace_output_dir: Path = Path(".local/traces")

    openai_agents_disable_tracing: bool = True
    langsmith_tracing: bool = False

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None:
            return None
        raw = value.get_secret_value()
        allowed_prefixes = (
            "sqlite:///",
            "postgresql://",
            "postgresql+psycopg://",
            "postgres://",
        )
        if not raw.startswith(allowed_prefixes):
            raise ValueError("DATABASE_URL must use a supported SQLite or PostgreSQL scheme")
        return value

    def extra_secret_values(self) -> tuple[str, ...]:
        """Return configured secret values for exact-match scrubbing prior to trace persistence."""
        secrets: list[str] = []
        if self.openai_api_key is not None:
            val = self.openai_api_key.get_secret_value()
            if val:
                secrets.append(val)
        if self.database_url is not None:
            val = self.database_url.get_secret_value()
            if val and not val.startswith("sqlite:///"):
                secrets.append(val)
        return tuple(secrets)
