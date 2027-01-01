import asyncio
import json
from pathlib import Path

from agentsweep.features.cleanup.application import Cleanup
from agentsweep.features.history.domain import HistoryEntry

from .errors import HistoryUnreadable

_MAX_BYTES = 1024 * 1024
_MAX_ENTRIES = 100


class HistoryService:
    def __init__(self, cleanup: Cleanup):
        self._cleanup = cleanup

    async def recent(self) -> list[HistoryEntry]:
        try:
            return await asyncio.to_thread(_recent, self._cleanup.log)
        except OSError as exc:
            raise HistoryUnreadable from exc


def _recent(log: Path) -> list[HistoryEntry]:
    try:
        with log.open("rb") as stream:
            stream.seek(max(0, stream.seek(0, 2) - _MAX_BYTES))
            lines = stream.read().splitlines()
    except FileNotFoundError:
        return []
    entries = []
    for line in reversed(lines):
        try:
            entries.append(_entry(json.loads(line)))
        except (ValueError, KeyError, TypeError):
            continue
        if len(entries) == _MAX_ENTRIES:
            break
    return entries


def _entry(row) -> HistoryEntry:
    return HistoryEntry(
        time=row["time"],
        path=row["path"],
        category=row["category"],
        size=row["size"],
        success=row["result"]["success"],
        reason=row["result"]["reason"],
    )
