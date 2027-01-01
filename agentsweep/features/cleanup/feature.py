from fastapi_canon import Feature

from .infrastructure.provider import CleanupProvider
from .presentation.router import router

feature = Feature(name="cleanup", routers=[router], providers=[CleanupProvider])
