from fastapi_canon import Feature

from .infrastructure.provider import HistoryProvider
from .presentation.router import router

feature = Feature(name="history", routers=[router], providers=[HistoryProvider])
