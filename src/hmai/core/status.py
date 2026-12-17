"""Status thread-safe lido pelo dashboard."""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any


class AgentStatus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {
            "started_at": time.time(), "cycle": 0, "fps": 0.0, "source": "", "goal": None, "next": None,
            "current_action": None, "state": {}, "observation": {}, "ranking": [], "components": {},
        }
        self._decisions: deque[dict] = deque(maxlen=60)
        self._messages: deque[dict] = deque(maxlen=60)
        self._frame: bytes | None = None
        self._raw_frame = None

    def update(self, **kwargs: Any) -> None:
        with self._lock:
            self._data.update(kwargs)

    def push_decision(self, d: dict) -> None:
        with self._lock:
            self._decisions.appendleft({"ts": time.time(), **d})

    def message(self, level: str, text: str) -> None:
        with self._lock:
            if self._messages and self._messages[0]["text"] == text:
                self._messages[0]["count"] = self._messages[0].get("count", 1) + 1
                self._messages[0]["ts"] = time.time()
                return
            self._messages.appendleft({"ts": time.time(), "level": level, "text": text})

    def set_frame(self, jpeg: bytes | None, raw=None) -> None:
        with self._lock:
            self._frame = jpeg
            self._raw_frame = raw

    def frame(self) -> bytes | None:
        with self._lock:
            return self._frame

    def raw_frame(self):
        with self._lock:
            return None if self._raw_frame is None else self._raw_frame.copy()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {**self._data, "decisions": list(self._decisions), "messages": list(self._messages),
                    "uptime_s": round(time.time() - self._data["started_at"], 1)}
