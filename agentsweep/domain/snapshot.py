"""Share expensive reads across scan modules, never with cleanup."""

import asyncio
from concurrent.futures import Future
from contextvars import ContextVar
from functools import wraps
from threading import Event, Lock

snapshot = ContextVar("scan_snapshot", default=None)


class Snapshot:
    def __init__(self):
        self.lock = Lock()
        self.pending = {}
        self.stopped = Event()

    def read(self, key, fn):
        with self.lock:
            first = key not in self.pending
            if first:
                self.pending[key] = Future()
            future = self.pending[key]
        if first:
            try:
                future.set_result(fn())
            except BaseException as exc:
                future.set_exception(exc)
                raise
        return future.result()


def check_cancelled():
    """Worker threads outlive a cancelled asyncio.to_thread unless they cooperate."""
    current = snapshot.get()
    if current and current.stopped.is_set():
        raise asyncio.CancelledError


def during_scan(fn):
    @wraps(fn)
    def read(*args, **kwargs):
        current = snapshot.get()
        if current is None:
            return fn(*args, **kwargs)
        check_cancelled()
        return current.read(
            (fn, args, tuple(kwargs.items())), lambda: fn(*args, **kwargs)
        )

    return read
