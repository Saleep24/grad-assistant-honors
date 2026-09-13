"""Admin auth, chat message length cap, and per-IP rate limiting."""

import pytest
from fastapi.testclient import TestClient

from grad_assistant.api.app import create_app


@pytest.fixture
def make_client(monkeypatch):
    def _make(**env):
        monkeypatch.setenv("CACHE_ENABLED", "false")
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return TestClient(create_app())

    return _make


def test_admin_disabled_without_token(make_client, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    with make_client() as client:
        assert client.post("/api/admin/ensure-collection").status_code == 503
        assert client.post("/api/admin/ensure-cache").status_code == 503


def test_admin_rejects_missing_or_wrong_token(make_client):
    with make_client(ADMIN_TOKEN="s3cret") as client:
        assert client.post("/api/admin/ensure-cache").status_code == 401
        response = client.post(
            "/api/admin/ensure-cache", headers={"X-Admin-Token": "wrong"}
        )
        assert response.status_code == 401


def test_admin_accepts_valid_token(make_client):
    with make_client(ADMIN_TOKEN="s3cret") as client:
        response = client.post(
            "/api/admin/ensure-cache", headers={"X-Admin-Token": "s3cret"}
        )
        assert response.status_code == 200
        assert response.json() == {"status": "cache_ready"}


def test_chat_rejects_oversized_message(make_client):
    with make_client(CHAT_MAX_MESSAGE_LENGTH="50") as client:
        response = client.post("/api/chat", json={"message": "x" * 51})
        assert response.status_code == 413


def test_chat_rejects_empty_message(make_client):
    with make_client() as client:
        assert client.post("/api/chat", json={"message": "   "}).status_code == 422


def test_chat_rate_limit(make_client):
    with make_client(CHAT_RATE_LIMIT_PER_MINUTE="3", CHAT_MAX_MESSAGE_LENGTH="10") as client:
        statuses = [
            client.post("/api/chat", json={"message": "x" * 11}).status_code
            for _ in range(5)
        ]
        assert statuses[:3] == [413, 413, 413]
        assert statuses[3:] == [429, 429]


def test_rate_limit_does_not_touch_health(make_client):
    with make_client(CHAT_RATE_LIMIT_PER_MINUTE="1") as client:
        for _ in range(5):
            assert client.get("/api/health").status_code == 200
