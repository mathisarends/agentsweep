from collections.abc import Iterator
from pathlib import Path

from agentsweep.domain.snapshot import shared
from agentsweep.ports.interfaces import CommandRunner

from .base import (
    OUTPUTS,
    Folder,
    activity,
    allow,
    discover,
    generated,
    git,
    old_enough,
    plain,
    protect,
)

type _Record = tuple[Path, dict[str, str]]


def _linked_worktrees(cmd: CommandRunner, repo: Path) -> tuple[_Record, ...]:
    return shared(
        (_linked_worktrees, cmd, repo), lambda: tuple(_read_linked_worktrees(cmd, repo))
    )


def _read_linked_worktrees(cmd: CommandRunner, repo: Path) -> Iterator[_Record]:
    raw = git(cmd, repo, "worktree", "list", "--porcelain", "-z")
    main, *linked = raw.split("\0\0")
    repo_found_by_git = Path(main.split("\0", 1)[0].removeprefix("worktree "))
    if repo_found_by_git != repo:
        return
    for record in linked:
        if not record:
            continue
        data = {}
        for line in record.split("\0"):
            key, _, value = line.partition(" ")
            data[key] = value
        yield Path(data["worktree"]), data


_PY_CACHES = {".pytest_cache", ".mypy_cache", ".ruff_cache"}


def _tagged_cache(path):
    tag = path / "CACHEDIR.TAG"
    try:
        plain(tag)
        with tag.open("rb") as stream:
            return stream.read(43) == b"Signature: 8a477f597d28d172789f06886806bc55"
    except FileNotFoundError:
        return False


class Worktrees(Folder):
    id = "worktrees"

    def collect(self):
        items = []
        for entry in discover(self.cfg):
            if entry.name != ".git":
                continue
            repo = entry.parent
            try:
                registrations = entry / "worktrees"
                try:
                    plain(registrations)
                except FileNotFoundError:
                    continue
                for p, _data in _linked_worktrees(self.cmd, repo):
                    try:
                        items.append(self.inspect(p, repo))
                    except Exception as exc:
                        items.append(self.error(p, exc))
            except Exception as exc:
                items.append(self.error(repo, exc))
        return items

    def state(self, p, repo):
        plain(repo / ".git")
        plain(p / ".git")
        data = next(
            (d for path, d in _linked_worktrees(self.cmd, repo) if p == path), None
        )
        if not data or "prunable" in data:
            raise ValueError("Worktree nicht registriert")
        if "locked" in data:
            raise ValueError("Worktree gesperrt")
        if "detached" in data or not data.get("branch", "").startswith("refs/heads/"):
            raise ValueError("Detached HEAD ohne aktiven Branch")
        head = data["HEAD"]
        if git(self.cmd, repo, "rev-parse", "--verify", data["branch"]).strip() != head:
            raise ValueError("Commit nicht über Branch erreichbar")
        if (
            Path(
                git(
                    self.cmd,
                    p,
                    "rev-parse",
                    "--path-format=absolute",
                    "--git-common-dir",
                ).strip()
            )
            != repo / ".git"
        ):
            raise ValueError("Worktree gehört zu einem anderen Repository")
        return head + data["branch"]

    def status(self, p):
        changes = git(
            self.cmd,
            p,
            "status",
            "--porcelain=v1",
            "-z",
            "--untracked-files=all",
            "--ignore-submodules=none",
        )
        if changes:
            raise ValueError(
                f"{changes.count(chr(0))} geänderte oder unversionierte Dateien"
            )
        known = {}
        ignored = git(
            self.cmd, p, "ls-files", "--others", "--ignored", "--exclude-standard", "-z"
        )
        for name in ignored.split("\0"):
            if not name:
                continue
            path = p / name
            if not path.is_relative_to(p) or ".." in path.parts:
                raise ValueError("Unbekannte ignorierte Datei")
            if path.parent.name == "__pycache__" and path.suffix == ".pyc":
                continue
            parent = p
            for component in path.relative_to(p).parts[:-1]:
                parent = parent / component
                if component in OUTPUTS or component in _PY_CACHES:
                    if parent not in known:
                        known[parent] = (
                            _tagged_cache(parent)
                            if component in _PY_CACHES
                            else generated(parent)
                        )
                    if known[parent]:
                        break
            else:
                raise ValueError(f"Ignorierte Datei {name}")

    def criteria(self, p, repo, tree):
        if tree.links:
            raise ValueError("Verknüpfungen im Worktree")
        state = self.state(p, repo)
        date = activity(self.cmd, p, self.cfg.roots)
        try:
            self.status(p)
        except ValueError as exc:
            return date, protect(str(exc)), state
        days = self.cfg.max_age_days.worktrees
        if not old_enough(date, days):
            return date, protect(f"In den letzten {days} Tagen aktiv"), state
        if self.processes.busy(p):
            return date, protect("Prozess verwendet den Worktree"), state
        return (
            date,
            allow(f"Sauber, Branch bleibt erhalten, seit {days} Tagen inaktiv"),
            state,
        )

    def move(self, p, tmp, item):
        git(self.cmd, item.repo, "worktree", "move", str(p), str(tmp))

    def dispose(self, tmp, item):
        if not item.fingerprint.endswith(self.state(tmp, item.repo)):
            raise ValueError("Branch hat sich geändert")
        self.status(tmp)
        git(self.cmd, item.repo, "worktree", "remove", str(tmp))
