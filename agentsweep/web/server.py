import asyncio
import json
import secrets
import shutil
import socket
import webbrowser
from contextlib import aclosing, contextmanager
from pathlib import Path
from threading import Thread

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi_canon import Application, ErrorOptions, Feature, Router
from pydantic import ValidationError

from agentsweep.adapters.system import plain
from agentsweep.app.services import CleanService, ScanService
from agentsweep.composition import services
from agentsweep.config import Config
from agentsweep.domain.models import Report
from agentsweep.paths import CONFIG, VOLUME, VOLUME_LABEL, WINDOWS

from . import errors
from .schemas import (
    CurrentSettings,
    Disk,
    Folder,
    HistoryEntry,
    Selection,
    Settings,
)

router = Router()


WEB = Path(__file__).parent
ASSETS = {
    "/app.css": "text/css",
    "/app.js": "application/javascript",
    "/mark.svg": "image/svg+xml",
    "/inter.woff2": "font/woff2",
}
_MAX_HISTORY_BYTES = 1024 * 1024
_STOPPED_SCAN_GRACE_SECONDS = 1


def _recent(log: Path, limit: int = 100) -> list[HistoryEntry]:
    try:
        with log.open("rb") as stream:
            stream.seek(max(0, stream.seek(0, 2) - _MAX_HISTORY_BYTES))
            lines = stream.read().splitlines()
    except FileNotFoundError:
        return []
    rows = []
    for line in reversed(lines):
        try:
            row = json.loads(line)
            rows.append(
                HistoryEntry(
                    time=row["time"],
                    path=row["path"],
                    category=row["category"],
                    size=row["size"],
                    success=row["result"]["success"],
                    reason=row["result"]["reason"],
                )
            )
        except (ValueError, KeyError, TypeError):
            continue
        if len(rows) == limit:
            break
    return rows


@router.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    return HTMLResponse((WEB / "index.html").read_text("utf-8"))


@router.get("/disk")
async def disk(request: Request) -> Disk:
    clean: CleanService = request.app.state.clean
    scan: ScanService = request.app.state.scan
    cfg = request.app.state.cfg
    return Disk(
        free=clean.fs.free(),
        total=shutil.disk_usage(VOLUME).total,
        volume=VOLUME_LABEL,
        windows=WINDOWS,
        settings=cfg is not None,
        missing_roots=cfg is not None
        and bool(cfg.roots)
        and not any(r.is_dir() for r in cfg.roots),
        categories=list(scan.cleaners),
    )


@router.post("/scan", response_class=StreamingResponse, raises=[errors.BUSY])
async def start(request: Request) -> StreamingResponse:
    lock: asyncio.Lock = request.app.state.lock
    scan: ScanService = request.app.state.scan
    if lock.locked():
        raise errors.Busy
    await lock.acquire()

    async def stream():
        complete = False
        try:
            async with aclosing(scan.scan()) as batches:
                async for category, items in batches:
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


@router.post(
    "/clean",
    raises=[errors.BUSY, errors.INVALID_SELECTION, errors.PROTECTED_ENTRY],
)
async def clean_items(request: Request, body: Selection) -> Report:
    lock: asyncio.Lock = request.app.state.lock
    clean: CleanService = request.app.state.clean
    if lock.locked():
        raise errors.Busy
    async with lock:
        return await clean.clean(body.ids)


@router.get("/history", raises=[errors.HISTORY_UNREADABLE])
async def history(request: Request) -> list[HistoryEntry]:
    clean: CleanService = request.app.state.clean
    try:
        return await asyncio.to_thread(_recent, clean.log)
    except OSError as exc:
        raise errors.HistoryUnreadable from exc


@router.get("/settings", raises=[errors.SETTINGS_UNAVAILABLE])
async def settings(request: Request) -> CurrentSettings:
    cfg: Config | None = request.app.state.cfg
    scan: ScanService = request.app.state.scan
    pick_folder = request.app.state.pick_folder
    if cfg is None:
        raise errors.SettingsUnavailable
    max_age_days = {
        key: value
        for key, value in cfg.max_age_days.model_dump().items()
        if key in scan.cleaners
    }
    return CurrentSettings(
        roots=cfg.roots,
        protected=cfg.protected,
        max_age_days=max_age_days,
        config=CONFIG,
        pick_folder=pick_folder is not None,
    )


@router.post("/folder", raises=[errors.FOLDER_PICKER_UNAVAILABLE])
async def folder(request: Request) -> Folder:
    pick_folder = request.app.state.pick_folder
    if pick_folder is None:
        raise errors.FolderPickerUnavailable
    path = await asyncio.to_thread(pick_folder)
    return Folder(path=path)


