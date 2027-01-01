import asyncio
import json
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import Error, sync_playwright

from agentsweep import config
from agentsweep.adapters.system import LocalFS
from agentsweep.app import create_app
from agentsweep.config import Config
from agentsweep.domain import models
from agentsweep.domain.models import Item, allow, protect, result
from agentsweep.features.cleanup.application import CleanService, ScanService
from agentsweep.features.session.domain import Session
from agentsweep.features.settings.application import FolderPicker
from agentsweep.server import local_server


class Examples:
    def __init__(self, category, *entries):
        self.id = category
        self.entries = entries
        self.pause = False

    async def scan(self):
        if self.pause:
            self.pause = False
            await asyncio.wait_for(asyncio.Event().wait(), timeout=15)
        for path, size, allowed in self.entries:
            yield Item(
                path=str(path),
                size=size,
                category=self.id,
                verdict=allow("Test") if allowed else protect("Project in use"),
            )

    async def verify(self, item):
        return item.verdict

    async def clean(self, item):
        return result(item, True, "Removed")


@pytest.fixture
def default_settings(tmp_path, monkeypatch):
    cfg_path = tmp_path / "settings.toml"
    monkeypatch.setattr(config, "CONFIG", cfg_path)
    return Config.load()


def launch_browser(pw):
    edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    if edge.is_file():
        return pw.chromium.launch(channel="msedge", headless=True)
    try:
        return pw.chromium.launch(headless=True)
    except Error as exc:
        if "Executable doesn't exist" not in str(exc):
            raise
        pytest.skip("Install Playwright Chromium to run the UI test.")


@contextmanager
def open_page(pw):
    browser = launch_browser(pw)
    try:
        page = browser.new_page(viewport={"width": 1180, "height": 820})
        page.set_default_timeout(10000)
        yield page
    finally:
        browser.close()


def test_review_overlap_history_and_settings(default_settings, tmp_path, monkeypatch):
    monkeypatch.setattr(models, "on_volume", lambda _: True)
    project = tmp_path / "branch"
    project.mkdir()

    def examples(cfg):
        scan = ScanService(
            [
                Examples("worktrees", (project, 2_000_000, True)),
                Examples(
                    "deps",
                    (project / "node_modules", 900_000, True),
                    (tmp_path / "active", 100, False),
                ),
                builds,
                Examples("docker_images", ("<strong>local</strong>", 100, True)),
            ]
        )
        return scan, CleanService(scan, LocalFS(cfg), tmp_path / "log.jsonl")

    builds = Examples("builds")
    builds.pause = True
    session = Session.start()
    picker = FolderPicker(lambda: str(project))
    app = create_app(session, default_settings, folder_picker=picker, build=examples)
    errors = []
    with (
        sync_playwright() as pw,
        local_server(app) as (address, _),
        open_page(pw) as page,
    ):
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(session.url(address))
        assert page.locator("html").get_attribute("lang") == "en"
        assert page.get_by_role("heading", name="Free up disk space").is_visible()
        page.locator("#deps .row input").check()
        assert page.locator("#clean").is_disabled()
        page.locator("#rescan").click()
        page.wait_for_selector('#status[data-phase="stopped"]')
        assert page.locator("#selection").inner_text() == "0 items"
        assert page.locator("#deps .row input").is_disabled()
        page.locator("#rescan").click()
        page.wait_for_selector('#status[data-phase="ready"]')
        assert page.locator("#clean").is_disabled()
        assert page.locator("#builds input").is_disabled()
        page.locator("#deps .row button").click()
        assert page.locator("#deps .entry input:disabled").count() == 1
        page.locator("#deps .entry input:enabled").check()
        assert page.locator("#gain").inner_text() == "900 KB"
        page.locator("#worktrees .row input").check()
        assert page.locator("#deps .entry input:enabled").count() == 0
        assert page.locator("#selection").inner_text() == "1 item"
        assert page.locator("#gain").inner_text() == "2 MB"
        page.locator("#selectAll").click()
        assert page.locator("#selection").inner_text() == "2 items"
        assert page.locator("#gain").inner_text() == "2 MB"
        page.locator("#docker_images .row button").click()
        assert "<strong>" in page.locator("#docker_images .entry").inner_text()
        page.locator("#clean").click()
        assert "This cannot be undone" in page.locator("#warning").inner_text()
        assert "Docker images" in page.locator("#warning").inner_text()
        page.keyboard.press("Escape")
        assert not (tmp_path / "log.jsonl").exists()
        page.locator("#docker_images .row input").uncheck()
        page.locator("#clean").click()
        page.locator("#confirm").click()
        page.wait_for_selector("#notice:not(:empty)")
        page.wait_for_selector('#status[data-phase="ready"]')
        record = json.loads((tmp_path / "log.jsonl").read_text("utf8"))
        assert Path(record["path"]) == project
        page.locator('[data-view="history"]').click()
        page.wait_for_selector(".history-entry")
        assert str(project) in page.locator("#historyList").inner_text()
        builds.pause = True
        page.locator('[data-view="sweep"]').click()
        page.locator("#rescan").click()
        page.wait_for_selector("#deps .row input:enabled")
        page.locator("#settingsLink").click()
        page.locator('#roots [title="Choose folder"]').click()
        page.wait_for_function(
            'expected => document.querySelector("#roots input").value === expected',
            arg=str(project),
        )
        page.locator("#ages [name=deps]").fill("37")
        page.locator("#save").click()
        page.wait_for_selector('#status[data-phase="ready"]')
        assert Config.load().roots == (project,)
        assert Config.load().max_age_days.deps == 37
        for width in (320, 390, 760, 1024, 1440):
            page.set_viewport_size({"width": width, "height": 740})
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
        assert not errors
