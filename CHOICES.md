# CHOICES.md

## 1) Detection Model Choice

### Options considered

- YOLOv8 / YOLO11 family with integrated tracking support.
- RT-DETR style detector for potentially higher accuracy in some conditions.
- Lightweight classical CV fallback only (no deep detector).

### What AI suggested

AI guidance consistently recommended starting with YOLO because the challenge is not only about absolute detector precision; it is about producing robust, structured events end-to-end under time and deployment constraints. It also flagged that tracker + session quality can dominate business metric quality even when detector quality differences are modest.

### Final choice and rationale

I chose the YOLO-based path already present in this codebase and retained its integration. This was the best trade-off for:

- Practical runtime speed with available tooling.
- Easy integration with track IDs and frame streaming.
- Stable developer ergonomics for calibration and iteration.

I did not switch to RT-DETR in this iteration because that would add tuning and deployment complexity while risking integration delays in downstream event logic and API completion. For this challenge submission, end-to-end reliability and schema-consistent output are more important than marginal detector benchmarking gains.

---

## 2) Event Schema Design Rationale

### Options considered

- Rich, nested event payload with many optional fields and camera-specific custom structures.
- Minimal normalized event schema with extensible `metadata`.
- Separate schemas per event type.

### What AI suggested

AI suggested keeping a stable core schema with strict required fields and a flexible `metadata` object for optional fields. It specifically recommended avoiding per-type schema fragmentation because analytics endpoints become harder to maintain and validate.

### Final choice and rationale

I kept a normalized schema centered on:

- Identity keys (`event_id`, `visitor_id`, `store_id`, `camera_id`)
- Temporal + type keys (`timestamp`, `event_type`)
- Zone and behavioral fields (`zone_id`, `dwell_ms`, `is_staff`, `confidence`)
- Optional extension map (`metadata`)

This structure supports challenge endpoints while keeping ingestion logic simple. Idempotency is trivial with `event_id` primary key. Aggregations for metrics/funnel/heatmap are easier to compute because the same table shape is used for all events. Where event-type-specific details are needed (`queue_depth`, `session_seq`, `sku_zone`), they stay in `metadata` without forcing table migrations.

---

## 3) API Architecture Choice

### Options considered

- FastAPI + SQLite in-process service.
- FastAPI + PostgreSQL service with additional migration tooling.
- Node.js service with a separate analytics worker.

### What AI suggested

AI recommended a FastAPI service with straightforward persistence first, then emphasizing correctness, idempotency, and testability over distributed complexity. It also suggested implementing partial ingest success and structured 503 responses early to satisfy reliability requirements.

### Final choice and rationale

I chose FastAPI + SQLite for this challenge submission because:

- It satisfies the acceptance gate quickly and reproducibly.
- It enables deterministic tests without external infra.
- It is enough for single-node challenge volume and local demo.

I implemented:

- `POST /events/ingest` with per-event validation and duplicate-safe inserts.
- Query endpoints for all requested analytics surfaces.
- Health endpoint with stale-feed semantics.
- Structured logging middleware with trace and latency fields.

I intentionally deferred heavier architecture choices (separate streaming bus, materialized aggregates, distributed workers) because they would increase complexity without improving rubric-aligned correctness in this scope. If this moved to production, the next upgrade would be replacing SQLite with Postgres and introducing incremental aggregates for high-throughput stores.
