from .adapters.system import Commands, LocalFS, Processes
from .cleaners.branches import Branches
from .cleaners.browser_profiles import BrowserProfiles
from .cleaners.builds import Builds
from .cleaners.caches import Caches
from .cleaners.deps import Dependencies
from .cleaners.docker import DockerBuildCache, DockerImages
from .cleaners.worktrees import Worktrees
from .features.cleanup.application import CleanService, ScanService
from .paths import WINDOWS

if WINDOWS:
    from .cleaners.crx import ChromiumPackages

CATEGORIES = (
    Worktrees,
    Branches,
    Dependencies,
    Builds,
    BrowserProfiles,
    *((ChromiumPackages,) if WINDOWS else ()),
    DockerImages,
    DockerBuildCache,
    Caches,
)


def services(cfg):
    fs = LocalFS(cfg)
    processes = Processes()
    cmd = Commands()
    cleaners = [cls(cfg, fs, processes, cmd) for cls in CATEGORIES]
    scan = ScanService(cleaners)
    return scan, CleanService(scan, fs)
