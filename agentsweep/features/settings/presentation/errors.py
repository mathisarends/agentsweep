from fastapi_canon import Error
from fastapi_canon.error import Conflict, NotFound

from agentsweep.features.settings.application import (
    FolderPickerUnavailable,
    SettingsLocked,
    SettingsRejected,
)

LOCKED = Conflict(
    SettingsLocked, detail="Ein Vorgang läuft noch. Bitte erneut speichern."
)
REJECTED = Error(
    error=SettingsRejected, status=400, code="settings_rejected", detail=str
)
FOLDER_PICKER_UNAVAILABLE = NotFound(FolderPickerUnavailable, detail="Not Found")
