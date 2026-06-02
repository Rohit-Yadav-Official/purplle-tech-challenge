from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .config import LineConfig


@dataclass
class CrossingEvent:
    track_id: int
    direction: str
    timestamp_ms: int


class LineCrossingDetector:
    def __init__(self, config: LineConfig) -> None:
        self.p1 = (float(config.p1[0]), float(config.p1[1]))
        self.p2 = (float(config.p2[0]), float(config.p2[1]))
        self.outside_sign = 1 if config.outside_sign >= 0 else -1
        self.cooldown_ms = config.cooldown_ms
        self._last_side: Dict[int, int] = {}
        self._last_cross: Dict[int, int] = {}

    def _side(self, point: Tuple[float, float]) -> int:
        x1, y1 = self.p1
        x2, y2 = self.p2
        px, py = point
        cross = (x2 - x1) * (py - y1) - (y2 - y1) * (px - x1)
        if cross > 0:
            return 1
        if cross < 0:
            return -1
        return 0

    def update(
        self, track_id: int, center: Tuple[float, float], timestamp_ms: int
    ) -> Optional[CrossingEvent]:
        side = self._side(center)
        if side == 0:
            return None
        last_side = self._last_side.get(track_id)
        self._last_side[track_id] = side
        if last_side is None or last_side == side:
            return None
        last_cross = self._last_cross.get(track_id, -10_000_000)
        if timestamp_ms - last_cross < self.cooldown_ms:
            return None
        self._last_cross[track_id] = timestamp_ms
        if last_side == self.outside_sign and side == -self.outside_sign:
            direction = "entry"
        else:
            direction = "exit"
        return CrossingEvent(track_id=track_id, direction=direction, timestamp_ms=timestamp_ms)
