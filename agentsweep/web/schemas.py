from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1)


class Disk(BaseModel):
    free: int
    total: int
    categories: list[str]
    volume: str
    windows: bool
    settings: bool
    missing_roots: bool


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


class HistoryEntry(BaseModel):
    time: str
    path: str
    category: str
    size: int
    success: bool
    reason: str
