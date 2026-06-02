from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

import cv2
import numpy as np

from .config import ZoneItemConfig, ZonesConfig


@dataclass
class Zone:
    zone_id: str
    polygon: np.ndarray
    camera_id: Optional[str]
    sku_zone: Optional[str]

    def contains(self, point: Tuple[float, float]) -> bool:
        return cv2.pointPolygonTest(self.polygon, point, False) >= 0


class ZoneManager:
    def __init__(self, config: ZonesConfig, camera_id: str) -> None:
        self.enabled = bool(config.enabled and config.items)
        self.dwell_emit_ms = int(config.dwell_emit_sec * 1000)
        self.zones: List[Zone] = []
        if not self.enabled:
            return
        for item in config.items:
            if item.camera_id and item.camera_id != camera_id:
                continue
            polygon = np.array(item.polygon, dtype=np.int32).reshape((-1, 1, 2))
            if polygon.shape[0] < 3:
                continue
            self.zones.append(
                Zone(
                    zone_id=item.zone_id,
                    polygon=polygon,
                    camera_id=item.camera_id,
                    sku_zone=item.sku_zone,
                )
            )

    def find_zone(self, point: Tuple[float, float]) -> Optional[Zone]:
        if not self.enabled:
            return None
        for zone in self.zones:
            if zone.contains(point):
                return zone
        return None
