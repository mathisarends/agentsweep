from agentsweep.domain.models import Model


class HistoryEntry(Model):
    time: str
    path: str
    category: str
    size: int
    success: bool
    reason: str
