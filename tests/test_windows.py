import asyncio
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import psutil
import pytest
from httpx import ASGITransport, AsyncClient
from playwright.async_api import async_playwright

from agentsweep import config
from agentsweep.adapters.system import LocalFS, extended
from agentsweep.cli import services
from agentsweep.config import Ages, Config
from agentsweep.domain.models import Item, allow
from agentsweep.web.server import create_app


def git(path, *args):
    return subprocess.check_output(["git", "-C", path, *args], text=True).strip()


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "TEMP", tmp_path)
    p = tmp_path / "repo"
    p.mkdir()
    git(p, "init", "-b", "main")
    git(p, "config", "user.name", "Test")
    git(p, "config", "user.email", "test@example.org")
    (p / "package-lock.json").write_text("{}")
    (p / "package.json").write_text("{}")
    (p / ".gitignore").write_text(".env\nsecret.txt\nnode_modules/\ndist/\n")
    git(p, "add", ".")
    git(p, "commit", "-m", "init")
    return p


@pytest.fixture
def workspace(project):
    scan, clean = services(
        Config(
            roots=(project.parent,),
            max_age_days=Ages(worktrees=0, deps=0, builds=0, browser_profiles=0),
        )
    )
    clean.log = project.parent / "log.jsonl"
    return scan, clean


def read(workspace, category):
    async def run():
        return [i async for _, items in workspace[0].scan([category]) for i in items]

    return asyncio.run(run())


def remove(workspace, *items):
    return asyncio.run(workspace[1].clean([i.id for i in items])).results


def worktree(p):
    w = p.parent / "branch"
    git(p, "worktree", "add", "-b", "topic", str(w))
    return w


@pytest.mark.parametrize(
    "kind", ["changed", "new", ".env", "secret.txt", "detached", "locked", "staged"]
)
def test_protected_worktrees(workspace, project, kind):
    w = worktree(project)
    if kind == "locked":
        git(project, "worktree", "lock", str(w))
    elif kind == "detached":
        git(w, "switch", "--detach")
        git(w, "commit", "--allow-empty", "-m", "detached")
    else:
        (w / ("package.json" if kind == "changed" else kind)).write_text("private")
        if kind == "staged":
            git(w, "add", ".")
    (item,) = read(workspace, "worktrees")
    assert not item.verdict.allowed
    with pytest.raises(ValueError):
        remove(workspace, item)
    assert w.exists()


def test_remove_worktree_keeps_unmerged_branch(workspace, project):
    w = worktree(project)
    git(w, "commit", "--allow-empty", "-m", "unmerged")
    head = git(w, "rev-parse", "HEAD")
    (w / "node_modules").mkdir()
    (w / "node_modules/lib").write_text("library")
    (item,) = read(workspace, "worktrees")
    assert item.verdict.allowed, item
    (outcome,) = remove(workspace, item)
    assert outcome.success, outcome
    assert not w.exists()
    assert git(project, "rev-parse", "topic") == head


def publish(p, name="main"):
    """Record the commit as a branch of origin, as a fetch would."""
    git(p, "update-ref", "refs/remotes/origin/" + name, "main")


