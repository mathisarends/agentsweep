import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from pathlib import Path

from agentsweep.config import Config
from agentsweep.domain.models import Item, Report
from agentsweep.features.cleanup.application.errors import Busy
from agentsweep.features.cleanup.application.ports import CleanupBuilder

from .cleaning import CleanService
from .scanning import ScanService


class Cleanup:
    _scanner: ScanService
    _cleaner: CleanService

    def __init__(self, build: CleanupBuilder, config: Config):
        self._build = build
        self._running = asyncio.Lock()
        self.configure(config)

    def configure(self, config: Config) -> None:
        scanner, cleaner = self._build(config)
        self._scanner = scanner
        self._cleaner = cleaner
        self.config = config

    @property
    def categories(self) -> list[str]:
        return list(self._scanner.cleaners)

    @property
    def log(self) -> Path:
        return self._cleaner.log

    def free(self) -> int:
        return self._cleaner.free()

    async def scan(self) -> AsyncGenerator[tuple[str, list[Item]]]:
        if self._running.locked():
            raise Busy
        await self._running.acquire()
        return self._batches()

    async def _batches(self) -> AsyncGenerator[tuple[str, list[Item]]]:
        complete = False
        try:
            async with aclosing(self._scanner.scan()) as batches:
                async for batch in batches:
                    yield batch
            complete = True
        finally:
            if not complete:
                self._scanner.items = {}
            self._running.release()

    async def clean(self, ids: list[str]) -> Report:
        if self._running.locked():
            raise Busy
        async with self._running:
            return await self._cleaner.clean(ids)

    @asynccontextmanager
    async def paused(self, *, grace_seconds: float) -> AsyncGenerator[None]:
        try:
            await asyncio.wait_for(self._running.acquire(), timeout=grace_seconds)
        except TimeoutError as exc:
            raise Busy from exc
        try:
            yield
        finally:
            self._running.release()
