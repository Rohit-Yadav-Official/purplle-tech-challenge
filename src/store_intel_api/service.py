from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


@dataclass(frozen=True)
class SessionKey:
    visitor_id: str
    session_seq: int


def utc_now() -> datetime:
    return datetime.now(UTC)


def today_start_iso() -> str:
    now = utc_now()
    day_start = datetime(now.year, now.month, now.day, tzinfo=UTC)
    return day_start.isoformat()


def parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def session_key(event: Dict[str, Any]) -> SessionKey:
    seq = event.get("session_seq")
    if not isinstance(seq, int):
        md = event.get("metadata") or {}
        seq = md.get("session_seq")
    return SessionKey(visitor_id=event["visitor_id"], session_seq=int(seq or 0))


def _non_staff(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [e for e in events if not e.get("is_staff")]


def _session_sets(events: List[Dict[str, Any]]) -> Dict[str, Set[SessionKey]]:
    sessions: Dict[str, Set[SessionKey]] = {
        "entry": set(),
        "zone_visit": set(),
        "billing": set(),
    }
    for event in events:
        key = session_key(event)
        et = event["event_type"]
        if et in {"ENTRY", "REENTRY"}:
            sessions["entry"].add(key)
        if et == "ZONE_ENTER" and event.get("zone_id"):
            sessions["zone_visit"].add(key)
        if et == "BILLING_QUEUE_JOIN":
            sessions["billing"].add(key)
    return sessions


def _load_pos_transactions(pos_csv_path: Optional[str], store_id: str) -> List[datetime]:
    if not pos_csv_path:
        return []
    path = Path(pos_csv_path)
    if not path.exists():
        return []
    out: List[datetime] = []
    with path.open("r", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            if row.get("store_id") != store_id:
                continue
            ts = row.get("timestamp")
            if not ts:
                continue
            try:
                out.append(parse_iso(ts))
            except ValueError:
                continue
    out.sort()
    return out


def _billing_window_sessions(events: List[Dict[str, Any]]) -> List[Tuple[datetime, SessionKey]]:
    out: List[Tuple[datetime, SessionKey]] = []
    for event in events:
        if event["event_type"] != "BILLING_QUEUE_JOIN":
            continue
        out.append((parse_iso(event["timestamp"]), session_key(event)))
    out.sort(key=lambda item: item[0])
    return out


def _purchase_sessions(
    events: List[Dict[str, Any]], pos_csv_path: Optional[str], store_id: str
) -> Set[SessionKey]:
    txns = _load_pos_transactions(pos_csv_path, store_id)
    if not txns:
        return set()
    billing_sessions = _billing_window_sessions(events)
    converted: Set[SessionKey] = set()
    for txn_ts in txns:
        window_start = txn_ts - timedelta(minutes=5)
        for billing_ts, session in billing_sessions:
            if window_start <= billing_ts <= txn_ts:
                converted.add(session)
    return converted


def build_metrics(
    store_id: str, events: List[Dict[str, Any]], pos_csv_path: Optional[str]
) -> Dict[str, Any]:
    data = _non_staff(events)
    unique_visitors = len({e["visitor_id"] for e in data})
    converted_sessions = _purchase_sessions(data, pos_csv_path, store_id)
    all_sessions = {session_key(e) for e in data if e["event_type"] in {"ENTRY", "REENTRY"}}
    total_sessions = len(all_sessions)
    conversion_rate = (len(converted_sessions) / total_sessions) if total_sessions else 0.0

    dwell_by_zone: Dict[str, List[int]] = {}
    for event in data:
        if event["event_type"] != "ZONE_DWELL" or not event.get("zone_id"):
            continue
        dwell_by_zone.setdefault(event["zone_id"], []).append(int(event.get("dwell_ms", 0)))
    avg_dwell_sec = {
        zone: round((sum(values) / len(values)) / 1000.0, 2) for zone, values in dwell_by_zone.items()
    }

    queue_depth = 0
    for event in data:
        if event["event_type"] == "BILLING_QUEUE_JOIN":
            md = event.get("metadata") or {}
            queue_depth = int(md.get("queue_depth") or queue_depth or 1)
        elif event["event_type"] == "BILLING_QUEUE_ABANDON":
            queue_depth = max(queue_depth - 1, 0)

    joins = sum(1 for e in data if e["event_type"] == "BILLING_QUEUE_JOIN")
    abandons = sum(1 for e in data if e["event_type"] == "BILLING_QUEUE_ABANDON")
    abandonment_rate = (abandons / joins) if joins else 0.0

    return {
        "store_id": store_id,
        "unique_visitors": unique_visitors,
        "conversion_rate": round(conversion_rate, 4),
        "avg_dwell_per_zone_sec": avg_dwell_sec,
        "queue_depth": queue_depth,
        "abandonment_rate": round(abandonment_rate, 4),
    }


def build_funnel(
    store_id: str, events: List[Dict[str, Any]], pos_csv_path: Optional[str]
) -> Dict[str, Any]:
    data = _non_staff(events)
    sessions = _session_sets(data)
    purchased = _purchase_sessions(data, pos_csv_path, store_id)
    entry = sessions["entry"]
    zone = entry.intersection(sessions["zone_visit"])
    billing = zone.intersection(sessions["billing"])
    purchase = billing.intersection(purchased)

    def stage(count: int, prev: int) -> Dict[str, Any]:
        drop = ((prev - count) / prev) if prev else 0.0
        return {"count": count, "drop_off_to_next": round(drop, 4)}

    e = len(entry)
    z = len(zone)
    b = len(billing)
    p = len(purchase)
    return {
        "store_id": store_id,
        "entry": stage(e, e),
        "zone_visit": stage(z, e),
        "billing_queue": stage(b, z),
        "purchase": {"count": p, "drop_off_to_next": 0.0},
    }


def build_heatmap(store_id: str, events: List[Dict[str, Any]]) -> Dict[str, Any]:
    data = _non_staff(events)
    zone_visits: Dict[str, Set[SessionKey]] = {}
    zone_dwell: Dict[str, List[int]] = {}
    sessions = set()
    for event in data:
        key = session_key(event)
        sessions.add(key)
        zone_id = event.get("zone_id")
        if not zone_id:
            continue
        if event["event_type"] == "ZONE_ENTER":
            zone_visits.setdefault(zone_id, set()).add(key)
        if event["event_type"] == "ZONE_DWELL":
            zone_dwell.setdefault(zone_id, []).append(int(event.get("dwell_ms") or 0))
    max_freq = max((len(v) for v in zone_visits.values()), default=1)
    max_dwell = max((sum(v) / len(v) for v in zone_dwell.values() if v), default=1)
    zones = sorted(set(zone_visits) | set(zone_dwell))
    payload: Dict[str, Any] = {}
    for zone in zones:
        freq = len(zone_visits.get(zone, set()))
        avg_dwell = (sum(zone_dwell.get(zone, [])) / len(zone_dwell.get(zone, [1]))) if zone_dwell.get(zone) else 0.0
        payload[zone] = {
            "visit_frequency": freq,
            "avg_dwell_sec": round(avg_dwell / 1000.0, 2),
            "frequency_norm": round((100.0 * freq / max_freq) if max_freq else 0.0, 2),
            "dwell_norm": round((100.0 * avg_dwell / max_dwell) if max_dwell else 0.0, 2),
        }
    return {
        "store_id": store_id,
        "data_confidence": len(sessions) >= 20,
        "zones": payload,
    }


def build_anomalies(
    store_id: str, events: List[Dict[str, Any]], pos_csv_path: Optional[str]
) -> Dict[str, Any]:
    data = _non_staff(events)
    anomalies: List[Dict[str, Any]] = []

    # Queue spike based on rolling queue depths from metadata.
    depths: List[int] = []
    for event in data:
        if event["event_type"] == "BILLING_QUEUE_JOIN":
            md = event.get("metadata") or {}
            depths.append(int(md.get("queue_depth") or (depths[-1] + 1 if depths else 1)))
    if depths:
        mean = sum(depths[:-1]) / max(len(depths) - 1, 1)
        latest = depths[-1]
        if latest >= mean + 3:
            anomalies.append(
                {
                    "type": "QUEUE_SPIKE",
                    "severity": "WARN" if latest < mean + 5 else "CRITICAL",
                    "suggested_action": "Open additional billing counter.",
                }
            )

    metrics = build_metrics(store_id, data, pos_csv_path)
    if metrics["conversion_rate"] < 0.05 and metrics["unique_visitors"] >= 10:
        anomalies.append(
            {
                "type": "CONVERSION_DROP",
                "severity": "WARN",
                "suggested_action": "Investigate product availability and checkout flow.",
            }
        )

    cutoff = utc_now() - timedelta(minutes=30)
    recent_zone_enter = {
        e.get("zone_id")
        for e in data
        if e["event_type"] == "ZONE_ENTER" and e.get("zone_id") and parse_iso(e["timestamp"]) >= cutoff
    }
    known_zones = {e.get("zone_id") for e in data if e.get("zone_id")}
    for zone in sorted(z for z in known_zones if z and z not in recent_zone_enter):
        anomalies.append(
            {
                "type": "DEAD_ZONE",
                "severity": "INFO",
                "zone_id": zone,
                "suggested_action": "Check zone merchandising or camera coverage.",
            }
        )

    return {"store_id": store_id, "anomalies": anomalies}

