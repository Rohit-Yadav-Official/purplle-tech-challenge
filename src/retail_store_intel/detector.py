from __future__ import annotations

from typing import Iterator, List, Tuple

import cv2
import numpy as np
from ultralytics import YOLO

try:
    import torch
except ImportError:  # pragma: no cover - optional dependency
    torch = None

from .config import DetectorConfig
from .models import Track


class YoloV8Detector:
    def __init__(self, config: DetectorConfig) -> None:
        self.config = self._resolve_device(config)
        self.model = YOLO(config.model_path)

    def _resolve_device(self, config: DetectorConfig) -> DetectorConfig:
        device = (config.device or "cpu").lower()
        if device == "auto":
            if torch is not None and torch.cuda.is_available():
                device = "cuda:0"
            else:
                device = "cpu"
        if device.startswith("cuda"):
            if torch is None or not torch.cuda.is_available():
                device = "cpu"
        if device == "cpu":
            return config.model_copy(update={"device": device, "half": False})
        return config.model_copy(update={"device": device})

    def _get_fps(self, video_path: str) -> float:
        capture = cv2.VideoCapture(video_path)
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        capture.release()
        return fps if fps > 1e-3 else 15.0

    def track_stream(
        self, video_path: str
    ) -> Iterator[Tuple[int, np.ndarray, List[Track], int]]:
        fps = self._get_fps(video_path)
        results = self.model.track(
            source=video_path,
            conf=self.config.conf,
            iou=self.config.iou,
            imgsz=self.config.img_size,
            device=self.config.device,
            half=self.config.half,
            tracker=self.config.tracker,
            classes=[0],
            stream=True,
            verbose=False,
        )
        for frame_idx, result in enumerate(results):
            frame = result.orig_img
            tracks: List[Track] = []
            boxes = result.boxes
            if boxes is not None and boxes.id is not None:
                ids = boxes.id.cpu().numpy().astype(int)
                xyxy = boxes.xyxy.cpu().numpy()
                conf = boxes.conf.cpu().numpy()
                for track_id, bbox, score in zip(ids, xyxy, conf):
                    tracks.append(
                        Track(
                            track_id=int(track_id),
                            bbox=(
                                float(bbox[0]),
                                float(bbox[1]),
                                float(bbox[2]),
                                float(bbox[3]),
                            ),
                            confidence=float(score),
                        )
                    )
            timestamp_ms = int((frame_idx / fps) * 1000)
            yield frame_idx, frame, tracks, timestamp_ms
