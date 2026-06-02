# Retail Store Intelligence Pipeline Design

We propose an end-to-end video analytics pipeline that ingests raw CCTV clips from stores and produces real-time store metrics (visitor count, conversion, dwell times, queue analysis, anomalies, etc.). The solution consists of: (1) a **Detection Layer** that identifies and tracks people in the videos, emitting structured “events”; (2) an **Event Stream** that transports these events into a processing pipeline; (3) an **Analytics API** that ingests events, computes metrics and funnels, detects anomalies, and exposes query endpoints; and (4) a **Live Dashboard** for real-time visualization. Each stage is containerized for deployment. Our design decisions emphasize high accuracy for the key business metric (conversion rate) while handling edge cases (groups, staff, occlusion, re-entry) gracefully. 

## Data Inventory & Schema Preparation

- **Inputs:** We receive raw CCTV clips (1080p@15fps) for 5 stores (3 camera angles per store, 1 hour total per store), plus auxiliary files: 
  - `store_layout.json`: Defines each store’s zones (names, camera coverage, operating hours).  
  - `pos_transactions.csv`: Timestamped sales records (store_id, transaction_id, timestamp, amount). No customer ID, so we correlate by time-window.  
  - `sample_events.jsonl`: Example JSON lines of the expected output schema (200 events) for validation.  
  - `assertions.py`: Contains sample tests for our API.  

  We will parse **store_layout.json** to map each camera’s view to named zones.  The POS data lets us link detected visitor sessions to transactions (for conversion).  The `sample_events.jsonl` shows the required **event schema** (fields like `visitor_id`, `event_type`, `zone_id`, etc.), which guides our schema design (see next section).  We will use these files to validate our pipeline outputs and ensure **schema compliance**.

- **Event Schema (from spec):** Each event is a JSON object with fields:  
  - `event_id`: uuid (unique ID).  
  - `store_id`, `camera_id`.  
  - `visitor_id`: persistent ID for that visit session (Re-ID token).  
  - `event_type`: one of ENTRY, EXIT, ZONE_ENTER, ZONE_EXIT, ZONE_DWELL (>=30s), BILLING_QUEUE_JOIN, BILLING_QUEUE_ABANDON, REENTRY.  
  - `timestamp` (ISO-8601 UTC).  
  - `zone_id`: e.g. “SKINCARE” (null for ENTRY/EXIT events).  
  - `dwell_ms`: time spent in zone (0 for instantaneous events).  
  - `is_staff`: Boolean flag.  
  - `confidence`: detection confidence score.  
  - `metadata`: nested fields like `queue_depth`, `sku_zone`, `session_seq`, etc.  

  For example, an ENTRY event begins a new session (new `visitor_id`) when a person crosses an entry threshold.  We will validate our detection output against this schema (sample_events.jsonl) to ensure field names/types match exactly.

## Stage 1 – Detection & Tracking Pipeline

We need to process raw video frames to detect people, classify staff vs customers, assign consistent visitor IDs, and determine zone transitions. Key tasks: **person detection**, **multi-object tracking (MOT)**, **staff filtering**, **zone classification**, **dwell/queue logic**, and **sessionization** (assigning visitor_id).

- **Person Detection:** We will use a real-time object detector (e.g. a YOLO-based model) fine-tuned for human detection. YOLO (“You Only Look Once”) is widely used for fast, accurate detection in video【4†L60-L64】. For example, YOLOv8 (Ultralytics) is easy to train/deploy and supports high FPS detection. YOLO achieves a good speed-accuracy tradeoff by running a single forward pass per frame【4†L60-L64】.  However, recent work (RT-DETR) shows transformer detectors can outperform YOLO in both speed and accuracy: e.g. RT-DETR-R50 achieves ~108 FPS and ~53% mAP on COCO, beating previous YOLO models【15†L64-L68】. We will start with a pretrained YOLO (v8) model for people detection and explore RT-DETRv2 if needed.  

- **Tracking & Re-ID:** Each detected person must be tracked across frames and cameras to assign a consistent `visitor_id`. We will use a MOT tracker such as DeepSORT or ByteTrack. DeepSORT augments a Kalman-filter tracker with appearance embeddings to reduce ID switches【4†L72-L80】. ByteTrack (an ECCV2022 method) is a simpler one-shot tracking by associating nearly all detection boxes (including low-confidence ones) across frames. ByteTrack has been shown to **outperform** SORT/DeepSORT in accuracy (higher MOTA) and speed (e.g. 171 FPS on highway video)【6†L91-L98】. Its key idea is to retain even low-confidence detections (often occluded people) for a secondary matching stage, improving consistency【13†L265-L273】. We will evaluate both: start with DeepSORT (easy integration) and consider ByteTrack for better occlusion handling and speed (especially since our clips have crowd and partial occlusion).  

