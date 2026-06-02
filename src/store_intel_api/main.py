from __future__ import annotations

import os
import sqlite3
import time
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from . import db
from .models import EventIn, HealthResponse, HealthStore, IngestResponse
from .service import (
    build_anomalies,
    build_funnel,
    build_heatmap,
    build_metrics,
    parse_iso,
    today_start_iso,
)

DB_PATH = os.getenv("STORE_INTEL_DB_PATH", "data/store_intel.db")
POS_CSV_PATH = os.getenv("POS_TRANSACTIONS_CSV")


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = db.connect(DB_PATH)
    db.init_db(conn)
    app.state.db = conn
    try:
        yield
    finally:
        conn.close()


app = FastAPI(title="Store Intelligence API", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def request_logging(request: Request, call_next):
    trace_id = request.headers.get("x-trace-id") or str(uuid.uuid4())
    started = time.perf_counter()
    response = await call_next(request)
    latency_ms = int((time.perf_counter() - started) * 1000)
    response.headers["x-trace-id"] = trace_id
    store_id = request.path_params.get("store_id", "-")
    event_count = request.state.__dict__.get("event_count", "-")
    print(
        {
            "trace_id": trace_id,
            "store_id": store_id,
            "endpoint": request.url.path,
            "latency_ms": latency_ms,
            "event_count": event_count,
            "status_code": response.status_code,
        }
    )
    return response


@app.exception_handler(sqlite3.Error)
async def sqlite_error_handler(_request: Request, _exc: sqlite3.Error):
    return JSONResponse(
        status_code=503,
        content={"error": "database unavailable"},
    )


@app.post("/events/ingest", response_model=IngestResponse)
def ingest_events(events: List[Dict[str, Any]], request: Request):
    valid: List[EventIn] = []
    errors: List[Dict[str, Any]] = []
    for idx, payload in enumerate(events):
        try:
            valid.append(EventIn.model_validate(payload))
        except Exception as exc:
            errors.append({"index": idx, "error": str(exc)})
    request.state.event_count = len(events)
    accepted, duplicate = db.insert_events(request.app.state.db, valid)
    return IngestResponse(
        accepted=accepted,
        duplicate=duplicate,
        failed=len(errors),
        errors=errors,
    )


@app.get("/stores/{store_id}/metrics")
def get_metrics(store_id: str):
    events = db.fetch_store_events(app.state.db, store_id, today_start_iso())
    return build_metrics(store_id, events, POS_CSV_PATH)


@app.get("/stores/{store_id}/funnel")
def get_funnel(store_id: str):
    events = db.fetch_store_events(app.state.db, store_id, today_start_iso())
    return build_funnel(store_id, events, POS_CSV_PATH)


@app.get("/stores/{store_id}/heatmap")
def get_heatmap(store_id: str):
    events = db.fetch_store_events(app.state.db, store_id, today_start_iso())
    return build_heatmap(store_id, events)


@app.get("/stores/{store_id}/anomalies")
def get_anomalies(store_id: str):
    events = db.fetch_store_events(app.state.db, store_id, today_start_iso())
    return build_anomalies(store_id, events, POS_CSV_PATH)


@app.get("/health", response_model=HealthResponse)
def health():
    now = datetime.now(UTC)
    stores = []
    for store_id, ts in db.last_event_by_store(app.state.db):
        last_event_ts = parse_iso(ts) if ts else None
        stale = True
        if last_event_ts is not None:
            stale = now - last_event_ts > timedelta(minutes=10)
        stores.append(HealthStore(store_id=store_id, last_event_ts=last_event_ts, stale_feed=stale))
    status = "ok" if all(not s.stale_feed for s in stores) else "degraded"
    return HealthResponse(status=status, stores=stores)

