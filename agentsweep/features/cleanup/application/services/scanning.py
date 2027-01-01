import asyncio

from agentsweep.domain.models import Item, protect
from agentsweep.domain.snapshot import Snapshot, snapshot
from agentsweep.ports.interfaces import Cleaner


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
