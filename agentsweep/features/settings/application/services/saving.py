import asyncio
from pathlib import Path

from pydantic import ValidationError

from agentsweep.adapters.system import plain
from agentsweep.config import Config
from agentsweep.features.cleanup.application import Busy, Cleanup
from agentsweep.features.settings.application.errors import (
    SettingsLocked,
    SettingsRejected,
)

_STOPPED_SCAN_GRACE_SECONDS = 1


class SettingsService:
    def __init__(self, cleanup: Cleanup):
        self._cleanup = cleanup

    @property
    def config(self) -> Config:
        return self._cleanup.config

    def max_age_days(self) -> dict[str, int]:
        ages = self.config.max_age_days.model_dump()
        return {c: days for c, days in ages.items() if c in self._cleanup.categories}

    async def save(
        self, *, roots: list[Path], protected: list[Path], max_age_days: dict[str, int]
    ) -> None:
        try:
            async with self._cleanup.paused(grace_seconds=_STOPPED_SCAN_GRACE_SECONDS):
                old = self._cleanup.config
                values = old.model_dump()
                values["roots"] = tuple(dict.fromkeys(roots))
                values["protected"] = tuple(dict.fromkeys(protected))
                values["max_age_days"].update(max_age_days)
                new = await asyncio.to_thread(_store, values, old)
                self._cleanup.configure(new)
        except Busy as exc:
            raise SettingsLocked from exc


def _store(values: dict[str, object], old: Config) -> Config:
    try:
        new: Config = Config.model_validate(values)
        for root in set(new.roots) - set(old.roots):
            plain(root)
            if root == root.parent or not root.is_dir():
                raise ValueError(f"Bitte einen Projektordner wählen: {root}")
        new.save(old)
    except ValidationError as exc:
        raise SettingsRejected(
            "Absolute Pfade ohne .. und ganze Tage angeben."
        ) from exc
    except (OSError, ValueError) as exc:
        raise SettingsRejected(str(exc)) from exc
    return new
