import asyncio
import json
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi_canon import check_app, inspect_app
from fastapi_canon.error import Problem
from httpx import ASGITransport, AsyncClient

from agentsweep.app.services import CleanService, InvalidSelection, ScanService
from agentsweep.config import Config
from agentsweep.domain.models import Item, Report, protect
from agentsweep.paths import VOLUME_LABEL, WINDOWS
from agentsweep.web.server import _build_app, create_app

HOST = "127.0.0.1:8000"
TOKEN = "private-test-token"


def client_for(app):
    return AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://" + HOST,
        headers={"X-Agentsweep-Token": TOKEN},
    )


def check_problem(response, status, code, detail):
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert TOKEN not in response.text
    problem = Problem.model_validate(response.json())
    assert (problem.status, problem.code, problem.detail) == (status, code, detail)


def test_error_contracts():
    app = create_app(Mock(), Mock(), TOKEN, HOST)
    assert not check_app(app).issues
    contracts = {
        (*op.methods, op.path): {(error.status, error.code) for error in op.errors}
        for op in inspect_app(app).operations
    }
    assert contracts == {
        ("GET", "/"): set(),
        ("GET", "/disk"): set(),
        ("POST", "/scan"): {(409, "busy")},
        ("POST", "/clean"): {
            (409, "busy"),
            (400, "invalid_selection"),
            (400, "protected_entry"),
        },
        ("GET", "/history"): {(500, "history_unreadable")},
        ("GET", "/settings"): {(404, "settings_unavailable")},
        ("POST", "/settings"): {
            (404, "settings_unavailable"),
            (409, "settings_locked"),
            (400, "settings_rejected"),
        },
        ("POST", "/folder"): {(404, "folder_picker_unavailable")},
        ("GET", "/{name}"): {(404, "asset_missing")},
    }


def test_selection_problems(tmp_path):
    scan = ScanService([])
    item = Item(category="test", path="private-path", verdict=protect("private-reason"))
    scan.items[item.id] = item
    clean = CleanService(scan, Mock(), tmp_path / "log.jsonl")
    app = create_app(scan, clean, TOKEN, HOST)

    async def check():
        async with app.router.lifespan_context(app), client_for(app) as client:
            for ids in [["stale"], [item.id, item.id]]:
                response = await client.post("/clean", json={"ids": ids})
                check_problem(
                    response,
                    400,
                    "invalid_selection",
                    "Ungültige oder veraltete Auswahl",
                )
            response = await client.post("/clean", json={"ids": [item.id]})
            check_problem(response, 400, "protected_entry", "Geschützter Eintrag")
            assert item.path not in response.text
            assert item.verdict.reason not in response.text
            assert scan.items == {item.id: item}
            assert not clean.log.exists()

    asyncio.run(check())


def test_unexpected_value_error_stays_private():
    clean = Mock(clean=AsyncMock(side_effect=ValueError("private-error")))
    app = create_app(Mock(), clean, TOKEN, HOST)

    async def check():
        async with client_for(app) as client:
            response = await client.post("/clean", json={"ids": ["item"]})
            assert response.status_code == 500
            assert "private-error" not in response.text

    asyncio.run(check())


def test_clean_error_is_not_public_on_disk():
    clean = Mock()
    clean.fs.free.side_effect = InvalidSelection()
    app = create_app(Mock(), clean, TOKEN, HOST)

    async def check():
        async with client_for(app) as client:
            response = await client.get("/disk")
            assert response.status_code == 500
            assert "invalid_selection" not in response.text
            assert str(InvalidSelection()) not in response.text

    asyncio.run(check())


def test_disk_response(monkeypatch):
    monkeypatch.setattr("shutil.disk_usage", lambda path: Mock(total=10))
    clean = Mock()
    clean.fs.free.return_value = 5
    app = create_app(Mock(cleaners={"crx": Mock()}), clean, TOKEN, HOST)

    async def check():
        async with client_for(app) as client:
            response = await client.get("/disk")
            assert response.status_code == 200
            assert response.json() == {
                "free": 5,
                "total": 10,
                "categories": ["crx"],
                "volume": VOLUME_LABEL,
                "windows": WINDOWS,
                "settings": False,
                "missing_roots": False,
            }

    asyncio.run(check())