- **Handling Edge Cases:**  
  - *Group Entry:* If multiple people enter together, detectors like YOLO will produce separate boxes for each (YOLO is per-object). We must ensure the tracker emits one ENTRY per person, not one for the group. DeepSORT/ByteTrack naturally assigns distinct IDs as long as boxes are separate.  
  - *Staff vs Customer:* We will identify staff (uniformed store employees) to exclude them. Possible approaches: a small classifier on person crops (e.g. detect specific uniform color/logo), or a heuristic (staff often appear in multiple zones and have different clothing). For example, a VLM or fine-tuned ResNet could classify “staff vs customer” from detection crops. This `is_staff` flag is part of each event. Staff-detected events will be marked `is_staff=true` and later filtered from visitor analytics.  
  - *Re-entry:* If a person exits (EXIT event) and then re-enters shortly after, the tracker’s re-ID should ideally recognize them as the same visitor (emit REENTRY instead of new ENTRY). Strong appearance-based tracking (DeepSORT/ByteTrack with re-ID features) helps here.  
  - *Camera Overlap:* The floor camera overlaps the entry camera’s FOV. To avoid double-counting, we will merge tracks across cameras. For instance, if a person appears in the entry camera and then soon in the adjacent floor camera, we use a cross-camera ID-matching (matching by appearance and timing) to keep `visitor_id` consistent.  
  - *Occlusion and Crowds:* We will output all detections with a confidence score (do **not** threshold out low-confidence unless extremely low). This way, even poorly-detected occluded people produce an event. ByteTrack specifically helps by preserving low-confidence detections for tracking.  

- **Zone Classification & Events:** Using `store_layout.json`, we know each zone’s definition per store and which camera covers it. We will map each bounding box to zones by checking the box’s position relative to zone polygons (in the camera’s view). On each frame, if a track enters or leaves a zone polygon, we emit ZONE_ENTER/ZONE_EXIT. If a track stays continuously in a zone for ≥30s, we emit a ZONE_DWELL event (and then again every 30s). When a track crosses the store entry threshold (inbound direction) we emit ENTRY (starting a new session); when it crosses out (outbound) we emit EXIT (ending session). If a person joins the billing area while a queue exists, emit BILLING_QUEUE_JOIN with `queue_depth`. If they leave billing before a POS follows, emit BILLING_QUEUE_ABANDON. All events follow the schema. (For example, using the sample_events.jsonl, we’ll ensure our fields and types match exactly). 

## Stage 2 – Event Stream & Schema

Once events are generated by the detection pipeline, we stream them into our backend. We will design a schema and pipeline as follows:

- **Event Streaming:** The detection program will batch events (e.g. in JSONL format) and publish them to our ingest pipeline. For scalability and decoupling, we could use a message broker (like Kafka or AWS Kinesis) with topics partitioned by store ID. This allows real-time streaming and buffering. The events are JSON objects matching our schema. We must ensure **idempotency**: each `event_id` is unique, and repeated sends of the same event (due to retries) should not create duplicates. (Ingest can track event_ids or use Kafka’s exactly-once features.) The schema includes all fields needed for Stage 3 queries (visitor_id, event_type, zone_id, timestamps, etc.). In practice, our pipeline may simply write the events to an events database or log them as they arrive, since our backend can handle batches up to 500 events.  

- **Schema Support for Analytics:** We choose JSON/NDJSON for flexibility. The schema must support queries: e.g., zone visit counts, dwell times, queue events, linking to POS. This means including fields like `zone_id` (to group by zone), `timestamp` (for time windows), and metadata (`queue_depth`, `session_seq`). We also include `store_id` in every event so we can filter by store. The provided `sample_events.jsonl` confirms our schema. We validate our emitted events against this schema (e.g. with a JSON schema validator) before sending.  

- **Transport and Ingestion:** We implement a `/events/ingest` REST endpoint in Stage 3 to receive events (batches ≤500). Events might be sent via HTTP POST from our detector, or consumed from Kafka and posted in micro-batches. We log each ingestion request with a unique `trace_id`, `store_id`, `endpoint`, `latency`, `event_count`, etc. This fulfills the structured-logging requirement.

## Stage 3 – Intelligence API & Real-Time Metrics

We build a REST API (e.g. with FastAPI) that ingests events into a database and computes analytics on the fly. All data and computation are **real-time** (no day-old caches). Key components:

### Ingestion (/events/ingest)

