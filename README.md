# Retail Store Intelligence (Step 1 + Step 2)

This repo now contains:

- Step 1: CCTV detection pipeline (`retail_store_intel`) that emits event JSON.
- Step 2: Intelligence API (`store_intel_api`) with ingest, metrics, funnel, heatmap, anomalies, and health endpoints.

## Quick start (local)

1. Create environment and install dependencies:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

2. Start API (Step 2):

```bash
PYTHONPATH=src .venv/bin/uvicorn store_intel_api.main:app --host 0.0.0.0 --port 8000
```

3. Run detection pipeline (Step 1) against CCTV footage:

```bash
PYTHONPATH=src .venv/bin/python -m retail_store_intel run --config config.runtime.yaml
```

`config.runtime.yaml` is preconfigured for:
`/Users/yadavrohit/Downloads/CCTV Footage/CAM 1.mp4`

4. Query API:

```bash
curl "http://127.0.0.1:8000/stores/STORE_BLR_001/metrics"
curl "http://127.0.0.1:8000/stores/STORE_BLR_001/funnel"
curl "http://127.0.0.1:8000/stores/STORE_BLR_001/heatmap"
curl "http://127.0.0.1:8000/stores/STORE_BLR_001/anomalies"
curl "http://127.0.0.1:8000/health"
```

## Docker run

```bash
docker compose up --build
```

API is available at `http://127.0.0.1:8000`.

## Notes

- `POST /events/ingest` is idempotent by `event_id`.
- Step 1 can write to both `events.jsonl` and the API ingest endpoint.
- If you have POS data, set `POS_TRANSACTIONS_CSV` to enable transaction-linked conversion calculations.