def test_composition_target_denies_requests_without_a_session():
    async def check():
        async with client_for(_build_app()) as client:
            for path in ["/?token=" + TOKEN, "/disk", "/openapi.json"]:
                response = await client.get(path)
                assert response.status_code == 403
                assert not response.content

    asyncio.run(check())


def test_every_operation_requires_the_session_token():
    app = create_app(Mock(), Mock(), TOKEN, HOST)

    async def check():
        async with client_for(app) as client:
            client.headers.clear()
            for op in inspect_app(app).operations:
                for method in op.methods:
                    response = await client.request(method, op.path)
                    assert response.status_code == 403, op.path
                    assert not response.content

    asyncio.run(check())


def test_unavailable_desktop_features():
    app = create_app(Mock(), Mock(), TOKEN, HOST)
    body = {"roots": [], "protected": [], "max_age_days": {}}

    async def check():
        async with client_for(app) as client:
            for response in [
                await client.get("/settings"),
                await client.post("/settings", json=body),
            ]:
                check_problem(response, 404, "settings_unavailable", "Not Found")
            response = await client.post("/folder")
            check_problem(response, 404, "folder_picker_unavailable", "Not Found")

    asyncio.run(check())


def test_unreadable_history_stays_private(tmp_path):
    # Opening a directory fails on every platform.
    app = create_app(Mock(), Mock(log=tmp_path), TOKEN, HOST)

    async def check():
        async with client_for(app) as client:
            check_problem(
                await client.get("/history"),
                500,
                "history_unreadable",
                "Das Protokoll ist nicht lesbar.",
            )

    asyncio.run(check())


def test_settings_problems(tmp_path):
    app = create_app(Mock(), Mock(), TOKEN, HOST, cfg=Config(roots=(tmp_path,)))
    file = tmp_path / "file"
    file.write_text("")

    async def check():
        async with client_for(app) as client:
            for root, detail in [
                ("relative", "Absolute Pfade ohne .. und ganze Tage angeben."),
                (str(file), f"Bitte einen Projektordner wählen: {file}"),
            ]:
                body = {"roots": [root], "protected": [], "max_age_days": {}}
                response = await client.post("/settings", json=body)
                check_problem(response, 400, "settings_rejected", detail)
            async with app.state.lock:
                response = await client.post("/settings", json=body)
            check_problem(
                response,
                409,
                "settings_locked",
                "Ein Vorgang läuft noch. Bitte erneut speichern.",
            )

    asyncio.run(check())


def test_guard_and_fastapi_errors():
    app = create_app(Mock(), Mock(), TOKEN, HOST)

    async def check():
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
            assert denied.status_code == 403
            assert not denied.content
            client.headers.clear()
            denied = await client.post("/clean", content=b"{")
            assert denied.status_code == 403
            assert not denied.content
            denied = await client.post("/scan", params={"token": TOKEN})
            assert denied.status_code == 403
            assert not denied.content

    asyncio.run(check())


@pytest.mark.parametrize("cancel", [True, False])
def test_busy_until_scan_ends(cancel):
    started = asyncio.Event()
    finish = asyncio.Event()
    scan = Mock(items={"partial": object()})
    report = Report(results=[], gained=0, free=5)
    clean = Mock(clean=AsyncMock(return_value=report))

    async def stream():
        yield "first", []
        started.set()
        await finish.wait()
        yield "last", []

    scan.scan = stream
    app = create_app(scan, clean, TOKEN, HOST)

    async def check():
        async with client_for(app) as client, asyncio.timeout(5):
            task = asyncio.create_task(client.post("/scan"))
            await started.wait()
            for path in ["/scan", "/clean"]:
                response = await client.post(path, json={"ids": ["item"]})
                check_problem(response, 409, "busy", "Beschäftigt")
            clean.clean.assert_not_awaited()
            if cancel:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert scan.items == {}
            else:
                finish.set()
                response = await task
                assert response.headers["content-type"] == "application/x-ndjson"
                assert response.text.endswith("\n")
                assert [json.loads(line) for line in response.text.splitlines()] == [
                    {"category": "first", "items": []},
                    {"category": "last", "items": []},
                ]
                assert "partial" in scan.items
            response = await client.post("/clean", json={"ids": ["item"]})
            assert response.status_code == 200
            assert response.json() == {"results": [], "gained": 0, "free": 5}
            clean.clean.assert_awaited_once_with(["item"])

    asyncio.run(check())
