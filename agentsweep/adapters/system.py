import os
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass
from hashlib import blake2b
from pathlib import Path
from time import monotonic
from unicodedata import normalize

import psutil

from agentsweep.config import Config
from agentsweep.domain.snapshot import check_cancelled, shared, snapshot
from agentsweep.paths import BROWSER_ROOTS, CONFIG, LOG, MACOS, VOLUME, WINDOWS


def extended(p: Path):
    return "\\\\?\\" + str(p) if WINDOWS else str(p)


def linked(s):
    if WINDOWS:
        return bool(s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    return stat.S_ISLNK(s.st_mode)


def overlap(a: Path, b: Path):
    # Most macOS volumes ignore case and Unicode normalization differences
    # even though pathlib's POSIX comparisons are case sensitive.
    if MACOS:
        a = Path(normalize("NFD", str(a)).casefold())
        b = Path(normalize("NFD", str(b)).casefold())
    return a.is_relative_to(b) or b.is_relative_to(a)


def mount_points() -> frozenset[Path]:
    # A Linux bind mount may have the very same device ID as its parent.
    if WINDOWS:
        return frozenset()
    return shared(
        mount_points,
        lambda: frozenset(Path(p.mountpoint) for p in psutil.disk_partitions(all=True)),
    )


def plain(p: Path):
    if (
        not p.is_absolute()
        or ".." in p.parts
        or (
            WINDOWS
            and (
                len(p.drive) != 2
                or any(c.endswith((" ", ".")) or ":" in c for c in p.parts[1:])
            )
        )
    ):
        raise ValueError(f"Unsicherer Pfad {p}")
    for parent in (*reversed(p.parents), p):
        if linked(os.lstat(extended(parent))):
            raise ValueError(f"Verknüpfung im Pfad {parent}")
    if p.resolve(strict=True) != p:
        raise ValueError(f"Abweichender Zielpfad {p}")


@dataclass
class Tree:
    size: int = 0
    shared: int = 0
    latest: float = 0
    fingerprint: str = ""
    risk: str = ""
    links: bool = False


def measure(p: Path, *, worktree: bool = False) -> Tree:
    """Fingerprint every entry, including directory identity, without following reparse points."""
    return shared((measure, p, worktree), lambda: _measure(p, worktree))


def _measure(p: Path, worktree: bool) -> Tree:
    total = Tree()
    digest = blake2b()
    device = os.lstat(extended(p)).st_dev

    def visit(path: str, rel: str):
        check_cancelled()
        s = os.lstat(path)
        if linked(s):
            raise ValueError("Ordner wurde durch eine Verknüpfung ersetzt")
        if not WINDOWS and (s.st_dev != device or s.st_uid != os.geteuid()):
            raise ValueError("Anderer Eigentümer oder eingebundener Datenträger")
        digest.update(
            os.fsencode(
                str((rel, s.st_ino, 0 if worktree and not rel else s.st_mtime_ns))
            )
        )
        total.latest = max(total.latest, s.st_mtime)
        with os.scandir(path) as entries:
            for e in sorted(entries, key=lambda x: x.name):
                name = e.name.lower()
                key = rel + e.name
                info = e.stat(follow_symlinks=False)
                if not WINDOWS and (
                    info.st_uid != os.geteuid()
                    or not (
                        stat.S_ISDIR(info.st_mode)
                        or stat.S_ISREG(info.st_mode)
                        or linked(info)
                    )
                ):
                    total.risk = "Fremde Datei oder Spezialdatei"
                if (
                    worktree
                    and not rel
                    and name == ".git"
                    and not linked(info)
                    and e.is_file()
                ):
                    continue
                if name in {".git", ".hg", ".svn"}:
                    total.risk = "Enthält ein Repository"
                if name == ".env" or (
                    name.startswith(".env.")
                    and name not in {".env.example", ".env.template", ".env.sample"}
                ):
                    total.risk = "Enthält eine .env-Datei"
                if linked(info):
                    total.links = True
                    digest.update(str((key, info.st_mtime_ns, "link")).encode())
                elif e.is_dir(follow_symlinks=False):
                    # Overlay filesystems can report a different device for
                    # ordinary files. Only compare directories with directories.
                    if not WINDOWS and info.st_dev != device:
                        raise ValueError("Enthält einen eingebundenen Datenträger")
                    if worktree and name in {
                        ".venv",
                        "node_modules",
                        ".next",
                        "dist",
                        "target",
                    }:
                        child = measure(p / key, worktree=False)
                        total.size += child.size
                        total.shared += child.shared
                        total.latest = max(total.latest, child.latest)
                        total.links |= child.links
                        total.risk = total.risk or child.risk
                        digest.update(str((key, child.fingerprint)).encode())
                    else:
                        visit(e.path, key + "/")
                else:
                    # DirEntry.stat does not supply st_nlink on Windows.
                    s = os.lstat(e.path) if WINDOWS else info
                    digest.update(
                        str(
                            (key, s.st_ino, s.st_size, s.st_mtime_ns, s.st_nlink)
                        ).encode()
                    )
                    total.latest = max(total.latest, s.st_mtime)
                    if s.st_nlink > 1:
                        total.shared += s.st_size
                    else:
                        total.size += s.st_size

    visit(extended(p), "")
    total.fingerprint = digest.hexdigest()
    return total


class LocalFS:
    def __init__(self, cfg: Config):
        self.protected = (*BROWSER_ROOTS, *cfg.protected, LOG.parent, CONFIG.parent)
        if not WINDOWS:
            # User selections such as /tmp on macOS may alias /private/tmp.
            self.protected = frozenset(self.protected) | {
                p.resolve() for p in self.protected
            }

    def check(self, path, roots, *, allow_root=False, file=False):
        if not any(path.is_relative_to(r) and (allow_root or path != r) for r in roots):
            raise ValueError("Außerhalb der erlaubten Wurzeln")
        if any(overlap(path, r) for r in self.protected):
            raise ValueError("Geschützter Pfad")
        plain(path)
        if not WINDOWS and (
            path.stat().st_uid != os.geteuid()
            or path.is_mount()
            or any(m.is_relative_to(path) for m in mount_points())
        ):
            raise ValueError("Fremder Pfad oder Einhängepunkt")
        if file:
            if not path.is_file():
                raise ValueError("Keine reguläre Datei")
        elif not path.is_dir() or path.parent == path:
            raise ValueError("Kein zulässiger Ordner")

    def remove(self, path):
        def retry(fn, name, error):
            s = os.lstat(name)
            if not isinstance(error, PermissionError) or linked(s) or s.st_nlink > 1:
                raise error
            os.chmod(name, stat.S_IWRITE)
            fn(name)

        plain(path)
        # On POSIX use fd-based rmtree. Do not chmod user files on errors.
        shutil.rmtree(extended(path), onexc=retry if WINDOWS else None)

    def free(self):
        return shutil.disk_usage(VOLUME).free


class Processes:
    def snapshot(self) -> tuple[str, bool]:
        return shared((Processes, self), self._snapshot)

    def _snapshot(self) -> tuple[str, bool]:
        paths = []
        unknown_browser = False
        for proc in psutil.process_iter():
            check_cancelled()
            try:
                if not WINDOWS and proc.uids().real != os.geteuid():
                    continue
                name = proc.name().lower()
                for source in ("exe", "cwd", "cmdline"):
                    try:
                        match source:
                            case "exe":
                                value = proc.exe()
                            case "cwd":
                                value = proc.cwd()
                            case _:
                                value = " ".join(proc.cmdline())
                        if value:
                            paths.append(
                                value.replace("/", "\\").casefold()
                                if WINDOWS
                                else value
                            )
                    except psutil.AccessDenied:
                        if name in {
                            "chrome.exe",
                            "msedge.exe",
                            "firefox.exe",
                            "headless_shell.exe",
                            "chrome-headless-shell.exe",
                            "chrome",
                            "chromium",
                            "firefox",
                            "google chrome",
                            "microsoft edge",
                            "headless_shell",
                            "chrome-headless-shell",
                        }:
                            unknown_browser = True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return "\n".join(paths), unknown_browser

    def busy(self, path, *, browser=False):
        paths, unknown_browser = self.snapshot()
        needle = str(path).casefold() if WINDOWS else str(path)
        if MACOS:
            needle = normalize("NFD", needle).casefold()
            paths = normalize("NFD", paths).casefold()
        return (browser and unknown_browser) or needle in paths


class Commands:
    @staticmethod
    def output(proc, timeout):
        # A scan can be stopped while Git or Docker is still reading data.
        # A confirmed cleanup has no scan snapshot and runs to completion.
        try:
            if snapshot.get() is None:
                return proc.communicate(timeout=timeout)
            deadline = monotonic() + timeout
            while True:
                check_cancelled()
                try:
                    return proc.communicate(timeout=min(0.25, deadline - monotonic()))
                except subprocess.TimeoutExpired:
                    if monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(proc.args, timeout) from None
        except BaseException:
            proc.kill()
            raise

    def run(self, *args, ok=(0,), timeout=60):
        check_cancelled()
        name = args[0]
        suffix = ".cmd" if name in {"npm", "pnpm"} else ".exe"
        exe = shutil.which(name + suffix if WINDOWS else name)
        if not exe:
            raise RuntimeError(f"{name} nicht installiert")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        # PyInstaller redirects the dynamic loader to the app's own libraries.
        # System tools must run against their normal versions.
        if not WINDOWS and getattr(sys, "frozen", False):
            if "LD_LIBRARY_PATH_ORIG" in env:
                env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
            else:
                env.pop("LD_LIBRARY_PATH", None)
        if name == "docker":
            for key in ("DOCKER_CONTEXT", "DOCKER_HOST", "BUILDX_BUILDER"):
                env.pop(key, None)
        env.update(
            npm_config_logs_max="0",
            npm_config_update_notifier="false",
            GIT_OPTIONAL_LOCKS="0",
            GIT_TERMINAL_PROMPT="0",
            GIT_NO_LAZY_FETCH="1",
        )
        with subprocess.Popen(
            [exe, *args[1:]],
            cwd=os.environ["SystemRoot"] if WINDOWS else "/",
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0,
        ) as proc:
            stdout, stderr = self.output(proc, timeout)
        if proc.returncode not in ok:
            raise RuntimeError(
                f"{name} ({proc.returncode}) "
                + stderr.decode("utf8", "replace").strip()[:350]
            )
        return stdout.decode("utf8")
