from fastapi_canon import Inject, Router

from agentsweep.features.history.application import HistoryService
from agentsweep.features.history.domain import HistoryEntry

from . import errors

router = Router(tags=["history"])


@router.get("/history", raises=[errors.UNREADABLE])
async def recent(history: Inject[HistoryService]) -> list[HistoryEntry]:
    return await history.recent()
