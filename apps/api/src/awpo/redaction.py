"""Deterministic pre-persistence secret and PII redaction for trace payloads."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("OPENAI_KEY", re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{16,}\b")),
    ("ANTHROPIC_KEY", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b")),
    ("GITHUB_TOKEN", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("AWS_ACCESS_KEY", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("BEARER_TOKEN", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}")),
    (
        "DB_URL",
        re.compile(r"\b(?:postgres(?:ql)?(?:\+\w+)?|mysql|redis|mongodb)://[^\s'\"`]+"),
    ),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
)

_SENSITIVE_KEY_TOKENS = (
    "api_key",
    "apikey",
    "authorization",
    "password",
    "passwd",
    "secret",
    "token",
    "credential",
    "database_url",
)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(tok in lowered for tok in _SENSITIVE_KEY_TOKENS)


def redact_text(text: str, *, extra_secrets: Iterable[str] = ()) -> str:
    """Scrub recognized secrets, PII patterns, and registered exact secret values."""
    redacted = text
    for secret in extra_secrets:
        if secret and len(secret) >= 6:
            redacted = redacted.replace(secret, "[REDACTED:SECRET]")
    for label, pattern in _PATTERNS:
        redacted = pattern.sub(f"[REDACTED:{label}]", redacted)
    return redacted


def redact_payload(value: Any, *, extra_secrets: Iterable[str] = ()) -> Any:
    """Recursively redact nested JSON-like structures prior to persistence."""
    secret_tuple = tuple(extra_secrets)
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact_text(value, extra_secrets=secret_tuple)
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str) and v is not None:
                sanitized[key_str] = "[REDACTED:KEY_FIELD]"
            else:
                sanitized[key_str] = redact_payload(v, extra_secrets=secret_tuple)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [redact_payload(item, extra_secrets=secret_tuple) for item in value]
    return redact_text(str(value), extra_secrets=secret_tuple)
