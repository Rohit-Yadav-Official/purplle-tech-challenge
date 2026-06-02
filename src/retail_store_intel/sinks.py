from __future__ import annotations

import json
import time
from typing import Iterable, List

import requests

from .config import HttpSinkConfig, JsonlSinkConfig
from .models import Event


class EventSink:
    def write(self, events: Iterable[Event]) -> None:
        raise NotImplementedError

    def close(self) -> None:
        return None


class JsonlSink(EventSink):
    def __init__(self, config: JsonlSinkConfig) -> None:
        self.path = config.output_path
        self.file = open(self.path, "a", encoding="utf-8")

    def write(self, events: Iterable[Event]) -> None:
        for event in events:
            payload = json.dumps(event.model_dump(), separators=(",", ":"))
            self.file.write(payload + "\n")
        self.file.flush()

    def close(self) -> None:
        self.file.close()


class HttpSink(EventSink):
    def __init__(self, config: HttpSinkConfig) -> None:
        self.config = config
        self.buffer: List[Event] = []

    def write(self, events: Iterable[Event]) -> None:
        self.buffer.extend(list(events))
        if len(self.buffer) >= self.config.batch_size:
            self.flush()

    def flush(self) -> None:
        if not self.buffer:
            return
        payload = [event.model_dump() for event in self.buffer]
        self.buffer = []
        for attempt in range(self.config.retry_count + 1):
            try:
                response = requests.post(
                    self.config.endpoint_url,
                    json=payload,
                    timeout=self.config.timeout_sec,
                )
                response.raise_for_status()
                return
            except requests.RequestException:
                if attempt >= self.config.retry_count:
                    raise
                time.sleep(self.config.retry_backoff_sec * (attempt + 1))

    def close(self) -> None:
        self.flush()
