"""HTTP contract tests for FastAPI liveness and readiness endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient

from awpo.config import Settings
from awpo.main import create_app


def test_health_live_returns_200() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))
    res = client.get("/health/live")
    assert res.status_code == 200
    assert res.json() == {"status": "alive"}


def test_health_ready_returns_503_with_no_store_in_m0() -> None:
    client = TestClient(create_app(Settings(_env_file=None)))
    res = client.get("/health/ready")
    assert res.status_code == 503
    assert res.headers.get("cache-control") == "no-store"
    body = res.json()
    assert body["status"] == "not_ready"
    assert body["database"] == "unconfigured"
