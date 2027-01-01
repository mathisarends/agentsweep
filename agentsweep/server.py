import socket
import webbrowser
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Thread

import uvicorn
from fastapi import FastAPI

from .app import create_app
from .config import Config
from .features.session.domain import Session


@contextmanager
def local_server(app: FastAPI) -> Iterator[tuple[str, Thread]]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = f"http://127.0.0.1:{sock.getsockname()[1]}"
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
            yield address, thread
        finally:
            server.should_exit = True
            thread.join()


def serve(config: Config) -> None:
    session = Session.start()
    with local_server(create_app(session, config)) as (address, thread):
        url = session.url(address)
        print(f"AgentSweep · {url}\nZum Beenden Strg+C", flush=True)
        webbrowser.open(url)
        while thread.is_alive():
            thread.join(0.5)
