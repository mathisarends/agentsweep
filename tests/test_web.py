import asyncio
import json
import shutil
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi_canon import check_app, inspect_app
from fastapi_canon.error import Problem
from fastapi_canon.testing import running
from httpx import ASGITransport, AsyncClient

from agentsweep.app import create_app
from agentsweep.config import Config
from agentsweep.domain.models import Item, Report, protect
from agentsweep.features.cleanup.application import (
    CleanService,
    Cleanup,
    InvalidSelection,
    ScanService,
)
from agentsweep.features.session.domain import Session
from agentsweep.paths import VOLUME_LABEL, WINDOWS

HOST = "127.0.0.1:8000"
TOKEN = "private-test-token"


def app_for(scan, clean, *, config=None):
    return create_app(
        Session(TOKEN), config or Config(roots=()), build=lambda _: (scan, clean)
    )


def client_for(app):
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://" + HOST,
        headers={"X-Agentsweep-Token": TOKEN},
    )


def check_denied(response):
    assert response.status_code == 403
    check_problem(response, 403, "forbidden", None)


def check_problem(response, status, code, detail):
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["content-security-policy"].startswith("default-src 'none';")
    assert TOKEN not in response.text
    problem = Problem.model_validate(response.json())
    assert (problem.status, problem.code, problem.detail) == (status, code, detail)


def test_error_contracts():
    app = app_for(Mock(), Mock())
    assert not check_app(app).issues
    denied = (403, "forbidden")
    contracts = {
        (*op.methods, op.path): {(error.status, error.code) for error in op.errors}
        for op in inspect_app(app).operations
    }
    assert contracts == {
        ("GET", "/"): {denied},
        ("GET", "/disk"): {denied},
        ("POST", "/scan"): {denied, (409, "busy")},
        ("POST", "/clean"): {
            denied,
            (409, "busy"),
            (400, "invalid_selection"),
            (400, "protected_entry"),
        },
        ("GET", "/history"): {denied, (500, "history_unreadable")},
        ("GET", "/settings"): {denied},
        ("POST", "/settings"): {
            denied,
            (409, "settings_locked"),
            (400, "settings_rejected"),
        },
        ("POST", "/folder"): {denied, (404, "folder_picker_unavailable")},
        ("GET", "/{name}"): {denied, (404, "asset_missing")},
    }


async def test_selection_problems(tmp_path):
    scan = ScanService([])
    item = Item(category="test", path="private-path", verdict=protect("private-reason"))
    scan.items[item.id] = item
    clean = CleanService(scan, Mock(), tmp_path / "log.jsonl")
    app = app_for(scan, clean)

    async with app.router.lifespan_context(app), client_for(app) as client:
        for ids in [["stale"], [item.id, item.id]]:
            response = await client.post("/clean", json={"ids": ids})
            check_problem(
                response,
                400,
                "invalid_selection",
                "Invalid or expired selection",
            )
        response = await client.post("/clean", json={"ids": [item.id]})
        check_problem(response, 400, "protected_entry", "Protected item")
        assert item.path not in response.text
        assert item.verdict.reason not in response.text
        assert scan.items == {item.id: item}
        assert not clean.log.exists()


async def test_unexpected_value_error_stays_private():
    clean = Mock(clean=AsyncMock(side_effect=ValueError("private-error")))
    app = app_for(Mock(), clean)

    async with client_for(app) as client:
        response = await client.post("/clean", json={"ids": ["item"]})
        assert response.status_code == 500
        assert "private-error" not in response.text


async def test_clean_error_is_not_public_on_disk():
    clean = Mock(spec=CleanService)
    clean.free.side_effect = InvalidSelection()
    app = app_for(Mock(), clean)

    async with client_for(app) as client:
        response = await client.get("/disk")
        assert response.status_code == 500
        assert "invalid_selection" not in response.text
        assert str(InvalidSelection()) not in response.text


async def test_disk_response(monkeypatch):
    monkeypatch.setattr(shutil, "disk_usage", lambda path: Mock(total=10))
    clean = Mock(spec=CleanService)
    clean.free.return_value = 5
    app = app_for(Mock(cleaners={"crx": Mock()}), clean)

    async with client_for(app) as client:
        response = await client.get("/disk")
        assert response.status_code == 200
        assert response.json() == {
            "free": 5,
            "total": 10,
            "categories": ["crx"],
            "volume": VOLUME_LABEL,
            "windows": WINDOWS,
            "missing_roots": False,
        }


async def test_app_denies_the_token_of_another_session():
    app = create_app(Session.start(), Config(roots=()))
    async with client_for(app) as client:
        page = await client.get("/", params={"token": TOKEN})
        disk = await client.get("/disk")
    assert [page.status_code, disk.status_code] == [403, 403]


