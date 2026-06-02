## Plan: Part A Tracking & Events

Build a clean-architecture detection pipeline using Ultralytics YOLOv8 + ByteTrack for person tracking, OSNet-style Re-ID from ReID.pb for stable `visitor_id`, an OpenCV line-calibration tool for entry/exit, and a schema-compliant event generator that outputs to JSONL and HTTP.

**Steps**
1. Phase 1 - Contracts and configuration: define domain models (`Detection`, `Track`, `Visitor`, `Event`) and `EventType` from the schema; define configuration models for detector/tracker thresholds, device selection, camera/store identifiers, and entry/exit line definitions; declare interfaces for detector, tracker, re-id, line-crossing, and event sinks. 
2. Phase 2 - Detection + tracking adapters: implement YOLOv8 wrapper (Ultralytics, `classes=[0]`, configurable confidence/IoU) and ByteTrack integration (Ultralytics tracker config), with consistent track IDs and frame timestamps; add structured logging and metrics. *Depends on step 1; parallel with step 3.*
3. Phase 3 - Line calibration + crossing detection: build a small OpenCV tool to click two points per line per camera and persist to config; implement `LineCrossingDetector` using track center history and side-of-line checks to emit `ENTRY`/`EXIT`/`REENTRY` with direction mapping and debounce. *Depends on step 1; parallel with step 2.*
4. Phase 4 - Re-ID and sessionization: load ReID.pb, extract embeddings per track, maintain a gallery keyed by `visitor_id` with cosine-similarity matching and TTL; implement session state to map `track_id -> visitor_id`, handle re-entry windows, and persist per-track state. *Depends on step 2.*
5. Phase 5 - Event generation: build the event state machine to emit schema-compliant `Event` objects with ISO-8601 UTC timestamps and required fields; set `zone_id=null` and `dwell_ms=0` for entry/exit until zone logic is added; keep hooks for zone events without changing interfaces. *Depends on steps 3-4.*
6. Phase 6 - Event sinks + CLI: implement JSONL writer and HTTP POST sink with batching, retries, and idempotent `event_id`, running both sinks concurrently; add a CLI runner for video files/streams with graceful shutdown and GPU/CPU fallback. *Depends on step 5.*
7. Phase 7 - Verification harness: add tests for line crossing directionality, schema validation for emitted events, and a short end-to-end dry run on a sample clip with both sinks enabled. *Depends on steps 1-6.*

**Relevant files**
- [goal/deep-research-report.md](goal/deep-research-report.md) - canonical event schema and event types.
- [checkpoints/ReID.pb](checkpoints/ReID.pb) - Re-ID model checkpoint to integrate.

**Verification**
1. Run the CLI on a short clip with `--device cuda` and confirm real-time FPS is acceptable on the 4060.
2. Validate emitted events against the schema (field presence, types, `event_type` enum, ISO-8601 timestamps).
3. Confirm entry/exit directionality by replaying a clip with known crossings and checking emitted `ENTRY`/`EXIT` counts.
4. Enable both sinks and verify JSONL output matches POSTed events (same `event_id`, no duplicates).

**Decisions**
- Detector/tracker: Ultralytics YOLOv8 + ByteTrack.
- Output: JSONL and HTTP POST in parallel.
- Schema: use the event fields/types from the spec.
- Entry/exit: provide a small calibration tool for per-camera line definitions.
- Re-ID: integrate ReID.pb and maintain a gallery for `visitor_id` stability.
- Runtime: dev GPU is NVIDIA 4060 laptop; design for stronger production GPUs.

**Further Considerations**
1. If ReID.pb input/output signatures are unclear, fall back to a known OSNet implementation and document the swap.
