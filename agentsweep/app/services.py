import asyncio
import json
from copy import replace
from pathlib import Path

from agentsweep.domain.models import Item, Report, now, protect, result
from agentsweep.domain.snapshot import Snapshot, snapshot
from agentsweep.paths import LOG
from agentsweep.ports.interfaces import Cleaner, FileSystem


class InvalidSelection(ValueError):
    def __init__(self):
        super().__init__("Ungültige oder veraltete Auswahl")


class ProtectedEntry(ValueError):
    def __init__(self):
        super().__init__("Geschützter Eintrag")


class ScanService:
    def __init__(self, cleaners: list[Cleaner]):
        self.cleaners = {c.id: c for c in cleaners}
        self.items = {}

    async def scan(self, categories=None):
        self.items = {}
        session = Snapshot()
        token = snapshot.set(session)
        try:
            tasks = [
                asyncio.create_task(self._scan_category(self.cleaners[k]))
                for k in categories or self.cleaners
            ]
        finally:
            snapshot.reset(token)
        complete = False
        try:
            for task in asyncio.as_completed(tasks):
                category, items = await task
                items_by_id = {i.id: i for i in items}
                self.items.update(items_by_id)
                yield category, items
            complete = True
        finally:
            if not complete:
                session.stopped.set()
                for task in tasks:
                    task.cancel()
                self.items = {}

    async def _scan_category(self, c):
        try:
            items = [item async for item in c.scan()]
        except Exception as exc:
            items = [
                Item(
                    category=c.id,
                    path=c.id,
                    verdict=protect(str(exc) or type(exc).__name__),
                )
            ]
        return c.id, sorted(items, key=lambda i: -i.size)


def unique(items):
    paths = {
        Path(i.path)
        for i in items
        if i.category in {"worktrees", "deps", "builds", "browser_profiles", "crx"}
    }
    return [
        i for i in items if not any(parent in paths for parent in Path(i.path).parents)
    ]


class CleanService:
    def __init__(self, scan: ScanService, fs: FileSystem, log=LOG):
        self.scan = scan
        self.fs = fs
        self.log = log

    async def clean(self, ids):
        scanned = self.scan.items
        if not ids or len(ids) != len(set(ids)) or not set(ids) <= scanned.keys():
            raise InvalidSelection
        selected = [scanned[k] for k in ids]
        if not all(i.verdict.allowed for i in selected):
            raise ProtectedEntry
        self.scan.items = {}
        results = []
        log_folder = self.log.parent
        log_folder.mkdir(exist_ok=True, parents=True)
        start = self.fs.free()
        with self.log.open("a", encoding="utf-8") as log:
            for item in unique(selected):
                cleaner: Cleaner = self.scan.cleaners[item.category]
                before = self.fs.free()
                try:
                    verdict = await cleaner.verify(item)
                    if verdict.allowed:
                        outcome = await cleaner.clean(item)
                    else:
                        outcome = result(item, False, verdict.reason)
                except Exception as exc:
                    outcome = result(item, False, str(exc) or type(exc).__name__)
                outcome = replace(outcome, gained=self.fs.free() - before)
                line = {
                    "time": now().isoformat(),
                    "path": item.path,
                    "category": item.category,
                    "size": item.size,
                    "shared": item.shared,
                    "reason": item.verdict.reason,
                    "result": outcome.model_dump(),
                }
                log.write(json.dumps(line, ensure_ascii=False) + "\n")
                log.flush()
                results.append(outcome)
        free = self.fs.free()
        return Report(results=tuple(results), gained=free - start, free=free)
