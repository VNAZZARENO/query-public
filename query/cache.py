"""Cache TTL en mémoire, clé = (source, params triés, as_of). Un seul processus : pas de partage à prévoir."""
from __future__ import annotations

import threading
import time


class TTLCache:
    def __init__(self, ttl_s: int):
        self.ttl_s = ttl_s
        self._data: dict = {}
        self._lock = threading.Lock()

    def get(self, key):
        with self._lock:
            hit = self._data.get(key)
            if hit is None:
                return None
            exp, value = hit
            if exp < time.monotonic():
                del self._data[key]
                return None
            return value

    def set(self, key, value) -> None:
        with self._lock:
            self._data[key] = (time.monotonic() + self.ttl_s, value)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