async def test_every_operation_requires_the_session_token():
    app = app_for(Mock(), Mock())

    operations = inspect_app(app).operations
    assert operations
    async with client_for(app) as client:
        client.headers.clear()
        for op in operations:
            for method in op.methods:
                response = await client.request(method, op.path)
                if op.path == "/{name}":
                    check_problem(response, 404, "asset_missing", "Not Found")
                else:
                    check_denied(response)


async def test_assets_are_only_served_to_the_own_page():
    app = app_for(Mock(), Mock())

    async with client_for(app) as client:
        client.headers.clear()
        assert (await client.get("/app.js")).status_code == 200
        for foreign in ({"Host": "evil"}, {"Origin": "http://evil"}):
            check_denied(await client.get("/app.js", headers=foreign))


async def test_folder_picker_needs_the_desktop_window():
    app = app_for(Mock(cleaners={}), Mock())

    async with client_for(app) as client:
        settings = await client.get("/settings")
        picked = await client.post("/folder")
    assert settings.json()["pick_folder"] is False
    check_problem(picked, 404, "folder_picker_unavailable", "Not Found")


async def test_unreadable_history_stays_private(tmp_path):
    unreadable_log = tmp_path
    app = app_for(Mock(), Mock(log=unreadable_log))

    async with client_for(app) as client:
        response = await client.get("/history")
    check_problem(
        response, 500, "history_unreadable", "Could not read the cleanup log."
    )


async def test_settings_problems(tmp_path):
    app = app_for(Mock(), Mock(), config=Config(roots=(tmp_path,)))
    file = tmp_path / "file"
    file.write_text("")
    relative_root = {"roots": ["relative"], "protected": [], "max_age_days": {}}
    file_root = relative_root | {"roots": [str(file)]}

    async with running(app) as services, client_for(app) as client:
        cleanup = await services.get(Cleanup)
        relative = await client.post("/settings", json=relative_root)
        not_a_folder = await client.post("/settings", json=file_root)
        async with cleanup.paused(grace_seconds=1):
            locked = await client.post("/settings", json=file_root)
    check_problem(
        relative,
        400,
        "settings_rejected",
        "Use absolute paths without .. and enter whole days.",
    )
    check_problem(
        not_a_folder,
        400,
        "settings_rejected",
        f"Choose a project folder: {file}",
    )
    check_problem(
        locked,
        409,
        "settings_locked",
        "Another operation is in progress. Try saving again later.",
    )


async def test_guard_and_fastapi_errors():
    app = app_for(Mock(), Mock())

    async with client_for(app) as client:
        for path in ["/docs", "/redoc", "/openapi.json"]:
            response = await client.get(path)
            check_problem(response, 404, "asset_missing", "Not Found")
        invalid = await client.post("/clean", json={"ids": []})
        assert invalid.status_code == 422
        assert invalid.json()["detail"][0]["loc"] == ["body", "ids"]
        denied = await client.post(
            "/clean", headers={"Origin": "http://evil"}, json={"ids": []}
        )
        check_denied(denied)
        client.headers.clear()
        denied = await client.post("/clean", content=b"{")
        check_denied(denied)
        denied = await client.post("/scan", params={"token": TOKEN})
        check_denied(denied)


class PausedScan:
    def __init__(self):
        self.started = asyncio.Event()
        self.finish = asyncio.Event()
        self.service = Mock(spec=ScanService, items={"partial": object()})
        self.service.scan = self.stream
        report = Report(results=(), gained=0, free=5)
        self.clean = Mock(spec=CleanService, clean=AsyncMock(return_value=report))
        self.app = app_for(self.service, self.clean)

    async def stream(self):
        yield "first", []
        self.started.set()
        await self.finish.wait()
        yield "last", []

    async def check_busy(self, client):
        await self.started.wait()
        for path in ["/scan", "/clean"]:
            response = await client.post(path, json={"ids": ["item"]})
            check_problem(response, 409, "busy", "Another operation is in progress")
        self.clean.clean.assert_not_awaited()

    async def check_available(self, client):
        response = await client.post("/clean", json={"ids": ["item"]})
        assert response.status_code == 200
        assert response.json() == {"results": [], "gained": 0, "free": 5}
        self.clean.clean.assert_awaited_once_with(["item"])


async def test_busy_until_scan_is_cancelled():
    scan = PausedScan()
    async with client_for(scan.app) as client, asyncio.timeout(5):
        task = asyncio.create_task(client.post("/scan"))
        await scan.check_busy(client)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert scan.service.items == {}
        await scan.check_available(client)


async def test_busy_until_scan_completes():
    scan = PausedScan()
    async with client_for(scan.app) as client, asyncio.timeout(5):
        task = asyncio.create_task(client.post("/scan"))
        await scan.check_busy(client)
        scan.finish.set()
        response = await task
        assert response.headers["content-type"] == "application/x-ndjson"
        assert response.text.endswith("\n")
        assert [json.loads(line) for line in response.text.splitlines()] == [
            {"category": "first", "items": []},
            {"category": "last", "items": []},
        ]
        assert "partial" in scan.service.items
        await scan.check_available(client)
