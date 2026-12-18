import asyncio
import json
import secrets
import shutil
import socket
import webbrowser
from pathlib import Path
from threading import Timer

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1)


def create_app(scan, clean, token, host):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    lock = asyncio.Lock()
    origin = "http://" + host

    @app.middleware("http")
    async def guard(request: Request, call_next):
        headers = request.headers
        supplied = (
            request.query_params.get("token", "")
            if request.url.path == "/"
            else headers.get("x-agentsweep-token", "")
        )
        if (
            headers.getlist("host") != [host]
            or headers.getlist("origin") not in ([], [origin])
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

    @app.get("/")
    async def index():
        return HTMLResponse(Path(__file__).with_name("index.html").read_text("utf-8"))

    @app.get("/disk")
    async def disk():
        return {
            "free": clean.fs.free(),
            "total": shutil.disk_usage("C:/").total,
            "categories": list(scan.cleaners),
        }

    @app.post("/scan")
    async def start():
        if lock.locked():
            raise HTTPException(409, "Beschäftigt")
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

    @app.post("/clean")
    async def clean_items(body: Selection):
        if lock.locked():
            raise HTTPException(409, "Beschäftigt")
        async with lock:
            try:
                return await clean.clean(body.ids)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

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
