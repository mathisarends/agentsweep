import base64
import os
import subprocess
from pathlib import Path

from agentsweep.cleaners.docker import docker
from agentsweep.config import LOCAL
from agentsweep.domain.models import size_text

from .system import plain

DISK = LOCAL / "Docker/wsl/disk/docker_data.vhdx"


def encoded(text):
    return base64.b64encode(text.encode("utf-16-le")).decode("ascii")


def diskpart(path):
    # Pass the fixed script in memory. An elevated process must never consume
    # a mutable script from the unelevated user's temporary directory.
    if any(c in str(path) for c in '"\r\n'):
        raise ValueError("Ungültiger VHDX-Pfad")
    commands = f'select vdisk file="{path}"\r\nattach vdisk readonly\r\ncompact vdisk\r\ndetach vdisk\r\nexit'
    elevated = rf"""
    $ErrorActionPreference='Stop'
    $commands=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('{encoded(commands)}'))
    $commands | & "$env:SystemRoot\System32\diskpart.exe"
    exit $LASTEXITCODE
    """
    launcher = rf"""
    $ErrorActionPreference='Stop'
    $p=Start-Process -FilePath "$PSHOME\powershell.exe" -WindowStyle Hidden -Verb RunAs -Wait -PassThru -ArgumentList '-NoProfile -NonInteractive -EncodedCommand {encoded(elevated)}'
    exit $p.ExitCode
    """
    subprocess.run(
        [
            str(
                Path(os.environ["SystemRoot"])
                / "System32/WindowsPowerShell/v1.0/powershell.exe"
            ),
            "-NoProfile",
            "-NonInteractive",
            "-EncodedCommand",
            encoded(launcher),
        ],
        check=True,
    )


def compact(cmd, *, path=DISK, confirm=input, elevate=diskpart):
    plain(path)
    before = path.stat().st_size
    print(f"{path} · {size_text(before)}")
    if confirm(
        "Docker Desktop und ALLE WSL-Distributionen werden beendet. Ungespeicherte Arbeit kann verloren gehen. Fortfahren? [j/N] "
    ).strip().lower() not in ("j", "ja"):
        return 0
    docker(cmd, "info", "--format", "{{.Name}}")
    wsl = ("wsl", "-d", "docker-desktop", "-u", "root", "--")
    mounts = cmd.run(*wsl, "findmnt", "-rn", "-t", "ext4", "-o", "TARGET").splitlines()
    mount = next(
        (
            m
            for m in mounts
            if m
            in {
                "/mnt/docker-desktop-disk",
                "/mnt/docker-desktop-disk/data",
                "/var/lib/docker",
            }
        ),
        None,
    )
    if not mount:
        raise RuntimeError("Docker-Datenpartition nicht eindeutig gefunden")
    cmd.run(*wsl, "fstrim", "-v", mount, timeout=600)
    cmd.run("docker", "desktop", "stop", timeout=180)
    cmd.run("wsl", "--shutdown", timeout=180)
    plain(path)
    elevate(path)
    after = path.stat().st_size
    print(
        f"Vorher {size_text(before)} · danach {size_text(after)} · Differenz {size_text(before - after)}"
    )
    return 0
