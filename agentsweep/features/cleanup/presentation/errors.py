from fastapi_canon import Error
from fastapi_canon.error import Conflict

from agentsweep.features.cleanup.application import (
    Busy,
    InvalidSelection,
    ProtectedEntry,
)

BUSY = Conflict(Busy, detail="Another operation is in progress")
INVALID_SELECTION = Error(
    error=InvalidSelection,
    status=400,
    code="invalid_selection",
    detail=str(InvalidSelection()),
)
PROTECTED_ENTRY = Error(
    error=ProtectedEntry,
    status=400,
    code="protected_entry",
    detail=str(ProtectedEntry()),
)
