# PROMPT:
# Build pytest coverage for the ingestion endpoint with idempotency and partial-failure behavior.
# Validate that duplicate event_id records are ignored and malformed payload entries are reported.
# CHANGES MADE:
# Added deterministic payload fixtures, explicit assertions for accepted/duplicate/failed counters,
# and health checks to ensure app startup and DB lifecycle are validated.

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient


def _app_for_test(tmp_path: Path):
    db_path = tmp_path / "test.db"
    os.environ["STORE_INTEL_DB_PATH"] = str(db_path)
    os.environ.pop("POS_TRANSACTIONS_CSV", None)
    from store_intel_api.main import app

    return app


def test_ingest_success_and_duplicate(tmp_path: Path) -> None:
    with TestClient(_app_for_test(tmp_path)) as client:
        payload = [
            {
                "event_id": "evt-1",
                "store_id": "STORE_BLR_001",
                "camera_id": "CAM_1",
                "visitor_id": "VIS_1",
                "event_type": "ENTRY",
                "timestamp": "2026-06-02T10:00:00+00:00",
                "zone_id": None,
                "dwell_ms": 0,
                "is_staff": False,
                "confidence": 0.91,
                "metadata": {"session_seq": 1},
            }
        ]
        first = client.post("/events/ingest", json=payload)
        assert first.status_code == 200
        assert first.json()["accepted"] == 1
        assert first.json()["duplicate"] == 0

        second = client.post("/events/ingest", json=payload)
        assert second.status_code == 200
        assert second.json()["accepted"] == 0
        assert second.json()["duplicate"] == 1


def test_ingest_partial_failure(tmp_path: Path) -> None:
    with TestClient(_app_for_test(tmp_path)) as client:
        payload = [
            {
                "event_id": "evt-good",
                "store_id": "STORE_BLR_001",
                "camera_id": "CAM_1",
                "visitor_id": "VIS_1",
                "event_type": "ENTRY",
                "timestamp": "2026-06-02T10:00:00+00:00",
                "zone_id": None,
                "dwell_ms": 0,
                "is_staff": False,
                "confidence": 0.91,
                "metadata": {"session_seq": 1},
            },
            {
                "event_id": "evt-bad",
                "store_id": "STORE_BLR_001",
                "camera_id": "CAM_1",
                "visitor_id": "VIS_2",
                "event_type": "NOT_A_REAL_EVENT",
                "timestamp": "2026-06-02T10:01:00+00:00",
                "zone_id": None,
                "dwell_ms": 0,
                "is_staff": False,
                "confidence": 0.7,
                "metadata": {},
            },
        ]
        resp = client.post("/events/ingest", json=payload)
        assert resp.status_code == 200
        body = resp.json()
        assert body["accepted"] == 1
        assert body["failed"] == 1
        assert body["duplicate"] == 0
        assert len(body["errors"]) == 1


def test_health_endpoint(tmp_path: Path) -> None:
    with TestClient(_app_for_test(tmp_path)) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert "status" in body
        assert "stores" in body
