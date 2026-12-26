"""Tests for validated offline-safe Settings and secret masking."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from awpo.config import Settings


def test_default_settings_are_offline_and_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in (
        "DATABASE_URL",
        "LLM_PROVIDER",
        "OPENAI_API_KEY",
        "LANGSMITH_TRACING",
        "OPENAI_AGENTS_DISABLE_TRACING",
    ):
        monkeypatch.delenv(var, raising=False)

    settings = Settings(_env_file=None)
    assert settings.llm_provider == "mock"
    assert settings.openai_api_key is None
    assert settings.openai_agents_disable_tracing is True
    assert settings.langsmith_tracing is False
    assert settings.llm_max_calls_per_run == 25
    assert settings.llm_max_tokens_per_run == 50_000


def test_invalid_database_url_does_not_leak_secret() -> None:
    secret_url = "mysql://admin:supersecretpw123@127.0.0.1:3306/db"
    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None, database_url=secret_url)
    assert "supersecretpw123" not in str(exc_info.value)


def test_valid_sqlite_and_postgres_urls_are_masked() -> None:
    pg_url = "postgresql+psycopg://awpo_app:hiddenpw@127.0.0.1:5432/awpo"
    settings = Settings(_env_file=None, database_url=pg_url, openai_api_key="sk-testsecretvalue99")
    rendered = repr(settings)
    assert "hiddenpw" not in rendered
    assert "sk-testsecretvalue99" not in rendered
    assert "sk-testsecretvalue99" in settings.extra_secret_values()
    assert pg_url in settings.extra_secret_values()
