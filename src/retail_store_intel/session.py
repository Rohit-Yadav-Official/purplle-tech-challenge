from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from .config import ReIDConfig, SessionConfig
from .line_crossing import LineCrossingDetector
from .models import Event, EventType, Track
from .reid import ReIDModel, cosine_similarity
from .zones import ZoneManager


@dataclass
class TrackState:
    track_id: int
    last_seen_ms: int
    visitor_id: Optional[str] = None
    is_staff: bool = False
    embedding: Optional[np.ndarray] = None
    session_seq: int = 0
    current_zone: Optional[str] = None
    zone_enter_ms: int = 0
    last_dwell_emit_ms: int = 0


@dataclass
class GalleryItem:
    visitor_id: str
    embedding: np.ndarray
    exit_time_ms: int


class StaffClassifier:
    def __init__(self, min_presence_sec: int = 1200) -> None:
        self.min_presence_ms = min_presence_sec * 1000
        self.first_seen: Dict[int, int] = {}

    def update(self, track_id: int, timestamp_ms: int) -> bool:
        if track_id not in self.first_seen:
            self.first_seen[track_id] = timestamp_ms
        return timestamp_ms - self.first_seen[track_id] >= self.min_presence_ms


class SessionManager:
    def __init__(
        self,
        store_id: str,
        camera_id: str,
        line_detector: LineCrossingDetector,
        reid: ReIDModel,
        reid_config: ReIDConfig,
        zone_manager: ZoneManager,
        session_config: SessionConfig,
        line_enabled: bool = True,
        staff_classifier: Optional[StaffClassifier] = None,
    ) -> None:
        self.store_id = store_id
        self.camera_id = camera_id
        self.line_detector = line_detector
        self.reid = reid
        self.reid_config = reid_config
        self.zone_manager = zone_manager
        self.session_config = session_config
        self.line_enabled = line_enabled
        self.staff_classifier = staff_classifier or StaffClassifier()
        self.active: Dict[int, TrackState] = {}
        self.gallery: List[GalleryItem] = []
        self.session_seq = 0

    def process_frame(
        self,
        tracks: List[Track],
        frame: np.ndarray,
        timestamp_ms: int,
        timestamp_iso: str,
    ) -> List[Event]:
        events: List[Event] = []
        for track in tracks:
            state = self.active.get(track.track_id)
            if state is None:
                state = TrackState(track_id=track.track_id, last_seen_ms=timestamp_ms)
                self.active[track.track_id] = state
            state.last_seen_ms = timestamp_ms
            state.is_staff = self.staff_classifier.update(track.track_id, timestamp_ms)
            if (
                self.session_config.assign_on_first_seen
                and state.visitor_id is None
                and not self.line_enabled
            ):
                state.visitor_id = str(uuid.uuid4())
                self.session_seq += 1
                state.session_seq = self.session_seq
                if self.session_config.emit_entry_on_first_seen:
                    events.append(
                        Event(
                            event_id=str(uuid.uuid4()),
                            store_id=self.store_id,
                            camera_id=self.camera_id,
                            visitor_id=state.visitor_id,
                            event_type=EventType.ENTRY,
                            timestamp=timestamp_iso,
                            zone_id=None,
                            dwell_ms=0,
                            is_staff=bool(state.is_staff),
                            confidence=track.confidence,
                            metadata={
                                "track_id": track.track_id,
                                "session_seq": state.session_seq,
                                "reason": "first_seen",
                            },
                        )
                    )

        for track in tracks:
            center = _center(track.bbox)
            if self.line_enabled:
                crossing = self.line_detector.update(track.track_id, center, timestamp_ms)
                if crossing is not None:
                    if crossing.direction == "entry":
                        event = self._handle_entry(track, frame, timestamp_ms, timestamp_iso)
                    else:
                        event = self._handle_exit(track, frame, timestamp_ms, timestamp_iso)
                    if event is not None:
                        events.append(event)
            zone_events = self._handle_zones(track, center, timestamp_ms, timestamp_iso)
            events.extend(zone_events)

        self._cleanup(timestamp_ms)
        return events

    def _handle_zones(
        self,
        track: Track,
        center: Tuple[float, float],
        timestamp_ms: int,
        timestamp_iso: str,
    ) -> List[Event]:
        if not self.zone_manager.enabled:
            return []
        state = self.active.get(track.track_id)
        if state is None or state.visitor_id is None:
            return []
        zone = self.zone_manager.find_zone(center)
        zone_id = zone.zone_id if zone else None
        events: List[Event] = []
        if zone_id != state.current_zone:
            if state.current_zone is not None:
                events.append(
                    self._zone_event(
                        track,
                        state,
                        timestamp_iso,
                        EventType.ZONE_EXIT,
                        state.current_zone,
                        dwell_ms=0,
                    )
                )
            if zone_id is not None:
                state.zone_enter_ms = timestamp_ms
                state.last_dwell_emit_ms = timestamp_ms
                events.append(
                    self._zone_event(
                        track,
                        state,
                        timestamp_iso,
                        EventType.ZONE_ENTER,
                        zone_id,
                        dwell_ms=0,
                        sku_zone=zone.sku_zone if zone else None,
                    )
                )
            state.current_zone = zone_id
            return events

        if zone_id is not None:
            dwell_ms = timestamp_ms - state.zone_enter_ms
            if dwell_ms >= self.zone_manager.dwell_emit_ms:
                if timestamp_ms - state.last_dwell_emit_ms >= self.zone_manager.dwell_emit_ms:
                    events.append(
                        self._zone_event(
                            track,
                            state,
                            timestamp_iso,
                            EventType.ZONE_DWELL,
                            zone_id,
                            dwell_ms=dwell_ms,
                            sku_zone=zone.sku_zone if zone else None,
                        )
                    )
                    state.last_dwell_emit_ms = timestamp_ms
        return events

    def _zone_event(
        self,
        track: Track,
        state: TrackState,
        timestamp_iso: str,
        event_type: EventType,
        zone_id: str,
        dwell_ms: int,
        sku_zone: Optional[str] = None,
    ) -> Event:
        metadata = {
            "track_id": track.track_id,
            "session_seq": state.session_seq,
        }
        if sku_zone:
            metadata["sku_zone"] = sku_zone
        return Event(
            event_id=str(uuid.uuid4()),
            store_id=self.store_id,
            camera_id=self.camera_id,
            visitor_id=state.visitor_id or "",
            event_type=event_type,
            timestamp=timestamp_iso,
            zone_id=zone_id,
            dwell_ms=max(0, int(dwell_ms)),
            is_staff=bool(state.is_staff),
            confidence=track.confidence,
            metadata=metadata,
        )

    def _handle_entry(
        self,
        track: Track,
        frame: np.ndarray,
        timestamp_ms: int,
        timestamp_iso: str,
    ) -> Optional[Event]:
        state = self.active.get(track.track_id)
        if state is None:
            state = TrackState(track_id=track.track_id, last_seen_ms=timestamp_ms)
            self.active[track.track_id] = state
        reid_result = self.reid.extract(frame, track.bbox)
        visitor_id = None
        event_type = EventType.ENTRY
        if reid_result is not None:
            visitor_id = self._match_reentry(reid_result.embedding, timestamp_ms)
            state.embedding = reid_result.embedding
            if visitor_id is not None:
                event_type = EventType.REENTRY
        if visitor_id is None:
            visitor_id = str(uuid.uuid4())
        state.visitor_id = visitor_id
        self.session_seq += 1
        state.session_seq = self.session_seq
        metadata = {
            "track_id": track.track_id,
            "session_seq": state.session_seq,
        }
        if reid_result is not None:
            metadata["reid_fallback"] = reid_result.used_fallback
        return Event(
            event_id=str(uuid.uuid4()),
            store_id=self.store_id,
            camera_id=self.camera_id,
            visitor_id=visitor_id,
            event_type=event_type,
            timestamp=timestamp_iso,
            zone_id=None,
            dwell_ms=0,
            is_staff=bool(state.is_staff),
            confidence=track.confidence,
            metadata=metadata,
        )

    def _handle_exit(
        self,
        track: Track,
        frame: np.ndarray,
        timestamp_ms: int,
        timestamp_iso: str,
    ) -> Optional[Event]:
        state = self.active.get(track.track_id)
        if state is None or state.visitor_id is None:
            return None
        reid_result = self.reid.extract(frame, track.bbox)
        embedding = None
        if reid_result is not None:
            embedding = reid_result.embedding
        elif state.embedding is not None:
            embedding = state.embedding
        if embedding is not None:
            self._add_to_gallery(state.visitor_id, embedding, timestamp_ms)
        visitor_id = state.visitor_id
        metadata = {
            "track_id": track.track_id,
            "session_seq": state.session_seq,
        }
        state.visitor_id = None
        state.embedding = embedding
        return Event(
            event_id=str(uuid.uuid4()),
            store_id=self.store_id,
            camera_id=self.camera_id,
            visitor_id=visitor_id,
            event_type=EventType.EXIT,
            timestamp=timestamp_iso,
            zone_id=None,
            dwell_ms=0,
            is_staff=bool(state.is_staff),
            confidence=track.confidence,
            metadata=metadata,
        )

    def _match_reentry(self, embedding: np.ndarray, timestamp_ms: int) -> Optional[str]:
        best_id = None
        best_score = -1.0
        ttl_ms = self.reid_config.gallery_ttl_sec * 1000
        remaining: List[GalleryItem] = []
        for item in self.gallery:
            if timestamp_ms - item.exit_time_ms > ttl_ms:
                continue
            score = cosine_similarity(embedding, item.embedding)
            if score > best_score:
                best_score = score
                best_id = item.visitor_id
            remaining.append(item)
        self.gallery = remaining
        if best_id is None:
            return None
        if best_score < self.reid_config.similarity_threshold:
            return None
        self.gallery = [item for item in self.gallery if item.visitor_id != best_id]
        return best_id

    def _add_to_gallery(self, visitor_id: str, embedding: np.ndarray, timestamp_ms: int) -> None:
        self.gallery.append(
            GalleryItem(visitor_id=visitor_id, embedding=embedding, exit_time_ms=timestamp_ms)
        )
        if len(self.gallery) > self.reid_config.max_gallery:
            self.gallery = self.gallery[-self.reid_config.max_gallery :]

    def _cleanup(self, timestamp_ms: int) -> None:
        stale_ms = 3000
        self.active = {
            track_id: state
            for track_id, state in self.active.items()
            if timestamp_ms - state.last_seen_ms <= stale_ms
        }


def _center(bbox: Tuple[float, float, float, float]) -> Tuple[float, float]:
    x1, y1, x2, y2 = bbox
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0
