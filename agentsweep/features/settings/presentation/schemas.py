from pathlib import Path

from pydantic import BaseModel, ConfigDict, NonNegativeInt


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roots: list[Path]
    protected: list[Path]
    max_age_days: dict[str, NonNegativeInt]


class CurrentSettings(BaseModel):
    roots: tuple[Path, ...]
    protected: tuple[Path, ...]
    max_age_days: dict[str, int]
    config: Path
    pick_folder: bool


class Folder(BaseModel):
    path: str | None
