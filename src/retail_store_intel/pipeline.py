from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import List

from .config import AppConfig
from .detector import YoloV8Detector
from .line_crossing import LineCrossingDetector
from .reid import ReIDModel
from .session import SessionManager, StaffClassifier
from .sinks import EventSink, HttpSink, JsonlSink
from .zones import ZoneManager


class TimeMapper:
    def __init__(self, start_time_utc: str | None) -> None:
        if start_time_utc:
            safe = start_time_utc.replace("Z", "+00:00")
            self.base = datetime.fromisoformat(safe)
            if self.base.tzinfo is None:
                self.base = self.base.replace(tzinfo=timezone.utc)
        else:
            self.base = datetime.now(timezone.utc)

    def to_iso(self, offset_ms: int) -> str:
        return (self.base + timedelta(milliseconds=offset_ms)).isoformat()


def run_pipeline(config: AppConfig) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    detector = YoloV8Detector(config.detector)
    line_detector = LineCrossingDetector(config.line)
    reid = ReIDModel(config.reid)
    zone_manager = ZoneManager(config.zones, config.camera_id)
    staff_classifier = StaffClassifier()
    session_manager = SessionManager(
        store_id=config.store_id,
        camera_id=config.camera_id,
        line_detector=line_detector,
        reid=reid,
        reid_config=config.reid,
        zone_manager=zone_manager,
        session_config=config.session,
        line_enabled=config.line.enabled,
        staff_classifier=staff_classifier,
    )

    sinks: List[EventSink] = []
    if config.jsonl_sink.enabled:
        sinks.append(JsonlSink(config.jsonl_sink))
    if config.http_sink.enabled:
        sinks.append(HttpSink(config.http_sink))

    time_mapper = TimeMapper(config.start_time_utc)

    try:
        for _, frame, tracks, timestamp_ms in detector.track_stream(config.video_path):
            timestamp_iso = time_mapper.to_iso(timestamp_ms)
            events = session_manager.process_frame(
                tracks=tracks,
                frame=frame,
                timestamp_ms=timestamp_ms,
                timestamp_iso=timestamp_iso,
            )
            if not events:
                continue
            for sink in sinks:
                sink.write(events)
    finally:
        for sink in sinks:
            sink.close()
