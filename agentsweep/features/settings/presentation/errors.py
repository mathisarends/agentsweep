from fastapi_canon import Error
from fastapi_canon.error import Conflict, NotFound

from agentsweep.features.settings.application import (
    FolderPickerUnavailable,
    SettingsLocked,
    SettingsRejected,
)

LOCKED = Conflict(
    SettingsLocked, detail="Another operation is in progress. Try saving again later."
)
REJECTED = Error(
    error=SettingsRejected, status=400, code="settings_rejected", detail=str
)
FOLDER_PICKER_UNAVAILABLE = NotFound(FolderPickerUnavailable, detail="Not Found")
