import asyncio
import os
import stat
from collections.abc import Iterator
from copy import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from agentsweep.adapters.system import extended, linked, measure, mount_points, plain
from agentsweep.config import BROWSER_ROOTS, Config
from agentsweep.domain.models import Item, allow, now, protect, result
from agentsweep.domain.snapshot import check_cancelled, shared
from agentsweep.ports.interfaces import CommandRunner, FileSystem, ProcessTable

OUTPUTS = {".venv", "node_modules", ".next", "dist", "target"}
_NODE = (
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "bun.lock",
    "bun.lockb",
)
_PYTHON = ("uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock", "pylock.toml")


def generated(path):
    parent = path.parent
    match path.name:
        case "node_modules":
            return marker(parent, *_NODE)
        case ".venv":
            return marker(parent, *_PYTHON) and marker(path, "pyvenv.cfg")
        case ".next":
            return marker(
                parent,
                "package.json",
                "next.config.js",
                "next.config.mjs",
                "next.config.ts",
            )
        case "dist":
            return marker(
                parent, "package.json", "pyproject.toml", "setup.py", "vite.config.ts"
            )
        case "target":
            return marker(parent, "Cargo.toml", "pom.xml")
    return False


def marker(parent, *names):
    for name in names:
        p = parent / name
        try:
            info = os.lstat(extended(p))
        except FileNotFoundError:
            continue
        if linked(info):
            raise ValueError(f"Project marker is a link: {name}")
        if stat.S_ISREG(info.st_mode):
            return True
    return False


def discover(cfg: Config) -> tuple[Path, ...]:
    return shared((discover, cfg), lambda: tuple(_discover(cfg)))


def _discover(cfg: Config) -> Iterator[Path]:
    seen = set()
    mounts = mount_points()
    for root in cfg.roots:
        protected = tuple(
            r
            for r in (*cfg.protected, *BROWSER_ROOTS)
            if r.is_relative_to(root) or root.is_relative_to(r)
        )
        try:
            plain(root)
        except (FileNotFoundError, PermissionError, ValueError):
            continue
        pending = [root]
        while pending:
            check_cancelled()
            p = pending.pop()
            if p in seen or any(p.is_relative_to(r) for r in protected):
                continue
            seen.add(p)
            try:
                with os.scandir(extended(p)) as entries:
                    for e in entries:
                        if not e.is_dir(follow_symlinks=False) or linked(
                            e.stat(follow_symlinks=False)
                        ):
                            continue
                        sub = p / e.name
                        if sub in mounts:
                            continue
                        if e.name == ".git" or e.name in OUTPUTS:
                            yield sub
                        elif not e.name.startswith(".agentsweep-"):
                            pending.append(sub)
            except (PermissionError, FileNotFoundError):
                continue


_ORIGIN = "refs/remotes/origin/"


def delete_branch(cmd: CommandRunner, repo: Path, ref: str) -> None:
    git(cmd, repo, "branch", "-D", "--", ref.removeprefix("refs/heads/"))


def git(cmd: CommandRunner, repo: Path, *args: str, ok=(0,)) -> str:
    return cmd.run(
        "git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        f"core.hooksPath={os.devnull}",
        "-c",
        "core.longpaths=true",
        "-C",
        str(repo),
        *args,
        ok=ok,
    )


def merged(cmd: CommandRunner, repo: Path) -> tuple[str, frozenset[str]]:
    return shared((merged, cmd, repo), lambda: _merged(cmd, repo))


def _merged(cmd: CommandRunner, repo: Path) -> tuple[str, frozenset[str]]:
    head = _ORIGIN + "HEAD"
    usual_defaults = (_ORIGIN + "main", _ORIGIN + "master")
    found = git(
        cmd,
        repo,
        "for-each-ref",
        "--format=%(refname) %(symref)",
        head,
        *usual_defaults,
    )
    refs = {}
    for line in found.splitlines():
        name, _, link = line.partition(" ")
        refs[name] = link
    default_without_head = next((ref for ref in usual_defaults if ref in refs), "")
    target = refs.get(head) or default_without_head
    if not target.startswith(_ORIGIN):
        return "", frozenset()
    names = git(
        cmd,
        repo,
        "for-each-ref",
        "--merged",
        target,
        "--format=%(refname)",
        "refs/heads",
    )
    local_default = local(target)
    return target, frozenset(names.split()) - {local_default}


def local(target: str) -> str:
    return "refs/heads/" + target.removeprefix(_ORIGIN)


def _repo_for(p, roots):
    for parent in p.parents:
        if not any(parent.is_relative_to(root) for root in roots):
            break
        if (parent / ".git").exists():
            plain(parent / ".git")
            return parent


def activity(cmd: CommandRunner, repo: Path, roots: tuple[Path, ...]) -> datetime:
    return shared((activity, cmd, repo, roots), lambda: _activity(cmd, repo, roots))


def _activity(cmd: CommandRunner, repo: Path, roots: tuple[Path, ...]) -> datetime:
    index = Path(
        git(
            cmd, repo, "rev-parse", "--path-format=absolute", "--git-path", "index"
        ).strip()
    )
    if not any(index.is_relative_to(root) for root in roots):
        raise ValueError("Git index outside the project roots")
    plain(index)
    latest = index.stat().st_mtime
    checked = set()
    for record in git(cmd, repo, "ls-files", "-v", "-z").split("\0"):
        check_cancelled()
        if not record:
            continue
        if not record.startswith("H "):
            raise ValueError("Git index contains conflicts or hidden files")
        rel = Path(record[2:])
        if OUTPUTS.intersection(rel.parts[:-1]):
            continue
        path = repo / rel
        if not path.is_relative_to(repo) or ".." in rel.parts:
            raise ValueError("Unsafe Git path")
        try:
            if path.parent not in checked:
                plain(path.parent)
                checked.add(path.parent)
            s = os.lstat(extended(path))
            if not linked(s):
                latest = max(latest, s.st_mtime)
        except FileNotFoundError:
            raise ValueError("Tracked file missing") from None
    return datetime.fromtimestamp(latest, UTC)


