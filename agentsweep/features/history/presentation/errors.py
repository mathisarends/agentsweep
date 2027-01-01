from fastapi_canon import Error

from agentsweep.features.history.application import HistoryUnreadable

UNREADABLE = Error(
    error=HistoryUnreadable,
    status=500,
    code="history_unreadable",
    detail="Could not read the cleanup log.",
)
