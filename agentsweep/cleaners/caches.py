from datetime import UTC, datetime
from pathlib import Path

from .base import Base, Item, allow, measure, protect, result

TOOLS = {
    "uv": (("cache", "dir"), ("cache", "prune")),
    "npm": (("config", "get", "cache"), ("cache", "clean", "--force")),
    "pnpm": (("store", "path"), ("store", "prune")),
}


class Caches(Base):
    id = "caches"

    def path(self, tool):
        raw = self.cmd.run(tool, *TOOLS[tool][0]).strip()
        if not raw or len(raw.splitlines()) != 1:
            raise ValueError("Cache-Pfad unbekannt")
        p = Path(raw)
        self.fs.check(p, self.cfg.cache_dirs, allow_root=True)
        if tool == "npm":
            # npm cache clean targets the content-addressed cache, not _npx.
            p = p / "_cacache"
            self.fs.check(p, self.cfg.cache_dirs)
        return p

    def inspect(self, tool):
        path = self.path(tool)
        tree = measure(path)
        verdict = allow(" ".join((tool, *TOOLS[tool][1])) + " · Größe vor Bereinigung")
        if tree.links:
            verdict = protect("Verknüpfungen im Cache")
        elif tree.risk:
            verdict = protect(tree.risk)
        return Item(
            category=self.id,
            path=str(path),
            tool=tool,
            verdict=verdict,
            size=tree.size,
            shared=tree.shared,
            activity=datetime.fromtimestamp(tree.latest, UTC),
            fingerprint=tree.fingerprint,
        )

    def collect(self):
        items = []
        for tool in TOOLS:
            try:
                items.append(self.inspect(tool))
            except Exception as exc:
                items.append(self.error(tool, exc))
        return items

    def refresh(self, item):
        return self.inspect(item.tool)

    def execute(self, item):
        if self.path(item.tool) != Path(item.path):
            raise ValueError("Cache-Pfad geändert")
        self.cmd.run(item.tool, *TOOLS[item.tool][1], timeout=1800)
        return result(item, True, f"{item.tool} bereinigt")
