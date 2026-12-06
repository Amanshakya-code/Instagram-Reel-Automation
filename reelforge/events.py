"""Tiny pub/sub bus. The pipeline publishes; the dashboard streams to browsers over SSE."""
from __future__ import annotations

import json
import queue
import threading
import time

_subs: list[queue.Queue] = []
_lock = threading.Lock()


def subscribe() -> queue.Queue:
    q: queue.Queue = queue.Queue(maxsize=1000)
    with _lock:
        _subs.append(q)
    return q


def unsubscribe(q: queue.Queue):
    with _lock:
        if q in _subs:
            _subs.remove(q)


def publish(kind: str, **data):
    msg = json.dumps({"kind": kind, "ts": time.time(), **data}, default=str)
    with _lock:
        for q in list(_subs):
            try:
                q.put_nowait(msg)
            except queue.Full:
                pass
