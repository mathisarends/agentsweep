from fastapi_canon import Error
from fastapi_canon.error import Conflict

from agentsweep.app.services import InvalidSelection, ProtectedEntry


class Busy(Exception):
    pass


busy = Conflict(Busy, detail="Beschäftigt")
invalid_selection = Error(
    error=InvalidSelection,
    status=400,
    code="invalid_selection",
    detail=str(InvalidSelection()),
)
protected_entry = Error(
    error=ProtectedEntry,
    status=400,
    code="protected_entry",
    detail=str(ProtectedEntry()),
)