def day_count(days: int) -> str:
    return "1 day" if days == 1 else f"{days} days"


def old_enough(date, days):
    return date <= now() - timedelta(days=days)


class Base:
    id: str

    def __init__(
        self, cfg: Config, fs: FileSystem, processes: ProcessTable, cmd: CommandRunner
    ):
        self.cfg = cfg
        self.fs = fs
        self.processes = processes
        self.cmd = cmd

    def error(self, path, exc):
        return Item(
            category=self.id,
            path=str(path),
            verdict=protect(str(exc) or type(exc).__name__),
        )

    async def scan(self):
        for item in await asyncio.to_thread(self.collect):
            yield item

    def verify_sync(self, item):
        if not item.verdict.allowed or item.category != self.id:
            return protect("Item is protected")
        try:
            new = self.refresh(item)
            if not new.verdict.allowed:
                return new.verdict
            if (item.fingerprint, item.activity, item.size, item.shared) != (
                new.fingerprint,
                new.activity,
                new.size,
                new.shared,
            ):
                return protect("Changed since the scan")
            return new.verdict
        except StopIteration:
            return protect("No longer present")
        except Exception as exc:
            return protect(str(exc) or type(exc).__name__)

    def refresh(self, item):
        return next(
            i for i in self.collect() if i.path == item.path and i.tool == item.tool
        )

    async def verify(self, item):
        return await asyncio.to_thread(self.verify_sync, item)

    async def clean(self, item):
        return await asyncio.to_thread(self.execute, item)


def _generated_or_unreadable(path: Path) -> bool:
    try:
        return generated(path)
    except (OSError, ValueError):
        return True


class Folder(Base):
    names: frozenset[str]

    @property
    def roots(self):
        return self.cfg.roots

    def candidates(self):
        for p in discover(self.cfg):
            if p.name in self.names and _generated_or_unreadable(p):
                yield p, None

    def collect(self):
        items = []
        for p, repo in self.candidates():
            try:
                items.append(self.inspect(p, repo))
            except Exception as e:
                items.append(self.error(p, e))
        return items

    def refresh(self, item):
        return self.inspect(Path(item.path), item.repo)

    def inspect(self, p, repo):
        self.fs.check(p, self.roots)
        tree = measure(p, worktree=self.id == "worktrees")
        item = Item(
            category=self.id,
            path=str(p),
            size=tree.size,
            shared=tree.shared,
            fingerprint=tree.fingerprint,
            repo=repo,
            verdict=protect("Pending review"),
        )
        try:
            date, verdict, extra = self.criteria(p, repo, tree)
            if tree.risk:
                verdict = protect(tree.risk)
            return replace(
                item,
                activity=date,
                verdict=verdict,
                fingerprint=tree.fingerprint + extra,
            )
        except Exception as e:
            return replace(item, verdict=protect(str(e) or type(e).__name__))

    def criteria(self, p, repo, tree):
        if p.name not in self.names or not generated(p):
            raise ValueError("Missing project markers")
        repo = _repo_for(p, self.cfg.roots)
        if not repo:
            raise ValueError("Cannot determine project activity without Git")
        rel = p.relative_to(repo).as_posix()
        if git(self.cmd, repo, "--literal-pathspecs", "ls-files", "-z", "--", rel):
            raise ValueError("Contains tracked files")
        if self.id == "builds" and not git(
            self.cmd, repo, "check-ignore", "--", rel + "/", ok=(0, 1)
        ):
            raise ValueError("Git does not ignore this folder")
        date = activity(self.cmd, repo, self.cfg.roots)
        days = getattr(self.cfg.max_age_days, self.id)
        if not old_enough(date, days):
            return (
                date,
                protect(f"Project active within the last {day_count(days)}"),
                "",
            )
        if self.processes.busy(p.parent):
            return date, protect("A process is using this project"), ""
        return (
            date,
            allow(f"Project inactive for at least {day_count(days)}"),
            str(repo),
        )

    def move(self, p, tmp, item):
        if os.path.lexists(extended(tmp)):
            raise FileExistsError(f"Destination already exists: {tmp}")
        os.rename(extended(p), extended(tmp))

    def dispose(self, tmp, item) -> str | None:
        self.fs.remove(tmp)

    def execute(self, item):
        p = Path(item.path)
        tmp = p.with_name(".agentsweep-" + uuid4().hex)
        self.fs.check(p, self.roots)
        self.move(p, tmp, item)
        try:
            self.fs.check(tmp, self.roots)
            tree = measure(tmp, worktree=self.id == "worktrees")
            if not item.fingerprint.startswith(tree.fingerprint) or tree.risk:
                raise ValueError("Folder changed during rename")
            reason = self.dispose(tmp, item)
        except Exception as exc:
            if tmp.exists():
                try:
                    self.move(tmp, p, item)
                except Exception as rollback:
                    raise RuntimeError(
                        f"{exc}. Restore failed, see {tmp} ({rollback})"
                    ) from exc
            raise
        return result(item, True, reason or "Removed")