@router.post(
    "/settings",
    raises=[
        errors.SETTINGS_UNAVAILABLE,
        errors.SETTINGS_LOCKED,
        errors.SETTINGS_REJECTED,
    ],
)
async def save_settings(request: Request, body: Settings) -> CurrentSettings:
    state = request.app.state
    lock: asyncio.Lock = state.lock
    cfg: Config | None = state.cfg

    if cfg is None:
        raise errors.SettingsUnavailable
    try:
        await asyncio.wait_for(lock.acquire(), timeout=_STOPPED_SCAN_GRACE_SECONDS)
    except TimeoutError as exc:
        raise errors.SettingsLocked from exc
    try:
        values = cfg.model_dump()
        values["roots"] = tuple(dict.fromkeys(body.roots))
        values["protected"] = tuple(dict.fromkeys(body.protected))
        values["max_age_days"].update(body.max_age_days)
        try:
            new: Config = Config.model_validate(values)
            for root in set(new.roots) - set(cfg.roots):
                plain(root)
                if root == root.parent or not root.is_dir():
                    raise ValueError(f"Bitte einen Projektordner wählen: {root}")
            await asyncio.to_thread(new.save, cfg)
        except ValidationError as exc:
            raise errors.SettingsRejected(
                "Absolute Pfade ohne .. und ganze Tage angeben."
            ) from exc
        except (OSError, ValueError) as exc:
            raise errors.SettingsRejected(str(exc)) from exc

        log = state.clean.log
        state.scan.items.clear()
        state.scan, state.clean = state.services(new)
        state.clean.log = log
        state.cfg = new
    finally:
        lock.release()
    return await settings(request)


@router.get("/{name}", raises=[errors.ASSET_MISSING])
async def asset(name: str) -> FileResponse:
    if "/" + name not in ASSETS:
        raise errors.AssetMissing
    return FileResponse(WEB / name, media_type=ASSETS["/" + name])


feature = Feature(name="agentsweep", routers=[router])


# smelt: ignore[visibility/prefer-private-symbol] -- tests call the app without a socket
def create_app(scan, clean, *, token, host, cfg=None, pick_folder=None):
    app = _build_app(token=token, host=host)
    app.state.services = services
    app.state.lock = asyncio.Lock()
    app.state.scan = scan
    app.state.clean = clean
    app.state.cfg = cfg
    app.state.pick_folder = pick_folder
    return app


def _build_app(*, token: str | None = None, host: str | None = None) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if not host or not token:
            return Response(status_code=403)
        headers = request.headers
        path = request.url.path
        supplied = (
            request.query_params.get("token", "")
            if path == "/"
            else headers.get("x-agentsweep-token", "")
        )
        if (
            headers.getlist("host") != [host]
            or headers.getlist("origin") not in ([], ["http://" + host])
            or (
                path not in ASSETS
                and not secrets.compare_digest(supplied.encode(), token.encode())
            )
        ):
            return Response(status_code=403)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            }
        )
        return response

    application = Application(
        features=[feature],
        errors=ErrorOptions(
            include_validation_errors=False,
            include_http_exceptions=False,
            include_unhandled_errors=False,
        ),
    )
    return application.build(app)


@contextmanager
def local_server(scan, clean, *, cfg=None, pick_folder=None):
    token = secrets.token_urlsafe(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        host = "127.0.0.1:" + str(sock.getsockname()[1])
        app = create_app(
            scan, clean, token=token, host=host, cfg=cfg, pick_folder=pick_folder
        )
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                access_log=False,
                proxy_headers=False,
                log_level="warning",
                log_config=None,
                ws="none",
                loop="asyncio",
                http="h11",
            )
        )
        thread = Thread(
            target=server.run, kwargs={"sockets": [sock]}, name="AgentSweep"
        )
        thread.start()
        try:
            while not server.started:
                thread.join(0.01)
                if not thread.is_alive():
                    raise RuntimeError("Lokaler Server konnte nicht starten.")
            yield f"http://{host}/?token={token}", thread
        finally:
            server.should_exit = True
            thread.join()


def serve(scan, clean, cfg):
    with local_server(scan, clean, cfg=cfg) as (url, thread):
        print(f"AgentSweep · {url}\nZum Beenden Strg+C", flush=True)
        webbrowser.open(url)
        while thread.is_alive():
            thread.join(0.5)
