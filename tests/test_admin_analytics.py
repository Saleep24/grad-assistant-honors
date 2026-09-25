"""Admin analytics endpoint: auth, empty log, and aggregation correctness."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from grad_assistant.analytics import aggregate_log
from grad_assistant.api.app import create_app

TOKEN = "s3cret"


@pytest.fixture
def make_client(monkeypatch):
    def _make(**env):
        monkeypatch.setenv("CACHE_ENABLED", "false")
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return TestClient(create_app())

    return _make


def _line(ts: str, **overrides) -> str:
    entry = {
        "ts": ts,
        "question": "How do I apply?",
        "classification": "SIMPLE",
        "program": None,
        "confidence": 0.9,
        "latency_ms": 1200.0,
        "cache_hit": False,
        "declined": False,
    }
    entry.update(overrides)
    return json.dumps(entry)


def _write_fixture(path: Path) -> None:
    today = datetime.now(UTC).date()
    ts_today = f"{today.isoformat()}T10:00:00+00:00"
    ts_yesterday = f"{(today - timedelta(days=1)).isoformat()}T10:00:00+00:00"
    ts_old = f"{(today - timedelta(days=45)).isoformat()}T10:00:00+00:00"
    lines = [
        _line(ts_today, latency_ms=100.0, confidence=0.05, cache_hit=True),
        _line(ts_today, latency_ms=200.0, confidence=0.95, program="cs_ms"),
        "{not valid json",
        _line(ts_yesterday, latency_ms=300.0, confidence=1.0, classification="MODERATE"),
        _line(
            ts_yesterday,
            question="Is there a Nursing DNP?",
            latency_ms=400.0,
            confidence=0.0,
            declined=True,
            classification=None,
            program="nursing_dnp",
        ),
        _line(
            ts_old,
            question="is  there a nursing dnp",
            latency_ms=500.0,
            confidence=0.0,
            declined=True,
            classification=None,
            program="nursing_dnp",
        ),
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_analytics_503_when_admin_token_unset(make_client, monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    with make_client() as client:
        assert client.get("/api/admin/analytics").status_code == 503


def test_analytics_401_on_missing_or_wrong_token(make_client):
    with make_client(ADMIN_TOKEN=TOKEN) as client:
        assert client.get("/api/admin/analytics").status_code == 401
        response = client.get("/api/admin/analytics", headers={"X-Admin-Token": "wrong"})
        assert response.status_code == 401


def test_admin_endpoints_rate_limited(make_client):
    with make_client(ADMIN_TOKEN=TOKEN, CHAT_RATE_LIMIT_PER_MINUTE="3") as client:
        statuses = [
            client.get("/api/admin/analytics", headers={"X-Admin-Token": "wrong"}).status_code
            for _ in range(5)
        ]
        assert statuses[:3] == [401, 401, 401]
        assert statuses[3:] == [429, 429]
        for _ in range(3):
            assert client.get("/api/health").status_code == 200


def test_aggregate_log_truncation_flag(tmp_path: Path):
    log_path = tmp_path / "questions.jsonl"
    ts = f"{datetime.now(UTC).date().isoformat()}T10:00:00+00:00"
    log_path.write_text("\n".join(_line(ts) for _ in range(5)) + "\n", encoding="utf-8")
    capped = aggregate_log(log_path, max_lines=3)
    assert capped["truncated"] is True
    assert capped["total"] == 3
    full = aggregate_log(log_path)
    assert full["truncated"] is False
    assert full["total"] == 5


def test_analytics_empty_log(make_client, tmp_path: Path):
    with make_client(ADMIN_TOKEN=TOKEN, ANALYTICS_PATH=str(tmp_path / "absent.jsonl")) as client:
        response = client.get("/api/admin/analytics", headers={"X-Admin-Token": TOKEN})
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 0
    assert data["truncated"] is False
    assert data["declined_total"] == 0
    assert data["cache_hit_rate"] is None
    assert data["latency"]["p50"] is None
    assert data["latency"]["p90"] is None
    assert len(data["daily"]) == 30
    assert all(day["count"] == 0 for day in data["daily"])
    assert data["top_declined"] == []
    assert data["classifications"] == []
    assert data["programs"] == []
    assert sum(b["count"] for b in data["confidence_histogram"]) == 0


def test_analytics_aggregation(make_client, tmp_path: Path):
    log_path = tmp_path / "questions.jsonl"
    _write_fixture(log_path)
    with make_client(ADMIN_TOKEN=TOKEN, ANALYTICS_PATH=str(log_path)) as client:
        response = client.get("/api/admin/analytics", headers={"X-Admin-Token": TOKEN})
    assert response.status_code == 200
    data = response.json()

    # Malformed line skipped; the 45-day-old entry still counts toward totals
    assert data["total"] == 5
    assert data["truncated"] is False
    assert data["declined_total"] == 2
    assert data["cache_hit_rate"] == 0.2

    # Nearest-rank percentiles over [100, 200, 300, 400, 500]
    assert data["latency"]["p50"] == 300.0
    assert data["latency"]["p90"] == 500.0
    histogram = {b["label"]: b["count"] for b in data["latency"]["histogram"]}
    assert histogram["0-250 ms"] == 2
    assert histogram["250-500 ms"] == 2
    assert histogram["500-1000 ms"] == 1
    assert histogram["8000+ ms"] == 0

    bins = data["confidence_histogram"]
    assert len(bins) == 10
    assert bins[0]["count"] == 3  # 0.05 plus the two declined 0.0 entries
    assert bins[9]["count"] == 2  # 0.95 and 1.0 share the top bin

    # Daily covers the last 30 days only, oldest first
    assert len(data["daily"]) == 30
    assert data["daily"][-1]["count"] == 2
    assert data["daily"][-2]["count"] == 2
    assert sum(day["count"] for day in data["daily"]) == 4

    # Case and whitespace variants group; original text is preserved for display
    assert data["top_declined"] == [{"question": "Is there a Nursing DNP?", "count": 2}]

    classifications = {c["name"]: c["count"] for c in data["classifications"]}
    assert classifications == {"SIMPLE": 2, "MODERATE": 1, "unknown": 2}
    programs = {p["name"]: p["count"] for p in data["programs"]}
    assert programs == {"none": 2, "cs_ms": 1, "nursing_dnp": 2}


def test_admin_page_served(make_client):
    with make_client() as client:
        response = client.get("/admin")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Corpus shopping list" in response.text
    assert "/api/admin/analytics" in response.text
    assert "X-Admin-Token" in response.text
