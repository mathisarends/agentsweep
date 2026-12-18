"""Share expensive reads across scan modules, never with cleanup."""

from concurrent.futures import Future
from contextvars import ContextVar
from functools import wraps
from threading import Lock

snapshot = ContextVar("scan_snapshot", default=None)


class Snapshot:
    def __init__(self):
        self.lock = Lock()
        self.pending = {}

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


def during_scan(fn):
    @wraps(fn)
    def read(*args, **kwargs):
        current = snapshot.get()
        if current is None:
            return fn(*args, **kwargs)
        return current.read(
            (fn, args, tuple(kwargs.items())), lambda: fn(*args, **kwargs)
        )

    return read
