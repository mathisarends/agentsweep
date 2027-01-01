import os
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"
HOME = Path.home()
VOLUME = Path(os.environ.get("SystemDrive", "C:") + "/") if WINDOWS else HOME
VOLUME_LABEL = VOLUME.drive if WINDOWS else "Home"


class _Paths(NamedTuple):
    local: Path
    roaming: Path
    temp: Path
    caches: tuple[Path, ...]
    browser_roots: tuple[Path, ...]


def _defaults() -> _Paths:
    return _windows_paths() if WINDOWS else _posix_paths()


def _windows_paths() -> _Paths:
    local = Path(os.environ["LOCALAPPDATA"])
    roaming = Path(os.environ["APPDATA"])
    temp = Path(os.environ.get("TEMP") or tempfile.gettempdir())
    caches = (local / "uv/cache", local / "npm-cache", local / "pnpm/store")
    browser_roots = tuple(
        local / browser / "User Data"
        for browser in (
            "Google/Chrome",
            "Google/Chrome Beta",
            "Google/Chrome SxS",
            "Google/Chrome Dev",
            "Microsoft/Edge",
            "Microsoft/Edge Beta",
            "Microsoft/Edge SxS",
            "Microsoft/Edge Dev",
            "Chromium",
            "BraveSoftware/Brave-Browser",
        )
    ) + tuple(base / "Mozilla/Firefox" for base in (local, roaming))
    return _Paths(local, roaming, temp, caches, browser_roots)


def _posix_paths() -> _Paths:
    system_temp = Path(tempfile.gettempdir())
    temp = system_temp.resolve()
    cache = _xdg("XDG_CACHE_HOME", ".cache") / "uv"
    if MACOS:
        local = roaming = HOME / "Library/Application Support"
        caches = (
            cache,
            HOME / "Library/Caches/uv",
            HOME / ".npm",
            HOME / "Library/pnpm/store",
        )
        browsers = (
            "Google/Chrome",
            "Google/Chrome Beta",
            "Google/Chrome Canary",
            "Google/Chrome Dev",
            "Microsoft Edge",
            "Microsoft Edge Beta",
            "Microsoft Edge Canary",
            "Microsoft Edge Dev",
            "Firefox",
            "Chromium",
            "BraveSoftware/Brave-Browser",
        )
    else:
        local = _xdg("XDG_STATE_HOME", ".local/state")
        roaming = _xdg("XDG_CONFIG_HOME", ".config")
        caches = (
            cache,
            HOME / ".npm",
            _xdg("XDG_DATA_HOME", ".local/share") / "pnpm/store",
        )
        browsers = (
            "google-chrome",
            "google-chrome-beta",
            "google-chrome-unstable",
            "microsoft-edge",
            "microsoft-edge-beta",
            "microsoft-edge-dev",
            "chromium",
            "BraveSoftware/Brave-Browser",
        )
    browser_roots = (
        *(roaming / browser for browser in browsers),
        HOME / ".mozilla",
    )

    return _Paths(local, roaming, temp, caches, browser_roots)


def _xdg(name, default):
    path = Path(os.environ.get(name, ""))
    return path if path.is_absolute() else HOME / default


_paths = _defaults()
LOCAL = _paths.local
_ROAMING = _paths.roaming
TEMP = _paths.temp
CACHES = _paths.caches
BROWSER_ROOTS = _paths.browser_roots
CONFIG = _ROAMING / "agentsweep/config.toml"
LOG = LOCAL / "agentsweep/log.jsonl"


def on_volume(path: str) -> bool:
    if WINDOWS:
        return Path(path).drive.lower() == VOLUME.drive.lower()
    try:
        return Path(path).is_absolute() and os.stat(path).st_dev == VOLUME.stat().st_dev
    except OSError:
        return False
