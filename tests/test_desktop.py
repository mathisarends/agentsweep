import asyncio
import json
import os
import shutil
import subprocess
import sys
from threading import Event, Timer
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import psutil
import pytest
from httpx import ASGITransport, AsyncClient

from agentsweep import config
from agentsweep.adapters import system
from agentsweep.adapters.system import LocalFS
from agentsweep.app import create_app
from agentsweep.cleaners.base import discover
from agentsweep.cli import CATEGORIES, services
from agentsweep.config import Config
from agentsweep.domain.models import Item, allow
from agentsweep.domain.snapshot import Snapshot, check_cancelled, snapshot
from agentsweep.features.cleanup.application import CleanService, ScanService
from agentsweep.features.session.domain import Session
from agentsweep.features.settings.application import FolderPicker
from agentsweep.paths import VOLUME
from agentsweep.server import local_server

HOST = "127.0.0.1:8000"
TOKEN = "fixture"
HEADERS = {"x-agentsweep-token": TOKEN}
ASSETS = {
    "/app.css": "text/css",
    "/app.js": "application/javascript",
    "/mark.svg": "image/svg+xml",
    "/inter.woff2": "font/woff2",
}


@pytest.fixture
def settings(tmp_path, monkeypatch):
    cfg_path = tmp_path / "conf/config.toml"
    monkeypatch.setattr(config, "CONFIG", cfg_path)
    cfg_path.parent.mkdir()
    cfg_path.write_text(
        "# behalten\nroots = []\nprofile_dirs = ["
        + json.dumps(str(tmp_path))
        + "]\n[max_age_days]\nbuilds = 12 # wichtig\n[docker]\nbuild_cache_limit_gb = 42\n",
        encoding="utf-8",
    )
    return Config.load()


def client_for(cfg, tmp_path):
    def build(cfg):
        scan, clean = services(cfg)
        clean.log = tmp_path / "test.jsonl"
        return scan, clean

    picker = FolderPicker(lambda: str(tmp_path))
    app = create_app(Session(TOKEN), cfg, folder_picker=picker, build=build)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://" + HOST)


def test_os_capabilities_and_local_paths(tmp_path):
    keys = [c.id for c in CATEGORIES]
    assert ("crx" in keys) == (sys.platform == "win32")
    assert set(keys) >= {"worktrees", "browser_profiles", "deps", "builds", "caches"}
    assert Config(roots=(tmp_path,)).roots == (tmp_path,)
    for invalid in ("relative", tmp_path / "../out", "a\x00b"):
        with pytest.raises(ValueError):
            Config(roots=(invalid,))


async def test_assets_and_local_endpoints(settings, tmp_path):
    async with client_for(settings, tmp_path) as client:
        for endpoint in ("disk", "history", "settings"):
            assert (await client.get("/" + endpoint)).status_code == 403
        for endpoint in ("settings", "folder"):
            assert (await client.post("/" + endpoint, json={})).status_code == 403
        for path, mime in ASSETS.items():
            response = await client.get(path)
            assert response.status_code == 200 and response.content
            assert response.headers["content-type"].startswith(mime)
            assert (
                await client.get(path, headers={"host": "foreign"})
            ).status_code == 403
        client.headers.update(HEADERS)
        assert (await client.get("/__init__.py")).status_code == 404
        disk = (await client.get("/disk")).json()
        assert disk["total"] == shutil.disk_usage(VOLUME).total
        assert (await client.post("/folder")).json() == {"path": str(tmp_path)}
        assert (await client.get("/history")).json() == []


async def test_settings_are_validated_and_preserve_advanced_options(settings, tmp_path):
    async with client_for(settings, tmp_path) as client:
        client.headers.update(HEADERS)
        original = config.CONFIG.read_bytes()
        data = (await client.get("/settings")).json()
        assert data["max_age_days"]["builds"] == 12
        body = {
            "roots": [str(tmp_path)],
            "protected": [str(tmp_path / "keep")],
            "max_age_days": {"builds": 9},
        }
        for invalid in (
            {"roots": ["relative"]},
            {"roots": [str(tmp_path / "missing")]},
            {"cache_dirs": []},
            {"max_age_days": {"new": 1}},
            {"max_age_days": {"deps": -1}},
        ):
            response = await client.post("/settings", json=body | invalid)
            assert response.status_code in {400, 422}
            assert config.CONFIG.read_bytes() == original
        response = await client.post("/settings", json=body)
        assert response.status_code == 200
        assert (await client.get("/settings")).json()["roots"] == [str(tmp_path)]
        saved = Config.load()
        assert saved.profile_dirs == settings.profile_dirs
        assert saved.docker.build_cache_limit_gb == 42
        assert saved.max_age_days.builds == 9
        assert saved.protected == (tmp_path / "keep",)
        text = config.CONFIG.read_text("utf8")
        assert "# behalten" in text and "# wichtig" in text
        edited_by_another_process = text.replace("42", "45")
        config.CONFIG.write_text(edited_by_another_process, encoding="utf-8")
        assert (await client.post("/settings", json=body)).status_code == 400
        assert Config.load().docker.build_cache_limit_gb == 45


