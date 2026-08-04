import os
import threading
import time


class KeyRing:
    """Round-robin rotation with automatic failover.

    - Keys are used one after another (key1, key2, ..., keyN, key1, ...).
    - When a key fails (401/403/429/network error) it is skipped and the
      next healthy key is used immediately.
    - Repeated failures put a key into a short cooldown so dead keys stop
      wasting request time; the ring still loops back to key1 after keyN.
    """

    def __init__(self):
        raw = os.environ.get("OLLAMA_API_KEYS", "") or ""
        self.keys = [k.strip() for k in raw.split(",") if k.strip()]
        self.lock = threading.Lock()
        self.idx = 0
        self.failures = {}
        self.cooldown_until = {}
        self.usage = {}
        self.cooldown_seconds = int(os.environ.get("KEY_COOLDOWN_SECONDS", "30"))
        self.max_failures = int(os.environ.get("KEY_MAX_FAILURES", "2"))

    @property
    def count(self):
        return len(self.keys)

    def next(self):
        """Return the next healthy key, looping back to the first after the last."""
        if not self.keys:
            return None
        with self.lock:
            n = len(self.keys)
            for _ in range(n):
                key = self.keys[self.idx]
                self.idx = (self.idx + 1) % n
                if time.time() < self.cooldown_until.get(key, 0):
                    continue
                self.usage[key] = self.usage.get(key, 0) + 1
                return key
            # every key is cooling down: pick the one with the oldest cooldown
            key = min(self.keys, key=lambda k: self.cooldown_until.get(k, 0))
            self.usage[key] = self.usage.get(key, 0) + 1
            return key

    def mark_failure(self, key):
        with self.lock:
            f = self.failures.get(key, 0) + 1
            self.failures[key] = f
            if f >= self.max_failures:
                self.cooldown_until[key] = time.time() + self.cooldown_seconds
                self.failures[key] = 0

    def mark_success(self, key):
        with self.lock:
            self.failures[key] = 0

    def status(self):
        now = time.time()
        return {
            "total_keys": len(self.keys),
            "active_keys": sum(
                1 for k in self.keys if now >= self.cooldown_until.get(k, 0)
            ),
            "cooling_down_keys": sum(
                1 for k in self.keys if now < self.cooldown_until.get(k, 0)
            ),
            "current_index": self.idx,
            "usage": self.usage.copy(),
        }
