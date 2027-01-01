import asyncio
import base64
import json
import re
import subprocess
from unittest.mock import Mock

import pytest

from agentsweep.adapters.system import Commands, LocalFS
from agentsweep.adapters.windows.diskpart import compact
from agentsweep.cleaners.caches import Caches
from agentsweep.cleaners.docker import ENGINE, DockerBuildCache, DockerImages
from agentsweep.config import Config
from agentsweep.features.cleanup.application import CleanService, ScanService


def harness(cls, tmp_path, cmd):
    cfg = Config(roots=(tmp_path,), cache_dirs=(tmp_path / "cache",))
    fs = LocalFS(cfg)
    scan = ScanService([cls(cfg, fs, None, cmd)])

    async def read():
        return [i async for _, items in scan.scan() for i in items]

    clean = CleanService(scan, fs, tmp_path / "log.jsonl")
    return asyncio.run(read()), lambda item: asyncio.run(
        clean.clean([item.id])
    ).results[0]


def test_image_selection_and_container_refresh(tmp_path):
    unused, used = ("sha256:" + x * 64 for x in "ab")
    cmd = Mock(spec=Commands)

    def replies(in_use):
        return [
            unused + "\n" + used,
            "container",
            in_use,
            "\n".join(
                f'{image} 2020-01-01T12:00:00Z 25 ["local:tag"]'
                for image in [unused, used]
            ),
        ]

    cmd.run.side_effect = replies(used) + replies(unused)
    (a, b), clean = harness(DockerImages, tmp_path, cmd)
    assert a.verdict.allowed and not b.verdict.allowed
    assert not clean(a).success
    assert all("rm" not in call.args for call in cmd.run.call_args_list)
    cmd.run.side_effect = replies(used) * 2 + [""]
    (a, b), clean = harness(DockerImages, tmp_path, cmd)
    assert clean(a).success
    assert cmd.run.call_args.args == (
        "docker",
        "--host",
        ENGINE,
        "image",
        "rm",
        "--no-prune",
        unused,
    )


def test_buildx_limit(tmp_path):
    cmd = Mock(spec=Commands)
    record = json.dumps(
        {
            "ID": "x",
            "Shared": False,
            "Size": "23000000000",
            "Reclaimable": True,
            "CreatedAt": "2020-01-01T00:00:00Z",
        }
    )
    cmd.run.side_effect = [record, record, ""]
    (item,), clean = harness(DockerBuildCache, tmp_path, cmd)
    assert item.size == 3000000000
    assert clean(item).success
    assert cmd.run.call_args.args[-3:] == ("--max-used-space", "20GB", "--force")


def test_cache_change(tmp_path):
    p = tmp_path / "cache"
    p.mkdir()
    cmd = Mock(spec=Commands)
    cmd.run.side_effect = [str(p), str(tmp_path), str(tmp_path), str(tmp_path)]
    items, clean = harness(Caches, tmp_path, cmd)
    assert [i.verdict.allowed for i in items] == [True, False, False]
    assert not clean(items[0]).success
    assert all("prune" not in c.args for c in cmd.run.call_args_list)


def test_npm_estimate_excludes_npx_and_uncertain_caches(tmp_path):
    p = tmp_path / "cache"
    (p / "_cacache").mkdir(parents=True)
    (p / "_cacache/pkg").write_bytes(b"cache")
    (p / "_npx").mkdir()
    (p / "_npx/other").write_bytes(b"other")
    cmd = Mock(spec=Commands)
    cmd.run.return_value = str(p)
    items, _ = harness(Caches, tmp_path, cmd)
    assert sum(i.estimated_c for i in items) == 5
    assert next(i for i in items if i.tool == "npm").path == str(p / "_cacache")


def test_compact_only_after_confirmation(tmp_path):
    p = tmp_path / "docker_data.vhdx"
    p.write_bytes(b"test")
    cmd = Mock(spec=Commands)
    elevate = Mock()
    assert compact(cmd, path=p, confirm=lambda _: "n", elevate=elevate) == 0
    cmd.run.assert_not_called()
    cmd.run.side_effect = ["docker-desktop", "/mnt/docker-desktop-disk\n", "", "", ""]
    compact(cmd, path=p, confirm=lambda _: "yes", elevate=elevate)
    assert cmd.run.call_args_list[2].args[-3:] == (
        "fstrim",
        "-v",
        "/mnt/docker-desktop-disk",
    )
    assert cmd.run.call_args_list[3].args == ("docker", "desktop", "stop")
    assert cmd.run.call_args.args == ("wsl", "--shutdown")
    elevate.assert_called_once_with(p)
    cmd.run.side_effect = ["docker-desktop", "/"]
    with pytest.raises(RuntimeError):
        compact(cmd, path=p, confirm=lambda _: "y", elevate=elevate)
    elevate.assert_called_once()


def test_elevated_diskpart_script_never_touches_disk(tmp_path, monkeypatch):
    p = tmp_path / "docker_data.vhdx"
    p.write_bytes(b"test")
    cmd = Mock(spec=Commands)
    cmd.run.side_effect = ["docker-desktop", "/mnt/docker-desktop-disk\n", "", "", ""]
    run = Mock(spec=subprocess.run)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("SystemRoot", "C:/Windows")
    compact(cmd, path=p, confirm=lambda _: "ja")
    run.assert_called_once()
    (arguments,) = run.call_args.args
    launcher = base64.b64decode(arguments[-1]).decode("utf-16-le")
    (elevated,) = re.findall(r"-EncodedCommand (\S+)'", launcher)
    script = base64.b64decode(elevated).decode("utf-16-le")
    (commands,) = re.findall(r"FromBase64String\('(\S+)'\)", script)
    assert base64.b64decode(commands).decode("utf-16-le").splitlines() == [
        f'select vdisk file="{p}"',
        "attach vdisk readonly",
        "compact vdisk",
        "detach vdisk",
        "exit",
    ]
    assert "$commands | &" in script
    assert list(tmp_path.iterdir()) == [p]
