from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, computed_field

from agentsweep.paths import on_volume


def now():
    return datetime.now(UTC)


class Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Verdict(Model):
    allowed: bool
    reason: str = Field(min_length=1)


def protect(reason: str):
    return Verdict(allowed=False, reason=reason)


def allow(reason: str):
    return Verdict(allowed=True, reason=reason)


class Item(Model):
    id: str = Field(default_factory=lambda: uuid4().hex)
    category: str
    path: str
    size: int = 0
    shared: int = 0
    activity: datetime | None = None
    verdict: Verdict
    fingerprint: str = Field(default="", exclude=True)
    repo: Path | None = Field(default=None, exclude=True)
    tool: str = Field(default="", exclude=True)

    @computed_field
    @property
    def estimated_c(self) -> int:
        """Historical JSON key. Estimate for the displayed volume."""
        if (
            not self.verdict.allowed
            or self.category.startswith("docker_")
            or (self.category == "caches" and self.tool != "npm")
        ):
            return 0
        return self.size if on_volume(self.path) else 0


class CleanResult(Model):
    id: str
    success: bool
    reason: str
    gained: int = 0


def result(item, success, reason):
    return CleanResult(id=item.id, success=success, reason=reason)


class Report(Model):
    results: list[CleanResult]
    gained: int
    free: int


def size_text(n):
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(n) < 1000 or unit == "TB":
            return f"{n:.1f} {unit}".replace(".", ",")
        n /= 1000
