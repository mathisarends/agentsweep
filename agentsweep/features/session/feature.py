from fastapi_canon import Feature

from .infrastructure.provider import SessionProvider

feature = Feature(name="session", providers=[SessionProvider])
