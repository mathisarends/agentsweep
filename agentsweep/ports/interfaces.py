from collections.abc import AsyncIterator
from pathlib import Path
from typing import Protocol

from agentsweep.domain.models import CleanResult, Item, Verdict


class Cleaner(Protocol):
    id: str

    def scan(self) -> AsyncIterator[Item]: ...
    async def verify(self, item: Item) -> Verdict: ...
    async def clean(self, item: Item) -> CleanResult: ...


class FileSystem(Protocol):
    def check(
        self,
        path: Path,
        roots: tuple[Path, ...],
        *,
        allow_root: bool = False,
        file: bool = False,
    ) -> None: ...
    def remove(self, path: Path) -> None: ...
    def free(self) -> int: ...


class ProcessTable(Protocol):
    def busy(self, path: Path, *, browser: bool = False) -> bool: ...


class CommandRunner(Protocol):
    def run(
        self, *args: str, ok: tuple[int, ...] = (0,), timeout_seconds: int = 60
    ) -> str: ...
