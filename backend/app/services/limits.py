"""Keeps one person, or one program, from asking too much. In memory, which works because Folio
runs as one process; a restart starts the counts again."""
import os
import threading
import time

from flask import request


class GuessLimit:
    """Allows `limit` tries for each key in `window` seconds."""

    def __init__(self, limit, window):
        self.limit, self.window = limit, window
        self.lock, self.tries = threading.Lock(), {}

    def allow(self, key):
        """Counts a try, and says whether it may go ahead."""
        now = time.monotonic()
        with self.lock:
            self.tries = {k: v for k, v in self.tries.items() if now - v[1] < self.window}
            count, since = self.tries.get(key, (0, now))
            if count >= self.limit:
                return False
            self.tries[key] = (count + 1, since)
            return True

    def forget(self, key):
        with self.lock:
            self.tries.pop(key, None)


def client_address():
    """Where a request comes from. Render is behind Cloudflare, which always writes this header
    itself. X-Forwarded-For is not used, because anyone can send a made-up one."""
    if os.getenv("RENDER"):
        return request.headers.get("CF-Connecting-IP") or request.remote_addr
    return request.remote_addr
