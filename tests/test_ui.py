"""Exercise the real streaming API in a disposable browser, entirely on loopback."""

import asyncio
import json
from pathlib import Path

import pytest
from playwright.sync_api import Error, sync_playwright

from agentsweep import cli, config
from agentsweep.adapters.system import LocalFS
from agentsweep.app.services import CleanService, ScanService
from agentsweep.config import Config
from agentsweep.domain import models
from agentsweep.domain.models import Item, allow, protect, result
from agentsweep.web import server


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
                verdict=allow("Test") if allowed else protect("Projekt in Verwendung"),
            )

    async def verify(self, item):
        return item.verdict

    async def clean(self, item):
        return result(item, True, "Entfernt")


def test_review_overlap_history_and_settings(tmp_path, monkeypatch):
    cfg_path = tmp_path / "settings.toml"
    monkeypatch.setattr(config, "CONFIG", cfg_path)
    monkeypatch.setattr(server, "CONFIG", cfg_path)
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
                Examples("builds"),
                Examples("docker_images", ("<strong>lokal</strong>", 100, True)),
            ]
        )
        return scan, CleanService(scan, LocalFS(cfg), tmp_path / "log.jsonl")

    cfg = Config.load()
    monkeypatch.setattr(cli, "services", examples)
    with sync_playwright() as pw:
        edge = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
        if edge.is_file():
            browser = pw.chromium.launch(channel="msedge", headless=True)
        else:
            try:
                browser = pw.chromium.launch(headless=True)
            except Error as exc:
                if "Executable doesn't exist" not in str(exc):
                    raise
                pytest.skip("Für den UI-Test bitte Playwright Chromium installieren.")
        page = browser.new_page(viewport={"width": 1180, "height": 820})
        page.set_default_timeout(10000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        scan, clean = examples(cfg)
        scan.cleaners["builds"].pause = True
        with server.local_server(
            scan, clean, cfg=cfg, pick_folder=lambda: str(project)
        ) as (url, _):
            try:
                page.goto(url)
                page.locator("#deps .row input").check()
                assert page.locator("#clean").is_disabled()
                page.locator("#rescan").click()
                page.wait_for_selector('#status[data-phase="stopped"]')
                assert page.locator("#selection").inner_text() == "0 Einträge"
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
                assert page.locator("#selection").inner_text() == "1 Eintrag"
                assert page.locator("#gain").inner_text() == "2 MB"
                page.locator("#selectAll").click()
                assert page.locator("#selection").inner_text() == "2 Einträge"
                assert page.locator("#gain").inner_text() == "2 MB"
                page.locator("#docker_images .row button").click()
                assert "<strong>" in page.locator("#docker_images .entry").inner_text()
                page.locator("#clean").click()
                assert "Docker-Images" in page.locator("#warning").inner_text()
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
                scan.cleaners["builds"].pause = True
                page.locator('[data-view="sweep"]').click()
                page.locator("#rescan").click()
                page.wait_for_selector("#deps .row input:enabled")
                page.locator("#settingsLink").click()
                page.locator('#roots [title="Ordner wählen"]').click()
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
            finally:
                browser.close()
