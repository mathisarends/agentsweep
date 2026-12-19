import _winapi
import os
import shutil
import stat
import subprocess
from dataclasses import dataclass
from hashlib import blake2b
from pathlib import Path

import psutil

from agentsweep.config import BROWSER_ROOTS, CONFIG, LOG, Config
from agentsweep.domain.snapshot import during_scan


def extended(p: Path):
    return "\\\\?\\" + str(p)


def check_unused(path: Path):
    """Probe exclusive delete access without reading data or deleting on close."""
    delete_access = 0x00010000  # DELETE, not FILE_FLAG_DELETE_ON_CLOSE
    file_flag_open_reparse_point = 0x00200000
    handle = _winapi.CreateFile(
        extended(path),
        delete_access,
        0,
        0,
        _winapi.OPEN_EXISTING,
        file_flag_open_reparse_point,
        0,
    )
    _winapi.CloseHandle(handle)


def linked(s):
    return bool(s.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def overlap(a: Path, b: Path):
    return a.is_relative_to(b) or b.is_relative_to(a)


def plain(p: Path):
    if (
        not p.is_absolute()
        or len(p.drive) != 2
        or any(c.endswith((" ", ".")) or ":" in c for c in p.parts[1:])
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


@during_scan
def measure(p: Path, *, worktree=False):
    """Fingerprint every entry, including directory identity, without following reparse points."""
    total = Tree()
    digest = blake2b()

    def visit(path: str, rel: str):
        s = os.lstat(path)
        if linked(s):
            raise ValueError("Ordner wurde durch eine Verknüpfung ersetzt")
        digest.update(
            str((rel, s.st_ino, 0 if worktree and not rel else s.st_mtime_ns)).encode()
        )
        total.latest = max(total.latest, s.st_mtime)
        with os.scandir(path) as entries:
            for e in sorted(entries, key=lambda x: x.name):
                name = e.name.lower()
                key = rel + e.name
                info = e.stat(follow_symlinks=False)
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
                    s = os.lstat(e.path)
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


class WindowsFS:
    def __init__(self, cfg: Config):
        self.protected = (*BROWSER_ROOTS, *cfg.protected, LOG.parent, CONFIG.parent)

    def check(self, path, roots, *, allow_root=False, file=False):
        if not any(path.is_relative_to(r) and (allow_root or path != r) for r in roots):
            raise ValueError("Außerhalb der erlaubten Wurzeln")
        if any(overlap(path, r) for r in self.protected):
            raise ValueError("Geschützter Pfad")
        plain(path)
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
        # Python 3.13 removes junctions themselves without walking into them.
        shutil.rmtree(extended(path), onexc=retry)

    def free(self):
        return shutil.disk_usage("C:/").free


class Processes:
    @during_scan
    def snapshot(self):
        paths = []
        unknown_browser = False
        for proc in psutil.process_iter():
            try:
                name = proc.name().lower()
                for read in (proc.exe, proc.cwd, proc.cmdline):
                    try:
                        value = read()
                        if isinstance(value, list):
                            value = " ".join(value)
                        if value:
                            paths.append(value.replace("/", "\\").casefold())
                    except psutil.AccessDenied:
                        if name in {
                            "chrome.exe",
                            "msedge.exe",
                            "firefox.exe",
                            "headless_shell.exe",
                            "chrome-headless-shell.exe",
                        }:
                            unknown_browser = True
            except psutil.NoSuchProcess:
                continue
        return "\n".join(paths), unknown_browser

    def busy(self, path, *, browser=False):
        paths, unknown_browser = self.snapshot()
        return (browser and unknown_browser) or str(path).casefold() in paths


class Commands:
    def run(self, *args, ok=(0,), timeout=60):
        name = args[0]
        exe = shutil.which(name + (".cmd" if name in {"npm", "pnpm"} else ".exe"))
        if not exe:
            raise RuntimeError(f"{name} nicht installiert")
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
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
        proc = subprocess.run(
            [exe, *args[1:]],
            check=False,
            cwd=os.environ["SystemRoot"],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if proc.returncode not in ok:
            raise RuntimeError(
                f"{name} ({proc.returncode}) "
                + proc.stderr.decode("utf8", "replace").strip()[:350]
            )
        return proc.stdout.decode("utf8")
