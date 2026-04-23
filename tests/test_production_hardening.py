import os

import pytest

from app import create_app


def test_health_endpoints_are_available(client):
    live = client.get("/health/live")
    ready = client.get("/health/ready")

    assert live.status_code == 200
    assert live.get_json()["status"] == "live"
    assert ready.status_code == 200
    assert ready.get_json()["status"] == "ready"


def test_login_rate_limit_kicks_in(client):
    client.post("/signup", json={"username": "tester", "password": "password123"})

    last_response = None
    for _ in range(10):
        last_response = client.post("/login", json={"username": "tester", "password": "wrongpass"})
        assert last_response.status_code == 401

    limited = client.post("/login", json={"username": "tester", "password": "wrongpass"})

    assert last_response is not None
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers


def test_production_requires_real_secrets_and_database(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://ai_analyst:change_me_now@db:5432/ai_analyst")
    monkeypatch.setenv("SECRET_KEY", "CHANGE_THIS_TO_A_RANDOM_VALUE")
    monkeypatch.setenv("JWT_SECRET_KEY", "<CHANGE_THIS_TO_A_LONG_RANDOM_JWT_SECRET>")

    with pytest.raises(RuntimeError) as exc:
        create_app()

    message = str(exc.value)
    assert "SECRET_KEY" in message
    assert "DATABASE_URL" in message

    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
