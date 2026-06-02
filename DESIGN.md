# DESIGN.md

## Architecture Overview

This submission is designed as an end-to-end retail intelligence pipeline with two primary runtime surfaces: a detection/event producer and an analytics API consumer. The system starts from raw CCTV footage and transforms frame-level detections into structured events that can be queried by store operations and business teams. The implementation is intentionally modular so that each stage can evolve independently without breaking the contract between stages.

The Step 1 component (`retail_store_intel`) performs person detection, tracking, optional line crossing, optional zone handling, and session event emission. It uses YOLO for human detection and tracker integration to produce per-frame tracks, then applies business logic (session and event state transitions) on top of those tracks. The key output is schema-conformant events with `event_type`, `visitor_id`, timestamp, and metadata fields. Events can be emitted to local JSONL files and/or streamed to an HTTP ingest endpoint.

The Step 2 component (`store_intel_api`) provides the operational query layer. It accepts incoming event batches, validates each record, performs idempotent storage in SQLite keyed by `event_id`, and exposes required intelligence endpoints (`metrics`, `funnel`, `heatmap`, `anomalies`, `health`). This layer is optimized for simplicity and deterministic behavior over architectural complexity. The API uses FastAPI and has an explicit lifespan-managed database connection. On database errors, it returns a structured HTTP 503 response to preserve production-safe behavior.

## Data Flow

1. CCTV video file is fed to the detection runner.
2. YOLO + tracking produce person tracks per frame.
3. Session logic turns track transitions into business events.
4. Events are written to `events.jsonl` and posted to `/events/ingest`.
5. API validates + deduplicates and stores events in SQLite.
6. Query endpoints compute store intelligence in near real time from stored events.

This event-first pattern keeps the pipeline extensible. Any future detector, multi-camera fusion engine, or stream processor only needs to respect the event contract. The analytics API remains stable regardless of detection internals.

## Persistence and Idempotency

SQLite was selected for this iteration because it is zero-ops, deterministic, and sufficient for local evaluation and challenge constraints. The ingest table enforces uniqueness through `event_id` as primary key. The ingest endpoint uses insert-or-ignore semantics to guarantee idempotency for retries and duplicate submissions. Partial success is supported by validating each event individually: malformed records are reported while valid records are ingested.

## Analytics Logic

The metrics endpoint calculates unique visitors, conversion proxy, queue depth, abandonment rate, and dwell summaries by zone. The funnel endpoint computes stage transitions using session-level keys (`visitor_id` + `session_seq`), which prevents raw-event overcounting. Heatmap output normalizes frequency and dwell metrics to rendering-friendly scales and emits a confidence flag for sparse data windows. Anomaly output is intentionally rule-based (queue spike, conversion degradation, dead-zone detection) to keep behavior interpretable and easy to test.

## Reliability and Operability

The service includes structured per-request logging with trace metadata, endpoint, latency, status code, and event count when relevant. Health reporting returns per-store last event timestamps with stale-feed detection. A `docker-compose.yml` + `Dockerfile` are included for reproducible startup. Local automation (`run_all.sh`) can process all five camera files sequentially and stream outputs into the API.

## AI-Assisted Decisions

1. **Boundary between Step 1 and Step 2**: AI-assisted exploration suggested preserving an event contract and implementing analytics independently from detector internals. I agreed, because this separation lowers coupling and enables easier testability.
2. **Ingest behavior under malformed batches**: AI suggested per-event validation with partial success semantics. I adopted this to match challenge requirements and improve resilience under noisy upstream feeds.
3. **Anomaly strategy**: AI suggested a rule-based baseline first (instead of complex ML). I kept this decision because interpretability and correctness under test are more valuable than model complexity at this stage.

In each case, AI outputs were treated as design input, not final truth. The final implementation choices were constrained by runtime simplicity, reproducibility, and rubric alignment.