- **Endpoint:** `POST /events/ingest` accepts a JSON array of events.  
- **Validation:** For each event, validate JSON schema (correct fields, types). Malformed events are reported in a partial failure response (with error details), but well-formed events are still ingested.  
- **Deduplication:** We store events in a database table keyed by `event_id`. If an event with the same `event_id` already exists, we ignore duplicates (idempotency).  
- **Storage:** Events are stored in a database (e.g. PostgreSQL or SQLite) table with columns matching schema fields. We index by store_id and timestamp for querying efficiency. Staff events are stored too, but later filtered from metrics.  

### Metrics Endpoint

`GET /stores/{store_id}/metrics` returns key live metrics for today (since midnight):  
- **Unique Visitors:** Count of distinct `visitor_id` for events in this store, excluding `is_staff=true`. (If no events, return 0.)  
- **Conversion Rate:** For the store today, count visitors who made a purchase divided by total visitors【18†L145-L149】. We correlate with POS data: for each transaction in `pos_transactions.csv`, we see if any visitor had an event in the billing zone within the 5 minutes before the transaction timestamp. Each such visitor counts as converted. If a visitor matches multiple transactions, count once per visit. Then `conversion_rate = converted_visitors / total_visitors`. (If there are zero transactions or zero visitors, conversion rate is 0 or undefined – we handle divisions by zero by returning 0%.)  
- **Avg Dwell Per Zone:** Using ZONE_DWELL events (or computing from ENTRY/EXIT timestamps), compute the average dwell time (in seconds) for visitors in each zone. We return a mapping zone→avg_dwell_sec.  
- **Queue Depth:** The current billing queue depth (last observed). We track the latest `queue_depth` from BILLING_QUEUE_JOIN events. If no current queue, 0.  
- **Abandonment Rate:** From all sessions entering billing queue, count how many left without purchase (`BILLING_QUEUE_ABANDON` occurred) divided by total entries (BILLING_QUEUE_JOIN count).  

All metrics exclude staff (`is_staff=true` events), and are recalculated with each new event. This follows real-time analytics best practices: we *stream* events into DB and recompute (or update aggregates) on the fly, rather than using stale batch results【35†L568-L572】. Logging includes store_id, endpoint name, latency, and status code.

### Funnel Endpoint

`GET /stores/{store_id}/funnel` computes the **conversion funnel**: three stages – (1) Entry, (2) Zone Visit, (3) Billing Queue, (4) Purchase. Using sessions as units:

1. **Entries:** number of unique visitor sessions that had an ENTRY event.  
2. **Zone Visits:** number of those visitors who then entered *any* non-entry zone (i.e., had at least one ZONE_ENTER after ENTRY).  
3. **Billing Queue:** number of those visitors who entered billing zone (BILLING_QUEUE_JOIN).  
4. **Purchase:** number who converted (as defined above).  

For each stage, we report the count and the drop-off percentage to the next stage. Drop-off% = (prev_count - current_count) / prev_count. The funnel accounts for re-entries by treating each entry→exit as one session; if the same person returns (REENTRY), we count a new session. The funnel logic ensures sessions are not double-counted. This aligns with standard retail funnel analysis (e.g. entry→browse→checkout→purchase).  

### Heatmap Endpoint

`GET /stores/{store_id}/heatmap` returns heatmap data for zones: for each zone we compute **visit frequency** and **avg dwell**, then normalize them to a 0–100 scale for visualization. For example, frequency_norm = 100×(visitors_in_zone / max_zone_visitors), likewise for dwell. We include a `data_confidence` flag: if fewer than 20 sessions in the chosen time window, set `data_confidence=false` (warning the UI of sparse data). Zone analytics (dwell time, heatmaps) are known to help optimize layout and product placement【21†L164-L172】, so this endpoint supports store planning.

### Anomalies Endpoint

`GET /stores/{store_id}/anomalies` returns active anomalies with severity and suggestions. We detect:  
- **QUEUE_SPIKE:** Sudden increase in billing queue depth (e.g. queue_depth > mean + 3σ of last hour). Severity = INFO/WARN/CRITICAL based on magnitude. Suggestion: e.g. “Open an extra register.”  
- **CONVERSION_DROP:** Today’s conversion rate drops significantly below the 7-day moving average (e.g. >10% absolute drop). Suggestion: “Investigate store conditions or promotions.”  
- **DEAD_ZONE:** Any zone with zero visits in last 30 minutes (when store open). Suggestion: “Zone inactive – check cameras or signage.”  

We include each anomaly’s severity and a human-readable recommended action. The anomaly logic can use simple statistical thresholds; e.g. conversion drop uses recent history as baseline. These alerts ensure we proactively monitor the store (in line with leveraging real-time data to respond instantly【35†L568-L572】). 

### Health Endpoint

