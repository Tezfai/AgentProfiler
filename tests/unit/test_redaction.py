"""Tests for pre-persistence secret and PII redaction."""

from __future__ import annotations

from awpo.redaction import redact_payload, redact_text


def test_redact_text_scrubs_secrets_and_pii() -> None:
    raw = (
        "Key sk-proj-abcdefghijklmnopqrstuvwxyz1234, "
        "Authorization: Bearer abcdef1234567890, "
        "db postgresql+psycopg://user:pw@127.0.0.1:5432/awpo, "
        "contact alice@example.com, ssn 123-45-6789"
    )
    redacted = redact_text(raw, extra_secrets=("custom-vault-token-42",))
    assert "sk-proj-" not in redacted
    assert "abcdef1234567890" not in redacted
    assert "user:pw" not in redacted
    assert "alice@example.com" not in redacted
    assert "123-45-6789" not in redacted
    assert "[REDACTED:OPENAI_KEY]" in redacted
    assert "[REDACTED:BEARER_TOKEN]" in redacted
    assert "[REDACTED:DB_URL]" in redacted
    assert "[REDACTED:EMAIL]" in redacted
    assert "[REDACTED:SSN]" in redacted


def test_redact_payload_scrubs_sensitive_keys_and_nested_values() -> None:
    payload = {
        "api_key": "raw-value",
        "nested": {
            "authorization": "Bearer some-long-token-value",
            "note": "email bob@corp.test with custom-vault-token-42",
        },
        "items": ["safe", "sk-live-1234567890abcdefghij"],
    }
    sanitized = redact_payload(payload, extra_secrets=("custom-vault-token-42",))
    assert sanitized["api_key"] == "[REDACTED:KEY_FIELD]"
    assert sanitized["nested"]["authorization"] == "[REDACTED:KEY_FIELD]"
    assert "bob@corp.test" not in sanitized["nested"]["note"]
    assert "custom-vault-token-42" not in sanitized["nested"]["note"]
    assert sanitized["items"][0] == "safe"
    assert sanitized["items"][1] == "[REDACTED:OPENAI_KEY]"
