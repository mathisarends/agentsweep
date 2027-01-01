import asyncio
from collections.abc import Callable

from agentsweep.features.settings.application.errors import FolderPickerUnavailable


class FolderPicker:
    def __init__(self, ask: Callable[[], str | None] | None = None):
        self._ask = ask

    @property
    def available(self) -> bool:
        return self._ask is not None

    async def pick(self) -> str | None:
        if self._ask is None:
            raise FolderPickerUnavailable
        return await asyncio.to_thread(self._ask)
