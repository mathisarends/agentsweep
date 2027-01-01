import tempfile
import tomllib
from pathlib import Path

import tomlkit
from pydantic import Field, NonNegativeInt, PositiveInt, field_validator

from agentsweep.domain.models import Model
from agentsweep.paths import BROWSER_ROOTS as BROWSER_ROOTS
from agentsweep.paths import CACHES, CONFIG, TEMP, WINDOWS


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
    cache_dirs: tuple[Path, ...] = CACHES
    max_age_days: Ages = Field(default_factory=Ages)
    docker: Docker = Field(default_factory=Docker)

    @field_validator("roots", "protected", "profile_dirs", "cache_dirs")
    @classmethod
    def absolute(cls, paths):
        if any(
            not p.is_absolute()
            or ".." in p.parts
            or (WINDOWS and len(p.drive) != 2)
            or any(c in str(p) for c in ("\0", "\n", "\r"))
            for p in paths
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
            if WINDOWS and Path("C:/code").is_dir()
            else (Path.home() / "dev",)
        )

    def save(self, previous):
        """Preserve comments and advanced settings when editing from the app."""
        doc = tomlkit.document()
        if CONFIG.exists():
            doc = tomlkit.parse(CONFIG.read_text("utf-8-sig"))
            if Config.model_validate(doc.unwrap()) != previous:
                raise ValueError(
                    "Konfiguration wurde extern geändert. Bitte neu starten."
                )
        for key in ("roots", "protected"):
            if getattr(self, key) != getattr(previous, key) or (
                key == "roots" and key not in doc
            ):
                doc[key] = [str(p) for p in getattr(self, key)]
        if self.max_age_days != previous.max_age_days:
            if "max_age_days" not in doc:
                doc["max_age_days"] = tomlkit.table()
            for category, days in self.max_age_days.model_dump().items():
                if days != getattr(previous.max_age_days, category):
                    doc["max_age_days"][category] = days
        if Config.model_validate(doc.unwrap()) != self:
            raise ValueError("Die Einstellungen konnten nicht übernommen werden.")
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        out = tempfile.NamedTemporaryFile(
            dir=CONFIG.parent, mode="w", encoding="utf-8", delete=False
        )
        tmp = Path(out.name)
        try:
            with out:
                out.write(tomlkit.dumps(doc))
            tmp.replace(CONFIG)
        finally:
            tmp.unlink(missing_ok=True)
