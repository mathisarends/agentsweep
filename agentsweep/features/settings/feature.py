from fastapi_canon import Feature

from .infrastructure.provider import SettingsProvider
from .presentation.router import router

feature = Feature(name="settings", routers=[router], providers=[SettingsProvider])