`GET /health` reports service status: it lists each store with the timestamp of the most recent event received. If any store has had **no events for >10 minutes**, we flag `STALE_FEED` for that store. We also return overall status, uptime, and database connectivity. If the database is down, the API must gracefully return HTTP 503 with a structured JSON error (no raw stack trace), per requirements. This mimics a typical readiness check for on-call engineers.

## Stage 4 – Production Readiness & Deployment

- **Containerization:** All components run in Docker containers. We provide a `docker-compose.yml` that launches services with one command. Components include the detection pipeline (could be a separate service or run on-demand via `run.sh`), the FastAPI app (with Uvicorn/Gunicorn server), and a database (SQLite or Postgres container). No manual setup beyond `git clone` and `docker-compose up` is needed.  

- **Database Choice:** For simplicity, we can use SQLite (lightweight, file-based) or PostgreSQL (better concurrency). SQLite meets the requirements and avoids extra dependencies. We document the choice in CHOICES.md. The schema includes tables for events, sessions, and metrics caches if used.  

- **Structured Logging:** Every request (especially POST /ingest) is logged with fields: trace_id, store_id, endpoint, request latency (ms), event_count, and status_code. We use a logging library (Python’s `logging` or an observability framework) with JSON formatting for easy parsing.  

- **Idempotency:** Ingestion is safe to repeat. We enforce uniqueness on `event_id` (DB primary key) and ignore duplicates. Tests will send the same batch twice to ensure we still get a single copy in the DB.  

- **Graceful Degradation:** If the database becomes unreachable, the API catches that error and returns HTTP 503 with a JSON error message (e.g. `{ "error": "database unavailable" }`). No raw trace is exposed. This ensures the service fails cleanly.  

- **Testing:** We write unit/integration tests (pytest) covering >70% of code. Tests include normal cases and edge cases (empty store, all events are staff, zero-purchase days, re-entry logic, anomalies, etc.). Each test file begins with a `# PROMPT:` comment (as required) explaining any AI assistance. For example, test_pipeline.py tests the detection/tracking logic outputs, test_metrics.py checks metrics calculations, test_anomalies.py checks anomaly conditions.  

- **README & Documentation:** The README will have clear instructions (in ≤5 commands) for setup, running the detector on sample clips (generating events to a file or API), and then starting the API to ingest those events. DESIGN.md will describe the overall architecture (including AI tools used). CHOICES.md will detail key decisions (model choice, schema design, API architecture).  

- **Live Dashboard (Bonus):** For bonus credit, we can add a simple live dashboard (e.g. a Streamlit or React frontend) that fetches `/stores/STORE_X/metrics` every few seconds and displays a chart or text. Even a terminal-based dashboard (e.g. using Rich library) that prints visitor count live suffices. This will demonstrate the real-time flow from CCTV → API → UI.

## Key References and Decisions

- **Detection Model:** We start with YOLOv8, a state-of-the-art real-time detector (fast and accurate)【4†L60-L64】. We are aware of RT-DETR which can surpass YOLO in speed/accuracy【15†L64-L68】, and may experiment with it for improved detection if needed.  
- **Tracker:** DeepSORT is a proven baseline (appearance-based re-ID)【4†L72-L80】. ByteTrack offers superior performance in high-frame-rate multi-object scenarios【6†L91-L98】 by using low-confidence detections【13†L265-L273】. We will evaluate ByteTrack especially for crowded scenes (with occlusion).  
- **Data Streaming:** We employ a streaming design (e.g. Kafka or direct HTTP) so that our analytics are **live** (per Confluent’s recommendation that streaming dashboards enable instant action【35†L568-L572】).  
- **Conversion Metric:** We use the standard retail conversion formula (purchases ÷ visitors)【18†L145-L149】 as the “North Star” metric, correlating video and POS data via a 5-minute time window.  
- **Zone Analytics:** Heatmap and dwell-time metrics follow best practices in retail analytics: measuring where customers spend time to optimize layout【21†L164-L172】.

Each design choice balances accuracy and practicality. For example, we might override an AI recommendation if it complicates deployment (e.g. using a heavy transformer detector). All assumptions and AI-assisted decisions will be documented in DESIGN.md/CHOICES.md. Our goal is a robust, explainable pipeline – one that a store analytics team can operate and extend.

**Sources:** We cite YOLO and tracking tutorials【4†L60-L64】【4†L72-L80】, a ByteTrack evaluation【6†L91-L98】【13†L265-L273】, RT-DETR results【15†L64-L68】, retail conversion definitions【18†L145-L149】, and analytics best practices【21†L164-L172】【35†L568-L572】. These support our methodology and show how our design aligns with current research and industry examples. Each citation is linked at relevant sections above.