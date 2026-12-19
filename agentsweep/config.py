import os
import tomllib
from pathlib import Path

from pydantic import Field, NonNegativeInt, PositiveInt, field_validator

from agentsweep.domain.models import Model

LOCAL = Path(os.environ["LOCALAPPDATA"])
ROAMING = Path(os.environ["APPDATA"])
CONFIG = ROAMING / "agentsweep/config.toml"
LOG = LOCAL / "agentsweep/log.jsonl"
TEMP = Path(os.environ["TEMP"])
BROWSER_ROOTS = tuple(
    LOCAL / browser / "User Data"
    for browser in (
        "Google/Chrome",
        "Google/Chrome Beta",
        "Google/Chrome SxS",
        "Google/Chrome Dev",
        "Microsoft/Edge",
        "Microsoft/Edge Beta",
        "Microsoft/Edge SxS",
        "Microsoft/Edge Dev",
    )
) + tuple(base / "Mozilla/Firefox" for base in (LOCAL, ROAMING))


class Ages(Model):
    crx: NonNegativeInt = 1
    worktrees: NonNegativeInt = 3
    deps: NonNegativeInt = 7
    builds: NonNegativeInt = 7
    browser_profiles: NonNegativeInt = 1
    docker_images: NonNegativeInt = 7


class Docker(Model):
    build_cache_limit_gb: PositiveInt = 20


class Config(Model):
    roots: tuple[Path, ...]
    protected: tuple[Path, ...] = ()
    profile_dirs: tuple[Path, ...] = ()
    cache_dirs: tuple[Path, ...] = (
        LOCAL / "uv/cache",
        LOCAL / "npm-cache",
        LOCAL / "pnpm/store",
    )
    max_age_days: Ages = Field(default_factory=Ages)
    docker: Docker = Field(default_factory=Docker)

    @field_validator("roots", "protected", "profile_dirs", "cache_dirs")
    @classmethod
    def absolute(cls, paths):
        if any(
            not p.is_absolute() or ".." in p.parts or len(p.drive) != 2 for p in paths
        ):
            raise ValueError("Nur absolute lokale Pfade ohne .. sind erlaubt")
        return paths

    @property
    def profiles(self):
        return (TEMP, *self.profile_dirs)

    @classmethod
    def load(cls):
        if CONFIG.exists():
            return cls.model_validate(tomllib.loads(CONFIG.read_text("utf-8-sig")))
        return cls(
            roots=(Path("C:/code"),)
            if Path("C:/code").is_dir()
            else (Path.home() / "dev",)
        )