def test_first_save_without_config(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG", tmp_path / "folder/config.toml")
    default = Config.load()
    changed = Config(roots=(tmp_path,), protected=(tmp_path / "safe",))
    changed.save(default)
    assert changed == Config.load()


async def test_history_uses_latest_complete_records(settings, tmp_path):
    log = tmp_path / "test.jsonl"
    record = {
        "time": "2026-01-01",
        "size": 1,
        "category": "deps",
        "result": {"success": True, "reason": "Entfernt"},
    }
    with log.open("wb") as file:
        file.write(b"\xff" * (1024 * 1024) + b"\n")
        for i in range(120):
            file.write(json.dumps(record | {"path": str(i)}).encode() + b"\n")
        file.write(b'null\n{"result":\n')
    async with client_for(settings, tmp_path) as client:
        rows = (await client.get("/history", headers=HEADERS)).json()
    assert [row["path"] for row in rows] == [str(i) for i in range(119, 19, -1)]


class WaitingCleaner:
    id = "builds"

    def __init__(self):
        self.stopped = Event()
        self.started = Event()

    def collect(self):
        self.started.set()
        try:
            for _ in range(1000):
                if self.stopped.wait(0.01):
                    break
                check_cancelled()
        finally:
            self.stopped.set()

    async def scan(self):
        await asyncio.to_thread(self.collect)
        yield Item(category=self.id, path="never", verdict=allow("Test"))


class ImmediateCleaner:
    id = "deps"

    async def scan(self):
        yield Item(category=self.id, path="example", verdict=allow("Test"))


@pytest.fixture
def waiting():
    cleaner = WaitingCleaner()
    yield cleaner
    cleaner.stopped.set()


def test_disconnecting_interrupts_workers_and_discards_partial_scan(waiting, tmp_path):
    scan = ScanService([waiting, ImmediateCleaner()])
    clean = CleanService(scan, LocalFS(Config(roots=())), tmp_path / "log")
    session = Session.start()
    app = create_app(session, Config(roots=()), build=lambda _: (scan, clean))
    with local_server(app) as (address, thread):
        with httpx.Client(
            base_url=address,
            headers={"x-agentsweep-token": session.token},
            trust_env=False,
        ) as client:
            with client.stream("POST", "/scan") as response:
                first = json.loads(next(response.iter_lines()))["items"][0]
                assert waiting.started.wait(timeout=5)
            assert waiting.stopped.wait(timeout=5)
            stale = client.post("/clean", json={"ids": [first["id"]]})
            assert stale.status_code == 400
            scan.cleaners.pop(waiting.id)
            assert client.post("/scan").status_code == 200
    assert not thread.is_alive()


@pytest.fixture
def running_scan():
    current = Snapshot()
    token = snapshot.set(current)
    yield current
    snapshot.reset(token)


def test_slow_scan_command_can_be_interrupted(running_scan):
    with subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(8)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        Timer(0.1, running_scan.stopped.set).start()
        with pytest.raises(asyncio.CancelledError):
            system.Commands.output(process, timeout_seconds=4)
    assert process.returncode != 0


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX symlinks and special files")
def test_posix_symlinks_and_special_files_are_safe(tmp_path):
    from agentsweep.adapters.system import measure

    fs = LocalFS(Config(roots=(tmp_path,)))
    outside = tmp_path / "source"
    outside.mkdir()
    (outside / "keep").write_text("private")
    candidate = tmp_path / "output"
    candidate.mkdir()
    symlink = candidate / "link"
    symlink.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        fs.check(symlink / "keep", (tmp_path,), file=True)
    assert measure(candidate).links
    os.mkfifo(candidate / "pipe")
    assert measure(candidate).risk
    fs.remove(candidate)
    assert (outside / "keep").read_text() == "private"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX bind mounts")
def test_nested_mounts_and_aliased_protection(tmp_path, monkeypatch):
    output = tmp_path / "dist"
    nested = output / "mounted"
    nested.mkdir(parents=True)
    mount = tmp_path / "other"
    (mount / "node_modules").mkdir(parents=True)
    monkeypatch.setattr(
        system.psutil,
        "disk_partitions",
        lambda **kw: [SimpleNamespace(mountpoint=str(p)) for p in (mount, nested)],
    )
    cfg = Config(roots=(tmp_path,))
    assert discover(cfg) == (output,)
    with pytest.raises(ValueError, match="Einhängepunkt"):
        LocalFS(cfg).check(output, cfg.roots)
    alias = tmp_path / "alias"
    alias.symlink_to(output, target_is_directory=True)
    protected = Config(roots=cfg.roots, protected=(alias / "safe",))
    with pytest.raises(ValueError, match="Geschützter Pfad"):
        LocalFS(protected).check(output, cfg.roots)


def test_mac_protection_handles_spelling_variants(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "MACOS", True)
    protected = tmp_path / "BU\u0308RO/output"
    fs = LocalFS(Config(roots=(tmp_path,), protected=(protected,)))
    with pytest.raises(ValueError, match="Geschützter Pfad"):
        fs.check(tmp_path / "Büro", (tmp_path,))
    other = tmp_path / "Büro-alt"
    other.mkdir()
    fs.check(other, (tmp_path,))


def test_mac_process_check_handles_spelling_variants(tmp_path, monkeypatch):
    monkeypatch.setattr(system, "MACOS", True)
    process = Mock(spec=psutil.Process)
    if sys.platform != "win32":
        process.uids.return_value.real = os.geteuid()
    process.name.return_value = "app"
    process.exe.return_value = ""
    process.cwd.return_value = ""
    process.cmdline.return_value = ["app", str(tmp_path / "bu\u0308ro")]
    monkeypatch.setattr(psutil, "process_iter", lambda: iter([process]))
    processes = system.Processes()
    assert processes.busy(tmp_path / "Büro")
    assert not processes.busy(tmp_path / "Garten")
