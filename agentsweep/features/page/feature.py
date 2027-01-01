from fastapi_canon import Feature

from .presentation.router import router

feature = Feature(name="page", routers=[router])
