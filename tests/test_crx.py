import _winapi
import asyncio
import io
import json
import os
import struct
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest

from agentsweep import config
from agentsweep.adapters.windows.system import check_unused
from agentsweep.cleaners import crx
from agentsweep.cli import main, services
from agentsweep.config import Ages, Config


def download(parent, *, manifest=True):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as z:
        if manifest:
            z.writestr(
                "manifest.json",
                json.dumps(
                    {"name": "Example", "manifest_version": 3, "version": "1.0"}
                ),
            )
        z.writestr("images/icon.png", b"icon")
    # smelt: ignore[tests/nondeterministic-data] -- Chromium names downloads with a random UUID
    path = parent / f"{uuid4()}.tmp"
    path.write_bytes(
        struct.pack("<4sII", b"Cr24", 3, 6) + b"header" + stream.getvalue()
    )
    return path


def stage(root):
    folder = root / "scoped_dir321_1234567"
    folder.mkdir()
    download(folder)
    install = folder / "CRX_INSTALL"
    (install / "images").mkdir(parents=True)
    (install / "images/icon.png").write_bytes(b"icon")
    return folder, install


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TEMP", tmp_path)
    scan, clean = services(Config(roots=(), max_age_days=Ages(crx=0)))
    clean.log = tmp_path / "test-log.jsonl"
    return scan, clean


def read(workspace):
    async def scan():
        return [i async for _, items in workspace[0].scan(["crx"]) for i in items]

    return asyncio.run(scan())


def remove(workspace, items):
    return asyncio.run(workspace[1].clean([i.id for i in items]))


def test_crx_selection_and_log(workspace, tmp_path):
    keep = download(tmp_path)
    loose = download(tmp_path)
    folder, _ = stage(tmp_path)
    items = read(workspace)
    assert len(items) == 3
    assert all(i.verdict.allowed for i in items), items
    assert sum(i.estimated_c for i in items) == 3 * keep.stat().st_size + 4
    report = remove(workspace, [i for i in items if Path(i.path) != keep])
    assert len(report.results) == 2 and all(r.success for r in report.results), report
    assert keep.exists() and not folder.exists() and not loose.exists()
    logged = [
        json.loads(line) for line in workspace[1].log.read_text("utf8").splitlines()
    ]
    assert {Path(row["path"]) for row in logged} == {folder, loose}


def test_only_valid_temp_extensions(workspace, tmp_path):
    # smelt: ignore[tests/nondeterministic-data] -- Chromium names downloads with a random UUID
    (tmp_path / f"{uuid4()}.tmp").write_bytes(b"personal")
    download(tmp_path).rename(tmp_path / "my-extension.crx")
    bad = download(tmp_path)
    bad.write_bytes(bad.read_bytes()[:-50])
    download(tmp_path, manifest=False)
    nested = tmp_path / "other"
    nested.mkdir()
    download(nested)
    linked = download(tmp_path)
    os.link(linked, tmp_path / "other-link")
    assert not any(i.verdict.allowed for i in read(workspace))
    assert bad.exists() and linked.exists()


def test_recent_or_protected(workspace, tmp_path):
    path = download(tmp_path)
    for cfg in [
        Config(roots=()),
        Config(roots=(), protected=(path,), max_age_days=Ages(crx=0)),
    ]:
        (item,) = read(services(cfg))
        assert not item.verdict.allowed
        assert item.estimated_c == 0
    assert path.exists()


@pytest.mark.parametrize(
    "change", ["unexpected", "env", "junction", "modified", "hardlink", "sidecar"]
)
def test_crx_recheck(workspace, tmp_path, change):
    folder, install = stage(tmp_path)
    (item,) = read(workspace)
    assert item.verdict.allowed
    target = tmp_path / "keep"
    target.mkdir()
    (target / "data").write_text("private")
    match change:
        case "unexpected":
            (install / "other.txt").write_text("extra")
        case "env":
            (install / ".env").write_text("secret")
        case "junction":
            _winapi.CreateJunction(str(target), str(install / "link"))
        case "modified":
            (install / "images/icon.png").write_text("changed")
        case "hardlink":
            os.link(install / "images/icon.png", target / "shared")
        case "sidecar":
            (folder / "keep").write_text("keep")
    (outcome,) = remove(workspace, [item]).results
    assert not outcome.success
    assert folder.exists() and (target / "data").read_text() == "private"


def test_crx_error_does_not_stop_batch(workspace, tmp_path):
    first = download(tmp_path)
    other = download(tmp_path)
    items = sorted(read(workspace), key=lambda i: Path(i.path) != first)
    with first.open("rb"):
        report = remove(workspace, items)
    assert [r.success for r in report.results] == [False, True]
    assert first.exists() and not other.exists()


@contextmanager
def fully_shared_handle(path, access):
    handle = _winapi.CreateFile(str(path), access, 7, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        yield
    finally:
        _winapi.CloseHandle(handle)


@pytest.mark.parametrize(
    "access", [_winapi.GENERIC_READ, _winapi.GENERIC_WRITE, 0x10000]
)
def test_exclusive_probe_rejects_even_fully_shared_handles(tmp_path, access):
    p = tmp_path / "in-use"
    p.write_bytes(b"keep")
    with fully_shared_handle(p, access), pytest.raises(OSError) as exc:
        check_unused(p)
    assert exc.value.winerror == 32
    check_unused(p)
    assert p.read_bytes() == b"keep"


def test_open_file_in_install_prevents_cleanup(workspace, tmp_path):
    folder, install = stage(tmp_path)
    items = read(workspace)
    image = install / "images/icon.png"
    with image.open("rb"):
        assert not remove(workspace, items).results[0].success
    assert folder.exists() and image.read_bytes() == b"icon"
    assert not list(tmp_path.glob(".agentsweep-*"))


def test_crx_rollback(workspace, tmp_path, monkeypatch):
    p = download(tmp_path)
    items = read(workspace)

    def busy(_):
        raise PermissionError("locked")

    monkeypatch.setattr(crx, "check_unused", busy)
    assert not remove(workspace, items).results[0].success
    assert p.exists()
    assert not list(tmp_path.glob(".agentsweep-*"))


@pytest.fixture
def large_batch(workspace, tmp_path, monkeypatch):
    cfg = Config(roots=(), max_age_days=Ages(crx=0))
    monkeypatch.setattr(Config, "load", lambda: cfg)
    return [download(tmp_path) for _ in range(101)]


@pytest.mark.usefixtures("large_batch")
def test_scan_summarizes_large_batch(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["agentsweep", "scan", "crx"])
    assert main() == 0
    summary = capsys.readouterr().out
    assert "101 of 101" in summary and "individual paths" in summary


def test_json_lists_every_package_of_large_batch(large_batch, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["agentsweep", "scan", "crx", "--json"])
    assert main() == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == len(large_batch)
    assert sum(row["estimated_c"] for row in rows) == sum(
        p.stat().st_size for p in large_batch
    )
