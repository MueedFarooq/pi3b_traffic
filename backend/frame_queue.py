"""Bounded frame queue that drops the oldest frame when full (keeps latency flat)."""
import threading
from collections import deque


class DropOldestQueue:
    def __init__(self, maxsize=2):
        self._dq = deque()
        self._max = max(1, maxsize)
        self._cv = threading.Condition()
        self._closed = False
        self.dropped = 0

    def put(self, item):
        with self._cv:
            if len(self._dq) >= self._max:
                self._dq.popleft()
                self.dropped += 1
            self._dq.append(item)
            self._cv.notify()

    def get(self, timeout=1.0):
        """Return the next item, or None on timeout / close."""
        with self._cv:
            if not self._dq and not self._closed:
                self._cv.wait(timeout)
            return self._dq.popleft() if self._dq else None

    def close(self):
        with self._cv:
            self._closed = True
            self._cv.notify_all()

    @property
    def closed(self):
        return self._closed

    def __len__(self):
        return len(self._dq)