def branches(p):
    return git(p, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()


def test_merged_worktree_takes_its_branch_along(workspace, project):
    w = worktree(project)
    git(w, "commit", "--allow-empty", "-m", "work")
    publish(project)
    (item,) = read(workspace, "worktrees")
    assert "Branch bleibt erhalten" in item.verdict.reason
    git(project, "merge", "--no-ff", "-m", "merge", "topic")
    publish(project)
    (outcome,) = remove(workspace, item)
    assert not outcome.success, outcome
    assert w.exists()
    (item,) = read(workspace, "worktrees")
    assert "in origin/main enthalten" in item.verdict.reason
    (outcome,) = remove(workspace, item)
    assert outcome.success and "Branch topic" in outcome.reason, outcome
    assert not w.exists()
    assert branches(project) == ["main"]


def test_only_merged_unused_branches_are_removed(workspace, project):
    w = worktree(project)
    git(w, "commit", "--allow-empty", "-m", "work")
    git(project, "branch", "open", "topic")
    git(project, "branch", "done")
    assert read(workspace, "branches") == []
    publish(project)
    # Git can keep the refs of origin in the packed file alone.
    git(project, "pack-refs", "--all")
    shutil.rmtree(project / ".git/refs/remotes")
    found = {i.path.rpartition(" · ")[2]: i for i in read(workspace, "branches")}
    assert {name: i.verdict.allowed for name, i in found.items()} == {
        "done": True,
        "open": False,
        "topic": False,
    }
    assert str(w) in found["topic"].verdict.reason
    with pytest.raises(ValueError):
        remove(workspace, found["open"])
    found = {i.path.rpartition(" · ")[2]: i for i in read(workspace, "branches")}
    git(project, "branch", "-f", "done", "open")
    (outcome,) = remove(workspace, found["done"])
    assert not outcome.success, outcome
    git(project, "branch", "-f", "done", "main")
    (done,) = [i for i in read(workspace, "branches") if i.verdict.allowed]
    (outcome,) = remove(workspace, done)
    assert outcome.success, outcome
    assert branches(project) == ["main", "open", "topic"]


def test_default_branch_follows_origin_head(workspace, project):
    git(project, "branch", "trunk")
    git(project, "branch", "done")
    publish(project)
    publish(project, "trunk")
    git(
        project, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk"
    )
    found = {i.path.rpartition(" · ")[2]: i for i in read(workspace, "branches")}
    assert {name: i.verdict.allowed for name, i in found.items()} == {
        "done": True,
        "main": False,
    }


def test_changed_after_scan(workspace, project):
    w = worktree(project)
    (item,) = read(workspace, "worktrees")
    (w / ".env").write_text("private")
    assert not remove(workspace, item)[0].success
    assert (w / ".env").read_text() == "private"


def test_cache_requires_signature_and_main_repo_ownership(workspace, project):
    w = worktree(project)
    cache = w / ".pytest_cache"
    cache.mkdir()
    (cache / ".gitignore").write_text("*\n")
    (cache / "CACHEDIR.TAG").write_text("missing signature")
    # This invalid Git fixture must not register the same worktree twice.
    (project / "nested/.git/worktrees").mkdir(parents=True)
    (item,) = read(workspace, "worktrees")
    assert not item.verdict.allowed
    (cache / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55\n")
    (item,) = read(workspace, "worktrees")
    assert item.verdict.allowed, item
    (cache / ".env").write_text("private")
    assert not remove(workspace, item)[0].success
    assert (cache / ".env").exists()


def test_junction_long_path_readonly_and_hardlink(workspace, project):
    _winapi = pytest.importorskip("_winapi")
    target = project.parent / "untouched"
    target.mkdir()
    file = target / "data"
    file.write_bytes(b"keep")
    dep = project / "node_modules"
    dep.mkdir()
    _winapi.CreateJunction(str(target), str(dep / "junction"))
    os.link(file, dep / "shared")
    deep = dep / ("a" * 120) / ("b" * 120)
    os.makedirs(extended(deep))
    with open(extended(deep / "data"), "wb") as stream:
        stream.write(b"hello")
    os.chmod(extended(deep / "data"), stat.S_IREAD)
    (item,) = read(workspace, "deps")
    assert (item.size, item.shared) == (5, 4), item
    (outcome,) = remove(workspace, item)
    assert outcome.success, outcome
    assert not dep.exists()
    assert file.read_bytes() == b"keep"
    assert json.loads(workspace[1].log.read_text("utf8"))["result"]["success"]


def test_path_escape_and_protection(project):
    fs = LocalFS(Config(roots=(project,), protected=(project / "keep",)))
    outside = project.parent / "outside"
    outside.mkdir()
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(outside), str(project / "link"))
    else:
        (project / "link").symlink_to(outside, target_is_directory=True)
    for path in [
        outside,
        project,
        project / "keep",
        project / "link",
        project / "link/sub",
        project / "../outside",
        config.BROWSER_ROOTS[0],
    ]:
        with pytest.raises(ValueError):
            fs.check(path, (project,))


def test_build_and_continuation(workspace, project):
    for name in ("dist", ".next", "target"):
        (project / name).mkdir()
    items = read(workspace, "builds")
    assert len(items) == 2
    assert [Path(i.path).name for i in items if i.verdict.allowed] == ["dist"]
    assert remove(workspace, next(i for i in items if i.verdict.allowed))[0].success
    assert (project / ".next").exists()
    assert (project / "target").exists()


def test_age_and_newer_generated_files(project):
    p = project / ".venv"
    p.mkdir()
    (p / "pyvenv.cfg").write_text("home = C:/Python")
    (project / "uv.lock").write_text("version = 1")
    workspace = services(Config(roots=(project.parent,)))
    workspace[1].log = project.parent / "log.jsonl"
    (recent,) = read(workspace, "deps")
    assert not recent.verdict.allowed
    for path in (
        project / "package.json",
        project / "package-lock.json",
        project / ".gitignore",
        project / ".git/index",
    ):
        os.utime(path, (1_600_000_000, 1_600_000_000))
    (inactive,) = read(workspace, "deps")
    assert inactive.verdict.allowed, inactive
    (p / "new").write_text("changed")
    assert not remove(workspace, inactive)[0].success
    assert (p / "new").exists()


def test_rename_failure_skips_item(workspace, project, monkeypatch):
    dep = project / "node_modules"
    dep.mkdir()
    (item,) = read(workspace, "deps")

    def fail(*args):
        raise PermissionError("In Verwendung")

    monkeypatch.setattr(workspace[0].cleaners["deps"], "move", fail)
    (outcome,) = remove(workspace, item)
    assert not outcome.success and "In Verwendung" in outcome.reason
    assert dep.exists()


def test_default_browser_paths_cannot_be_enabled():
    for p in config.BROWSER_ROOTS:
        fs = LocalFS(Config(roots=(p.parent,), profile_dirs=(p,)))
        with pytest.raises(ValueError, match="Geschützter Pfad"):
            fs.check(p / "browser-runtime-chrome-realtest", (p,))


def profile(project, name="browser-runtime-chrome-abcdef"):
    p = project.parent / name
    p.mkdir()
    (p / "Local State").write_text("{}")
    return p


@pytest.fixture
def profile_processes(monkeypatch):
    # An unrelated, unreadable browser would protect every temporary test profile.
    processes = []
    monkeypatch.setattr(psutil, "process_iter", lambda: iter(processes))
    return processes


def test_unreadable_browser_protects_profile(workspace, project, profile_processes):
    profile(project)
    browser = Mock()
    if sys.platform != "win32":
        browser.uids.return_value.real = os.geteuid()
    browser.name.return_value = "msedge.exe"
    browser.exe.return_value = "msedge.exe"
    browser.cwd.return_value = ""
    browser.cmdline.side_effect = psutil.AccessDenied()
    profile_processes.append(browser)
    (item,) = read(workspace, "browser_profiles")
    assert not item.verdict.allowed
    assert item.verdict.reason == "Profil wird von einem Prozess verwendet"


@pytest.mark.usefixtures("profile_processes")
@pytest.mark.parametrize(
    "name",
    [
        "browserrig-chrome-foo_1234",
        "report-chrome-1234abcd",
        "HeadlessChrome1234567890",
        "vizron-chrome-1234abcd",
    ],
)
def test_extra_profile_needs_markers(workspace, project, name):
    p = project.parent / name
    p.mkdir()
    (missing,) = read(workspace, "browser_profiles")
    assert not missing.verdict.allowed
    (p / "Default/Cache").mkdir(parents=True)
    (candidate,) = read(workspace, "browser_profiles")
    assert candidate.verdict.allowed


def test_active_profile_and_partial_failure(workspace, project, profile_processes):
    busy = profile(project)
    unused = profile(project, "playwright_chromiumdev_profile-qwerty")
    items = read(workspace, "browser_profiles")
    assert len(items) == 2 and all(i.verdict.allowed for i in items)
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import time; time.sleep(120)",
            f"--user-data-dir={busy}",
        ]
    )
    try:
        profile_processes.append(psutil.Process(proc.pid))
        results = remove(workspace, *sorted(items, key=lambda i: i.path))
        assert [r.success for r in results] == [False, True], results
        assert busy.exists() and not unused.exists()
    finally:
        proc.terminate()
        proc.wait()


