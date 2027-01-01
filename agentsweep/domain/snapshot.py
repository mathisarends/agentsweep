"""Share expensive reads across scan modules, never with cleanup."""

import asyncio
from collections.abc import Callable, Hashable
from concurrent.futures import Future
from contextvars import ContextVar
from threading import Event, Lock


class Snapshot:
    def __init__(self):
        self.lock = Lock()
        self.pending: dict[Hashable, Future] = {}
        self.stopped = Event()


snapshot: ContextVar[Snapshot | None] = ContextVar("scan_snapshot", default=None)


def check_cancelled():
    """Worker threads outlive a cancelled asyncio.to_thread unless they cooperate."""
    current: Snapshot | None = snapshot.get()
    if current and current.stopped.is_set():
        raise asyncio.CancelledError


def shared[T](key: Hashable, load: Callable[[], T]) -> T:
    """Load once per scan. Outside a scan every call reads the current state."""
    current: Snapshot | None = snapshot.get()
    if current is None:
        return load()
    check_cancelled()
    with current.lock:
        first = key not in current.pending
        if first:
            current.pending[key] = Future()
        future = current.pending[key]
    if first:
        try:
            future.set_result(load())
        except BaseException as exc:
            future.set_exception(exc)
            raise
    return future.result()
