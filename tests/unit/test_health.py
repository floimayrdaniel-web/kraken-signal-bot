from __future__ import annotations

from fastapi.testclient import TestClient

from signalbot.api.app import create_app
from signalbot.core.config import load_settings


def test_liveness_ok() -> None:
    with TestClient(create_app(load_settings())) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_readiness_without_database_is_503_and_safe() -> None:
    settings = load_settings(kraken_spot_api_key="AKEY", kraken_spot_api_secret="ASECRET")
    with TestClient(create_app(settings)) as client:
        resp = client.get("/health/ready")
    assert resp.status_code == 503
    body = resp.json()
    assert body["checks"]["database"] == "not_configured"
    assert body["config"]["trading_mode"] == "observe"
    assert "AKEY" not in resp.text
    assert "ASECRET" not in resp.text


def test_readiness_with_unreachable_database_is_503() -> None:
    settings = load_settings(database_url="postgresql://u:p@127.0.0.1:1/none")
    with TestClient(create_app(settings)) as client:
        resp = client.get("/health/ready")
    assert resp.status_code == 503
    assert resp.json()["checks"]["database"] == "error"


def test_docs_disabled_in_production() -> None:
    settings = load_settings(app_env="production", database_url="postgresql://u:p@h/db")
    client = TestClient(create_app(settings))  # no lifespan: no DB connection needed
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
