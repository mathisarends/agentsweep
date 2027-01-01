import json
from copy import replace
from pathlib import Path

from agentsweep.domain.models import Report, now, result
from agentsweep.features.cleanup.application.errors import (
    InvalidSelection,
    ProtectedEntry,
)
from agentsweep.paths import LOG
from agentsweep.ports.interfaces import Cleaner, FileSystem

from .scanning import ScanService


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

    def free(self) -> int:
        return self.fs.free()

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
