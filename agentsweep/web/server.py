import asyncio
import json
import secrets
import shutil
import socket
import webbrowser
from pathlib import Path
from threading import Timer

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi_canon import Application, Error, ErrorOptions, Feature, Router
from fastapi_canon.error import Conflict
from pydantic import BaseModel, ConfigDict, Field

from agentsweep.app.services import (
    CleanService,
    InvalidSelection,
    ProtectedEntry,
    ScanService,
)


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1)


class Busy(Exception):
    pass


busy = Conflict(Busy, detail="Beschäftigt")
invalid_selection = Error(
    error=InvalidSelection,
    status=400,
    code="invalid_selection",
    detail=str(InvalidSelection()),
)
protected_entry = Error(
    error=ProtectedEntry,
    status=400,
    code="protected_entry",
    detail=str(ProtectedEntry()),
)
router = Router()


@router.get("/", response_class=HTMLResponse)
async def index():
    return HTMLResponse(Path(__file__).with_name("index.html").read_text("utf-8"))


@router.get("/disk")
async def disk(request: Request):
    clean: CleanService = request.app.state.clean
    scan: ScanService = request.app.state.scan
    return {
        "free": clean.fs.free(),
        "total": shutil.disk_usage("C:/").total,
        "categories": list(scan.cleaners),
    }


@router.post("/scan", response_class=StreamingResponse, raises=[busy])
async def start(request: Request):
    lock: asyncio.Lock = request.app.state.lock
    scan: ScanService = request.app.state.scan
    if lock.locked():
        raise Busy
    await lock.acquire()

    async def stream():
        complete = False
        try:
            async for category, items in scan.scan():
                yield (
                    json.dumps(
                        {
                            "category": category,
                            "items": [i.model_dump(mode="json") for i in items],
                        }
                    )
                    + "\n"
                )
            complete = True
        finally:
            if not complete:
                scan.items = {}
            lock.release()

    return StreamingResponse(stream(), media_type="application/x-ndjson")


@router.post("/clean", raises=[busy, invalid_selection, protected_entry])
async def clean_items(request: Request, body: Selection):
    lock: asyncio.Lock = request.app.state.lock
    clean: CleanService = request.app.state.clean
    if lock.locked():
        raise Busy
    async with lock:
        return await clean.clean(body.ids)


web = Feature(name="agentsweep", routers=[router])


def _build_app(*, token: str | None = None, host: str | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        # Composition checks build without a local server session.
        if not host or not token:
            return Response(status_code=403)
        headers = request.headers
        supplied = (
            request.query_params.get("token", "")
            if request.url.path == "/"
            else headers.get("x-agentsweep-token", "")
        )
        if (
            headers.getlist("host") != [host]
            or headers.getlist("origin") not in ([], ["http://" + host])
            or not secrets.compare_digest(supplied.encode(), token.encode())
        ):
            return Response(status_code=403)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            }
        )
        return response

    return Application(
        features=[web],
        errors=ErrorOptions(
            include_validation_errors=False,
            include_http_exceptions=False,
            include_unhandled_errors=False,
        ),
    ).build(app)


def create_app(scan, clean, token, host):
    app = _build_app(token=token, host=host)
    app.state.lock = asyncio.Lock()
    app.state.scan = scan
    app.state.clean = clean
    return app


def serve(scan, clean):
    token = secrets.token_urlsafe(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = "127.0.0.1:" + str(sock.getsockname()[1])
        app = create_app(scan, clean, token, host)
        url = f"http://{host}/?token={token}"
        print(f"agentsweep · {url}\nZum Beenden Strg+C")
        server = uvicorn.Server(
            uvicorn.Config(
                app, access_log=False, proxy_headers=False, log_level="warning"
            )
        )
        Timer(0.6, webbrowser.open, args=[url]).start()
        server.run(sockets=[sock])
