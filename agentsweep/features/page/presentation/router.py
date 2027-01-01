from pathlib import Path

from fastapi.responses import FileResponse, HTMLResponse
from fastapi_canon import Router

from agentsweep import web
from agentsweep.features.page.application import AssetMissing
from agentsweep.features.session.presentation import local_request, page_session

from . import errors

_WEB = Path(web.__file__).parent
_MEDIA_TYPES = {
    "app.css": "text/css",
    "app.js": "application/javascript",
    "mark.svg": "image/svg+xml",
    "inter.woff2": "font/woff2",
}

router = Router(tags=["page"])


@router.get("/", response_class=HTMLResponse, requires=page_session)
async def index() -> HTMLResponse:
    return HTMLResponse((_WEB / "index.html").read_text("utf-8"))


@router.get("/{name}", requires=local_request, raises=[errors.ASSET_MISSING])
async def asset(name: str) -> FileResponse:
    if name not in _MEDIA_TYPES:
        raise AssetMissing
    return FileResponse(_WEB / name, media_type=_MEDIA_TYPES[name])
