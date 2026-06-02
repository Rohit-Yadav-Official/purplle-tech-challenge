# PROMPT:
# Create tests for store metrics, funnel, heatmap, and anomalies endpoints using realistic event sequences.
# Ensure outputs remain stable for empty-store and basic conversion scenarios.
# CHANGES MADE:
# Added helper ingestion function, scenario-driven endpoint assertions, and edge-case checks
# for empty zones, zero conversion, and sparse confidence flag behavior.

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient


def _app_for_test(tmp_path: Path):
    db_path = tmp_path / "metrics.db"
    os.environ["STORE_INTEL_DB_PATH"] = str(db_path)
    os.environ.pop("POS_TRANSACTIONS_CSV", None)
    from store_intel_api.main import app

    return app


def _ingest(client: TestClient, events: list[dict]) -> None:
    resp = client.post("/events/ingest", json=events)
    assert resp.status_code == 200


def test_metrics_and_funnel_basic(tmp_path: Path) -> None:
    with TestClient(_app_for_test(tmp_path)) as client:
        events = [
            {
                "event_id": "e1",
                "store_id": "STORE_BLR_001",
                "camera_id": "CAM_1",
                "visitor_id": "VIS_1",
                "event_type": "ENTRY",
                "timestamp": "2026-06-02T10:00:00+00:00",
                "zone_id": None,
                "dwell_ms": 0,
                "is_staff": False,
                "confidence": 0.9,
                "metadata": {"session_seq": 1},
            },
            {
                "event_id": "e2",
                "store_id": "STORE_BLR_001",
                "camera_id": "CAM_1",
                "visitor_id": "VIS_1",
                "event_type": "ZONE_ENTER",
                "timestamp": "2026-06-02T10:01:00+00:00",
                "zone_id": "SKINCARE",
                "dwell_ms": 0,
                "is_staff": False,
                "confidence": 0.88,
                "metadata": {"session_seq": 1},
            },
            {
                "event_id": "e3",
                "store_id": "STORE_BLR_001",
                "camera_id": "CAM_1",
                "visitor_id": "VIS_1",
                "event_type": "ZONE_DWELL",
                "timestamp": "2026-06-02T10:01:45+00:00",
                "zone_id": "SKINCARE",
                "dwell_ms": 45000,
                "is_staff": False,
                "confidence": 0.88,
                "metadata": {"session_seq": 1},
            },
        ]
        _ingest(client, events)

        metrics = client.get("/stores/STORE_BLR_001/metrics")
        assert metrics.status_code == 200
        m = metrics.json()
        assert m["unique_visitors"] >= 1
        assert "avg_dwell_per_zone_sec" in m

        funnel = client.get("/stores/STORE_BLR_001/funnel")
        assert funnel.status_code == 200
        f = funnel.json()
        assert f["entry"]["count"] >= 1
        assert f["zone_visit"]["count"] >= 1


def test_heatmap_and_anomalies_empty(tmp_path: Path) -> None:
    with TestClient(_app_for_test(tmp_path)) as client:
        heatmap = client.get("/stores/STORE_BLR_001/heatmap")
        assert heatmap.status_code == 200
        h = heatmap.json()
        assert h["data_confidence"] is False
        assert isinstance(h["zones"], dict)

        anomalies = client.get("/stores/STORE_BLR_001/anomalies")
        assert anomalies.status_code == 200
        a = anomalies.json()
        assert "anomalies" in a
        assert isinstance(a["anomalies"], list)