def test_live_edge_profile(workspace, project):
    if not Path(
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
    ).exists():
        pytest.skip("Microsoft Edge fehlt")
    p = project.parent / "browser-runtime-chrome-realtest"
    asyncio.run(check_edge(workspace, p))


@pytest.mark.usefixtures("profile_processes")
def test_web_ui(workspace, project, monkeypatch):
    if not Path(
        "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
    ).exists():
        pytest.skip("Microsoft Edge fehlt")
    p = profile(project)
    crx = workspace[0].cleaners["crx"]
    # Exercise selection across pages without writing real packages.
    monkeypatch.setattr(
        crx,
        "collect",
        lambda: [
            Item(
                category="crx",
                path=str(project.parent / f"{i}.tmp"),
                size=4096,
                verdict=allow("Test"),
            )
            for i in range(101)
        ],
    )
    workspace[0].cleaners = {
        "browser_profiles": workspace[0].cleaners["browser_profiles"],
        "crx": crx,
    }
    asyncio.run(check_ui(workspace, p))


async def check_ui(workspace, p):
    host = "127.0.0.1:8000"
    transport = ASGITransport(app=create_app(*workspace, "key", host))
    async with async_playwright() as pw, AsyncClient(transport=transport) as client:
        browser = await pw.chromium.launch(channel="msedge", headless=True)
        page = await browser.new_page()
        page.set_default_timeout(10000)

        async def route_request(route):
            req = route.request
            response = await client.request(
                req.method, req.url, headers=req.headers, content=req.post_data_buffer
            )
            await route.fulfill(
                status=response.status_code,
                headers=dict(response.headers),
                body=response.content,
            )

        await page.route("**/*", route_request)
        await page.goto(f"http://{host}/?token=key")
        await page.wait_for_selector("#browser_profiles input:enabled")
        assert await page.locator("#clean").is_disabled()
        await page.locator("#crx button").click()
        assert await page.locator("#crx .entry").count() == 100
        bulk = page.locator("#crx .row input")
        await bulk.check()
        await page.get_by_text("Weiter", exact=True).click()
        assert await page.locator("#crx .entry").count() == 1
        assert await page.locator("#crx .entry input").is_checked()
        await bulk.uncheck()
        assert await page.locator("#clean").is_disabled()
        await page.locator("#crx button[aria-expanded]").click()
        await page.locator("#browser_profiles button").click()
        await page.locator(".entry input").check()
        await page.locator("#clean").click()
        await page.locator("#cancel").click()
        assert p.exists()
        await page.locator("#clean").click()
        await page.locator("#confirm").click()
        await page.wait_for_selector("#notice:not(:empty)")
        assert "1 bereinigt" in await page.locator("#notice").inner_text()
        assert not p.exists()
        await browser.close()


