from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .models import EventIn


def connect(db_path: str) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            store_id TEXT NOT NULL,
            camera_id TEXT NOT NULL,
            visitor_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            zone_id TEXT,
            dwell_ms INTEGER NOT NULL DEFAULT 0,
            is_staff INTEGER NOT NULL DEFAULT 0,
            confidence REAL NOT NULL DEFAULT 0,
            session_seq INTEGER,
            metadata_json TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_events_store_timestamp
        ON events(store_id, timestamp)
        """
    )
    conn.commit()


def insert_events(conn: sqlite3.Connection, events: Iterable[EventIn]) -> Tuple[int, int]:
    accepted = 0
    duplicate = 0
    query = (
        "INSERT OR IGNORE INTO events("
        "event_id,store_id,camera_id,visitor_id,event_type,timestamp,zone_id,"
        "dwell_ms,is_staff,confidence,session_seq,metadata_json"
        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"
    )
    cur = conn.cursor()
    for event in events:
        metadata = event.metadata or {}
        session_seq = metadata.get("session_seq")
        cur.execute(
            query,
            (
                event.event_id,
                event.store_id,
                event.camera_id,
                event.visitor_id,
                event.event_type.value,
                event.timestamp.isoformat(),
                event.zone_id,
                int(event.dwell_ms),
                1 if event.is_staff else 0,
                float(event.confidence),
                int(session_seq) if isinstance(session_seq, int) else None,
                json.dumps(metadata, separators=(",", ":")),
            ),
        )
        if cur.rowcount == 1:
            accepted += 1
        else:
            duplicate += 1
    conn.commit()
    return accepted, duplicate


def fetch_store_events(
    conn: sqlite3.Connection, store_id: str, start_ts: str
) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT event_id,store_id,camera_id,visitor_id,event_type,timestamp,zone_id,
               dwell_ms,is_staff,confidence,session_seq,metadata_json
        FROM events
        WHERE store_id = ? AND timestamp >= ?
        ORDER BY timestamp ASC
        """,
        (store_id, start_ts),
    ).fetchall()
    events: List[Dict[str, Any]] = []
    for row in rows:
        metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
        events.append(
            {
                "event_id": row["event_id"],
                "store_id": row["store_id"],
                "camera_id": row["camera_id"],
                "visitor_id": row["visitor_id"],
                "event_type": row["event_type"],
                "timestamp": row["timestamp"],
                "zone_id": row["zone_id"],
                "dwell_ms": row["dwell_ms"],
                "is_staff": bool(row["is_staff"]),
                "confidence": row["confidence"],
                "session_seq": row["session_seq"],
                "metadata": metadata,
            }
        )
    return events


def last_event_by_store(conn: sqlite3.Connection) -> List[Tuple[str, Optional[str]]]:
    rows = conn.execute(
        """
        SELECT store_id, MAX(timestamp) AS last_event_ts
        FROM events
        GROUP BY store_id
        ORDER BY store_id
        """
    ).fetchall()
    return [(row["store_id"], row["last_event_ts"]) for row in rows]

