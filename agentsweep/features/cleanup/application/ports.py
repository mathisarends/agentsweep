from typing import Protocol

from agentsweep.config import Config

from .services.cleaning import CleanService
from .services.scanning import ScanService


class CleanupBuilder(Protocol):
    def __call__(self, cfg: Config, /) -> tuple[ScanService, CleanService]: ...
