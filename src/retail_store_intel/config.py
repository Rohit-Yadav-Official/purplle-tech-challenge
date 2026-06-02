from __future__ import annotations

from pathlib import Path
from typing import List, Optional

import yaml
from pydantic import BaseModel, Field


def _resolve_path(base_dir: Path, value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    path = Path(value)
    if path.is_absolute():
        return str(path)
    return str((base_dir / path).resolve())


class DetectorConfig(BaseModel):
    model_path: str = "yolov8m.pt"
    conf: float = 0.35
    iou: float = 0.5
    img_size: int = 640
    device: str = "cpu"
    half: bool = False
    tracker: str = "bytetrack.yaml"


class LineConfig(BaseModel):
    enabled: bool = True
    p1: List[int] = Field(default_factory=lambda: [0, 0])
    p2: List[int] = Field(default_factory=lambda: [0, 0])
    outside_sign: int = -1
    cooldown_ms: int = 1500


class ReIDConfig(BaseModel):
    enabled: bool = False
    backend: str = "opencv"
    model_path: str = "checkpoints/ReID.pb"
    model_name: str = "osnet_x1_0"
    weights: Optional[str] = "osnet_x1_0_msmt17"
    device: str = "auto"
    input_size: List[int] = Field(default_factory=lambda: [128, 256])
    similarity_threshold: float = 0.65
    gallery_ttl_sec: int = 120
    max_gallery: int = 500
    fallback_hist: bool = True


class ZoneItemConfig(BaseModel):
    zone_id: str
    polygon: List[List[int]]
    camera_id: Optional[str] = None
    sku_zone: Optional[str] = None


class ZonesConfig(BaseModel):
    enabled: bool = False
    dwell_emit_sec: int = 30
    items: List[ZoneItemConfig] = Field(default_factory=list)


class SessionConfig(BaseModel):
    assign_on_first_seen: bool = False
    emit_entry_on_first_seen: bool = False


class JsonlSinkConfig(BaseModel):
    enabled: bool = True
    output_path: str = "events.jsonl"


class HttpSinkConfig(BaseModel):
    enabled: bool = False
    endpoint_url: str = "http://localhost:8000/events/ingest"
    batch_size: int = 200
    timeout_sec: int = 10
    retry_count: int = 3
    retry_backoff_sec: float = 1.0


class AppConfig(BaseModel):
    store_id: str
    camera_id: str
    video_path: str
    start_time_utc: Optional[str] = None
    detector: DetectorConfig = Field(default_factory=DetectorConfig)
    line: LineConfig = Field(default_factory=LineConfig)
    reid: ReIDConfig = Field(default_factory=ReIDConfig)
    zones_path: Optional[str] = None
    zones: ZonesConfig = Field(default_factory=ZonesConfig)
    session: SessionConfig = Field(default_factory=SessionConfig)
    jsonl_sink: JsonlSinkConfig = Field(default_factory=JsonlSinkConfig)
    http_sink: HttpSinkConfig = Field(default_factory=HttpSinkConfig)

    def resolved(self, base_dir: Path) -> "AppConfig":
        data = self.model_dump()
        data["video_path"] = _resolve_path(base_dir, data.get("video_path"))
        data["detector"]["model_path"] = _resolve_path(
            base_dir, data["detector"].get("model_path")
        )
        data["reid"]["model_path"] = _resolve_path(
            base_dir, data["reid"].get("model_path")
        )
        data["jsonl_sink"]["output_path"] = _resolve_path(
            base_dir, data["jsonl_sink"].get("output_path")
        )
        zones_path = _resolve_path(base_dir, data.get("zones_path"))
        if zones_path and Path(zones_path).exists():
            zones_raw = yaml.safe_load(Path(zones_path).read_text(encoding="utf-8"))
            if isinstance(zones_raw, dict) and "zones" in zones_raw:
                data["zones"] = zones_raw["zones"]
            else:
                data["zones"] = zones_raw
        return AppConfig.model_validate(data)


def load_config(path: str) -> AppConfig:
    path_obj = Path(path)
    raw = yaml.safe_load(path_obj.read_text(encoding="utf-8"))
    config = AppConfig.model_validate(raw)
    return config.resolved(path_obj.parent)
