import os
import threading
import time


class KeyRing:
    """Round-robin rotation with automatic failover.

    - Keys are used one after another (key1, key2, ..., keyN, key1, ...).
    - When a key fails (401/402/403/429/5xx/network error) it is skipped and the
      next healthy key is used immediately.
    - Repeated failures put a key into a short cooldown so dead or exhausted
      keys stop wasting request time; the ring still loops back to key1 after keyN.

    Keys come from OPENROUTER_API_KEYS (comma separated). A single
    OPENROUTER_API_KEY is also accepted.
    """

    def __init__(self, env_names=("OPENROUTER_API_KEYS", "OPENROUTER_API_KEY"), numbered_prefix=None):
        raw = ",".join(os.environ.get(n, "") or "" for n in env_names)
        # optional numbered vars too: PREFIX_1, PREFIX_2, ... (handy when adding keys one by one in Railway)
        if numbered_prefix:
            for name in sorted(os.environ, key=lambda n: (len(n), n)):
                if name.startswith(numbered_prefix + "_") and name[len(numbered_prefix) + 1:].isdigit():
                    raw += "," + (os.environ.get(name) or "")
        seen, keys = set(), []
        for k in raw.replace("\n", ",").replace(";", ",").split(","):
            k = k.strip()
            if k and k not in seen:  # de-duplicate, keep order
                seen.add(k)
                keys.append(k)
        self.keys = keys
        self.lock = threading.Lock()
        self.idx = 0
        self.failures = {}
        self.cooldown_until = {}
        self.usage = {}
        self.cooldown_seconds = int(os.environ.get("KEY_COOLDOWN_SECONDS", "30"))
        self.max_failures = int(os.environ.get("KEY_MAX_FAILURES", "2"))

    def add(self, key):
        """Add a key at runtime (in memory). Returns True if it was new."""
        key = (key or "").strip()
        with self.lock:
            if not key or key in self.keys:
                return False
            self.keys.append(key)
            return True

    def remove(self, suffix):
        """Remove the key whose last characters match `suffix` (min 4 chars). Returns True if removed."""
        suffix = (suffix or "").strip()
        if len(suffix) < 4:
            return False
        with self.lock:
            matches = [k for k in self.keys if k.endswith(suffix)]
            if len(matches) != 1:
                return False
            self.keys.remove(matches[0])
            self.idx = self.idx % len(self.keys) if self.keys else 0
            return True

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
                key = self.keys[self.idx % n]
                self.idx = (self.idx % n + 1) % n
                if time.time() < self.cooldown_until.get(key, 0):
                    continue
                self.usage[key] = self.usage.get(key, 0) + 1
                return key
            # every key is cooling down: pick the one whose cooldown ends first
            key = min(self.keys, key=lambda k: self.cooldown_until.get(k, 0))
            self.usage[key] = self.usage.get(key, 0) + 1
            return key

    def mark_failure(self, key, hard=False, cooldown=None):
        """Record a failure. hard=True (e.g. 401/402/429) starts the cooldown at once.

        ``cooldown`` (seconds) overrides the default, e.g. a Cloudflare account that
        used up its daily free quota can rest for an hour instead of 30 seconds.
        """
        with self.lock:
            f = self.failures.get(key, 0) + 1
            self.failures[key] = f
            if hard or f >= self.max_failures:
                self.cooldown_until[key] = time.time() + (cooldown or self.cooldown_seconds)
                self.failures[key] = 0

    def mark_success(self, key):
        with self.lock:
            self.failures[key] = 0

    @staticmethod
    def _label(key):
        # never expose real keys, not even in /v1/status
        return f"...{key[-4:]}" if len(key) >= 8 else "***"

    def status(self):
        now = time.time()
        return {
            "total_keys": len(self.keys),
            "active_keys": sum(1 for k in self.keys if now >= self.cooldown_until.get(k, 0)),
            "cooling_down_keys": sum(1 for k in self.keys if now < self.cooldown_until.get(k, 0)),
            "current_index": self.idx,
            "usage": {self._label(k): v for k, v in self.usage.items()},
        }
