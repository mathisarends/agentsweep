from datetime import UTC, datetime
from pathlib import Path

from .base import (
    Base,
    Item,
    allow,
    delete_branch,
    discover,
    git,
    local,
    merged,
    plain,
    protect,
    result,
)
from .worktrees import listing


def tracks_origin(store: Path) -> bool:
    """Fixtures and package caches hold many repositories that never fetched."""
    if (store / "refs/remotes/origin").is_dir() or (store / "reftable").is_dir():
        return True
    try:
        return b" refs/remotes/origin/" in (store / "packed-refs").read_bytes()
    except OSError:
        return False


class Branches(Base):
    id = "branches"

    def collect(self):
        items = []
        for entry in discover(self.cfg):
            # Starting Git for every such folder can take minutes.
            if entry.name != ".git" or not tracks_origin(entry):
                continue
            try:
                items += self.inspect(entry.parent)
            except Exception as exc:
                items.append(self.error(entry.parent, exc))
        return items

    def inspect(self, repo: Path) -> list[Item]:
        plain(repo / ".git")
        worktrees = listing(self.cmd, repo)
        if not worktrees:
            return []
        target, contained = merged(self.cmd, repo)
        # Without origin nothing tells finished work from work in progress.
        if not target:
            return []
        used = {data["branch"]: path for path, data in worktrees if "branch" in data}
        name = target.removeprefix("refs/remotes/")
        items = []
        for line in git(
            self.cmd,
            repo,
            "for-each-ref",
            "--format=%(objectname) %(committerdate:unix) %(refname)",
            "refs/heads",
        ).splitlines():
            head, date, ref = line.split(" ", 2)
            if ref == local(target):
                continue
            if ref in used:
                verdict = protect(f"In {used[ref]} ausgecheckt")
            elif ref in contained:
                verdict = allow(f"Vollständig in {name} enthalten")
            else:
                verdict = protect(f"Nicht in {name} enthalten")
            items.append(
                Item(
                    category=self.id,
                    path=f"{repo} · {ref.removeprefix('refs/heads/')}",
                    tool=ref,
                    repo=repo,
                    activity=datetime.fromtimestamp(int(date), UTC),
                    fingerprint=head,
                    verdict=verdict,
                )
            )
        return items

    def refresh(self, item):
        return next(i for i in self.inspect(item.repo) if i.tool == item.tool)

    def execute(self, item):
        delete_branch(self.cmd, item.repo, item.tool)
        return result(item, True, f"Branch gelöscht ({item.fingerprint[:7]})")
