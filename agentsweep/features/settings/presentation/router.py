from fastapi_canon import Inject, Router

from agentsweep import config
from agentsweep.features.settings.application import FolderPicker, SettingsService

from . import errors
from .schemas import CurrentSettings, Folder, Settings

router = Router(tags=["settings"])


@router.get("/settings")
async def current(
    settings: Inject[SettingsService], folder_picker: Inject[FolderPicker]
) -> CurrentSettings:
    return CurrentSettings(
        roots=settings.config.roots,
        protected=settings.config.protected,
        max_age_days=settings.max_age_days(),
        config=config.CONFIG,
        pick_folder=folder_picker.available,
    )


@router.post("/settings", raises=[errors.LOCKED, errors.REJECTED])
async def save(
    changes: Settings,
    settings: Inject[SettingsService],
    folder_picker: Inject[FolderPicker],
) -> CurrentSettings:
    await settings.save(
        roots=changes.roots,
        protected=changes.protected,
        max_age_days=changes.max_age_days,
    )
    return await current(settings, folder_picker)


@router.post("/folder", raises=[errors.FOLDER_PICKER_UNAVAILABLE])
async def folder(folder_picker: Inject[FolderPicker]) -> Folder:
    path = await folder_picker.pick()
    return Folder(path=path)
