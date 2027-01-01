from pydantic import BaseModel, ConfigDict, Field


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1)


class Disk(BaseModel):
    free: int
    total: int
    categories: list[str]
    volume: str
    windows: bool
    missing_roots: bool
