#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

VENV_PY="$ROOT_DIR/.venv/bin/python"
VENV_UVICORN="$ROOT_DIR/.venv/bin/uvicorn"
API_HOST="${API_HOST:-127.0.0.1}"
API_PORT="${API_PORT:-8000}"
STORE_ID="${STORE_ID:-STORE_BLR_001}"
CAMERA_PREFIX="${CAMERA_PREFIX:-CAM}"
VIDEO_DIR="${VIDEO_DIR:-/Users/yadavrohit/Downloads/CCTV Footage}"
API_URL="http://${API_HOST}:${API_PORT}"
KEEP_API=0

for arg in "$@"; do
  case "$arg" in
    --keep-api)
      KEEP_API=1
      ;;
    -h|--help)
      echo "Usage: ./run_all.sh [--keep-api]"
      echo "  --keep-api   Keep API server running after processing finishes."
      exit 0
      ;;
    *)
      echo "Unknown argument: $arg"
      echo "Usage: ./run_all.sh [--keep-api]"
      exit 1
      ;;
  esac
done

if [[ ! -x "$VENV_PY" ]]; then
  echo "Missing virtualenv python at .venv/bin/python"
  echo "Run: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt"
  exit 1
fi

if [[ ! -x "$VENV_UVICORN" ]]; then
  echo "Missing uvicorn at .venv/bin/uvicorn"
  echo "Run: .venv/bin/pip install -r requirements.txt"
  exit 1
fi

for cam in 1 2 3 4 5; do
  if [[ ! -f "$VIDEO_DIR/CAM ${cam}.mp4" ]]; then
    echo "Missing video: $VIDEO_DIR/CAM ${cam}.mp4"
    exit 1
  fi
done

mkdir -p "$ROOT_DIR/data"

echo "Starting API at ${API_URL}..."
PYTHONPATH=src "$VENV_UVICORN" store_intel_api.main:app --host "$API_HOST" --port "$API_PORT" > "$ROOT_DIR/data/api.log" 2>&1 &
API_PID=$!

cleanup() {
  if [[ "$KEEP_API" -eq 1 ]]; then
    return
  fi
  if kill -0 "$API_PID" 2>/dev/null; then
    echo "Stopping API (pid=$API_PID)..."
    kill "$API_PID" 2>/dev/null || true
    wait "$API_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "Waiting for API readiness..."
for _ in {1..30}; do
  if curl -fsS "${API_URL}/health" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
curl -fsS "${API_URL}/health" >/dev/null
echo "API is ready."

for cam in 1 2 3 4 5; do
  VIDEO_PATH="$VIDEO_DIR/CAM ${cam}.mp4"
  CAMERA_ID="${CAMERA_PREFIX}_${cam}"
  RUNTIME_CONFIG="$ROOT_DIR/data/config.cam${cam}.yaml"

  cat > "$RUNTIME_CONFIG" <<EOF
store_id: "${STORE_ID}"
camera_id: "${CAMERA_ID}"
video_path: "${VIDEO_PATH}"
start_time_utc: null

detector:
  model_path: "yolov8m.pt"
  conf: 0.35
  iou: 0.5
  img_size: 640
  device: "auto"
  half: false
  tracker: "bytetrack.yaml"

line:
  enabled: false
  p1: [0, 0]
  p2: [0, 0]
  outside_sign: -1
  cooldown_ms: 1500

reid:
  enabled: false
  backend: "torchreid"
  model_path: "checkpoints/ReID.pb"
  model_name: "osnet_x1_0"
  weights: "osnet_x1_0_msmt17"
  device: "auto"
  input_size: [128, 256]
  similarity_threshold: 0.65
  gallery_ttl_sec: 120
  max_gallery: 500
  fallback_hist: true

zones_path: null
zones:
  enabled: false
  dwell_emit_sec: 30
  items: []

session:
  assign_on_first_seen: true
  emit_entry_on_first_seen: true

jsonl_sink:
  enabled: true
  output_path: "events.jsonl"

http_sink:
  enabled: true
  endpoint_url: "${API_URL}/events/ingest"
  batch_size: 100
  timeout_sec: 10
  retry_count: 3
  retry_backoff_sec: 1.0
EOF

  echo "Processing ${VIDEO_PATH}..."
  PYTHONPATH=src "$VENV_PY" -m retail_store_intel run --config "$RUNTIME_CONFIG"
done

echo "All camera videos processed."
echo "events.jsonl updated and events ingested to ${API_URL}/events/ingest"
echo "Try: curl ${API_URL}/stores/${STORE_ID}/metrics"
if [[ "$KEEP_API" -eq 1 ]]; then
  trap - EXIT INT TERM
  echo "Keeping API running (pid=$API_PID) because --keep-api was set."
fi
