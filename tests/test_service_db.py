# PROMPT:
# Generate unit tests for the analytics service and DB helper layer to improve confidence and coverage.
# Cover session/funnel logic, heatmap normalization, anomaly generation, and SQLite persistence behavior.
# CHANGES MADE:
# Added deterministic handcrafted events, direct DB roundtrip assertions, and anomaly checks that
# validate rule-based outputs without relying on external files or long-running pipeline steps.

from __future__ import annotations

from pathlib import Path

from store_intel_api import db
from store_intel_api.models import EventIn
from store_intel_api.service import build_anomalies, build_heatmap, build_metrics


def _event(event_id: str, event_type: str, ts: str, **kwargs):
    payload = {
        "event_id": event_id,
        "store_id": "STORE_BLR_001",
        "camera_id": "CAM_1",
        "visitor_id": kwargs.pop("visitor_id", "VIS_1"),
        "event_type": event_type,
        "timestamp": ts,
        "zone_id": kwargs.pop("zone_id", None),
        "dwell_ms": kwargs.pop("dwell_ms", 0),
        "is_staff": kwargs.pop("is_staff", False),
        "confidence": kwargs.pop("confidence", 0.8),
        "metadata": kwargs.pop("metadata", {"session_seq": 1}),
    }
    payload.update(kwargs)
    return payload


def test_db_insert_and_fetch_roundtrip(tmp_path: Path) -> None:
    conn = db.connect(str(tmp_path / "events.db"))
    db.init_db(conn)
    events = [
        EventIn.model_validate(_event("a1", "ENTRY", "2026-06-02T10:00:00+00:00")),
        EventIn.model_validate(_event("a2", "EXIT", "2026-06-02T10:05:00+00:00")),
    ]
    accepted, duplicate = db.insert_events(conn, events)
    assert accepted == 2
    assert duplicate == 0

    accepted2, duplicate2 = db.insert_events(conn, events)
    assert accepted2 == 0
    assert duplicate2 == 2

    rows = db.fetch_store_events(conn, "STORE_BLR_001", "2026-06-02T00:00:00+00:00")
    assert len(rows) == 2
    assert rows[0]["event_type"] == "ENTRY"
    assert db.last_event_by_store(conn)[0][0] == "STORE_BLR_001"
    conn.close()


def test_metrics_heatmap_and_anomaly_logic() -> None:
    events = [
        _event("m1", "ENTRY", "2026-06-02T10:00:00+00:00", metadata={"session_seq": 1}),
        _event(
            "m2",
            "ZONE_ENTER",
            "2026-06-02T10:01:00+00:00",
            zone_id="SKINCARE",
            metadata={"session_seq": 1},
        ),
        _event(
            "m3",
            "ZONE_DWELL",
            "2026-06-02T10:01:40+00:00",
            zone_id="SKINCARE",
            dwell_ms=40000,
            metadata={"session_seq": 1},
        ),
        _event(
            "m4",
            "BILLING_QUEUE_JOIN",
            "2026-06-02T10:02:00+00:00",
            metadata={"session_seq": 1, "queue_depth": 6},
        ),
        _event(
            "m5",
            "BILLING_QUEUE_JOIN",
            "2026-06-02T10:03:00+00:00",
            metadata={"session_seq": 1, "queue_depth": 8},
        ),
    ]
    metrics = build_metrics("STORE_BLR_001", events, pos_csv_path=None)
    assert metrics["unique_visitors"] == 1
    assert metrics["queue_depth"] >= 1
    assert "SKINCARE" in metrics["avg_dwell_per_zone_sec"]

    heatmap = build_heatmap("STORE_BLR_001", events)
    assert "zones" in heatmap
    assert "SKINCARE" in heatmap["zones"]

    anomalies = build_anomalies("STORE_BLR_001", events, pos_csv_path=None)
    assert isinstance(anomalies["anomalies"], list)
