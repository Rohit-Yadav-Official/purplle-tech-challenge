from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class EventType(str, Enum):
    ENTRY = "ENTRY"
    EXIT = "EXIT"
    ZONE_ENTER = "ZONE_ENTER"
    ZONE_EXIT = "ZONE_EXIT"
    ZONE_DWELL = "ZONE_DWELL"
    BILLING_QUEUE_JOIN = "BILLING_QUEUE_JOIN"
    BILLING_QUEUE_ABANDON = "BILLING_QUEUE_ABANDON"
    REENTRY = "REENTRY"


class EventIn(BaseModel):
    event_id: str
    store_id: str
    camera_id: str
    visitor_id: str
    event_type: EventType
    timestamp: datetime
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float = 0.0
    metadata: Dict[str, Any] = Field(default_factory=dict)


class IngestResponse(BaseModel):
    accepted: int
    duplicate: int
    failed: int
    errors: List[Dict[str, Any]] = Field(default_factory=list)


class HealthStore(BaseModel):
    store_id: str
    last_event_ts: Optional[datetime] = None
    stale_feed: bool


class HealthResponse(BaseModel):
    status: str
    stores: List[HealthStore]