async def check_edge(workspace, p):
    async with async_playwright() as pw:
        context = await pw.chromium.launch_persistent_context(
            p, channel="msedge", headless=True
        )
        try:
            (item,) = [
                i
                async for _, items in workspace[0].scan(["browser_profiles"])
                for i in items
            ]
            assert (
                workspace[0]
                .cleaners["browser_profiles"]
                .processes.busy(p, browser=True)
            )
            assert not item.verdict.allowed
            with pytest.raises(ValueError):
                await workspace[1].clean([item.id])
            assert p.exists()
        finally:
            await context.close()


@pytest.mark.usefixtures("profile_processes")
def test_web(workspace, project):
    profile(project)
    workspace[0].cleaners = {
        "browser_profiles": workspace[0].cleaners["browser_profiles"]
    }
    host = "127.0.0.1:8000"
    url = "http://" + host
    transport = ASGITransport(app=create_app(*workspace, "key", host))

    async def check():
        async with AsyncClient(transport=transport, base_url=url) as client:
            await check_api(client, url)

    asyncio.run(check())


async def check_api(client, url):
    headers = {"x-agentsweep-token": "key", "Origin": url}
    assert (await client.get("/")).status_code == 403
    assert (await client.post("/scan")).status_code == 403
    assert (await client.get("/?token=key")).status_code == 200
    assert (
        await client.post("/scan", headers={**headers, "Origin": "http://evil"})
    ).status_code == 403
    assert (
        await client.get("/disk", headers={**headers, "Host": "evil"})
    ).status_code == 403

    async def scan():
        return (await client.post("/scan", headers=headers)).json()["items"][0]

    def clean(key):
        return client.post("/clean", headers=headers, json={"ids": [key]})

    item = await scan()
    assert (await clean(item["path"])).status_code == 400
    fresh = await scan()
    assert (await clean(item["id"])).status_code == 400
    assert (await clean(fresh["id"])).json()["results"][0]["success"]
    assert (await clean(fresh["id"])).status_code == 400
