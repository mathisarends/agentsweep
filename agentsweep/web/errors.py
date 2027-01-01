from fastapi_canon import Error
from fastapi_canon.error import Conflict, NotFound

from agentsweep.app.services import InvalidSelection, ProtectedEntry


class Busy(Exception):
    pass


class SettingsLocked(Exception):
    pass


class SettingsRejected(Exception):
    """The message is shown to the user."""


class SettingsUnavailable(Exception):
    pass


class FolderPickerUnavailable(Exception):
    pass


class AssetMissing(Exception):
    pass


class HistoryUnreadable(Exception):
    pass


BUSY = Conflict(Busy, detail="Beschäftigt")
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
SETTINGS_LOCKED = Conflict(
    SettingsLocked, detail="Ein Vorgang läuft noch. Bitte erneut speichern."
)
SETTINGS_REJECTED = Error(
    error=SettingsRejected, status=400, code="settings_rejected", detail=str
)
SETTINGS_UNAVAILABLE = NotFound(SettingsUnavailable, detail="Not Found")
FOLDER_PICKER_UNAVAILABLE = NotFound(FolderPickerUnavailable, detail="Not Found")
ASSET_MISSING = NotFound(AssetMissing, detail="Not Found")
HISTORY_UNREADABLE = Error(
    error=HistoryUnreadable,
    status=500,
    code="history_unreadable",
    detail="Das Protokoll ist nicht lesbar.",
)
