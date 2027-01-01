"""Build on the target OS with uv run --locked --group bundle python packaging/build.py."""

import os
import platform
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import resvg_py
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
BUILD = DIST / "build"
BUNDLE = DIST / "bundle"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text("utf8"))["project"][
    "version"
]
ARCH = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64"}[
    platform.machine().lower()
]


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def freeze():
    BUILD.mkdir(parents=True, exist_ok=True)
    icon = BUILD / "AgentSweep.png"
    icon.write_bytes(
        resvg_py.svg_to_bytes(
            svg_path=str(ROOT / "agentsweep/web/mark.svg"), width=1024
        )
    )
    with Image.open(icon) as image:
        if sys.platform == "win32":
            icon = icon.with_suffix(".ico")
            image.save(icon)
        elif sys.platform == "darwin":
            icon = icon.with_suffix(".icns")
            image.save(icon)
    run(
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--windowed",
        "--onedir",
        "--noupx",
        "--name",
        "AgentSweep",
        *(("--icon", icon) if sys.platform != "linux" else ()),
        "--additional-hooks-dir",
        ROOT / "packaging/hooks",
        "--distpath",
        BUNDLE,
        "--workpath",
        BUILD,
        "--specpath",
        BUILD,
        "--osx-bundle-identifier",
        "app.agentsweep.desktop",
        "--collect-data",
        "agentsweep.web",
        "--exclude-module",
        "pytest",
        "--exclude-module",
        "playwright",
        "--exclude-module",
        "tkinter",
        "--exclude-module",
        "PIL",
        ROOT / "packaging/launch.py",
    )


def windows():
    wix = shutil.which("wix") or DIST / "wix/wix.exe"
    if not Path(wix).is_file():
        raise SystemExit(
            "WiX fehlt. Bitte dotnet tool install wix --tool-path dist/wix --version 5.0.2 ausführen."
        )
    target = DIST / f"AgentSweep-{VERSION}-windows-{ARCH}.msi"
    run(
        wix,
        "build",
        "packaging/AgentSweep.wxs",
        "-wx",
        "-arch",
        ARCH,
        "-d",
        "Version=" + VERSION,
        "-d",
        f"Bundle={BUNDLE / 'AgentSweep'}",
        "-intermediatefolder",
        BUILD / "msi",
        "-o",
        target,
    )
    return target


def macos():
    target = DIST / f"AgentSweep-{VERSION}-macos-{ARCH}.dmg"
    with tempfile.TemporaryDirectory(dir=BUILD) as temp:
        run("ditto", BUNDLE / "AgentSweep.app", Path(temp) / "AgentSweep.app")
        (Path(temp) / "Applications").symlink_to("/Applications")
        run(
            "hdiutil",
            "create",
            "-volname",
            "AgentSweep",
            "-srcfolder",
            temp,
            "-format",
            "UDZO",
            "-ov",
            target,
        )
    return target


def linux():
    arch = "amd64" if ARCH == "x64" else ARCH
    target = DIST / f"AgentSweep-{VERSION}-linux-{arch}.deb"
    with tempfile.TemporaryDirectory(dir=BUILD) as temp:
        stage = Path(temp)
        shutil.copytree(BUNDLE / "AgentSweep", stage / "opt/agentsweep", symlinks=True)
        apps = stage / "usr/share/applications"
        apps.mkdir(parents=True)
        (apps / "agentsweep.desktop").write_text(
            "[Desktop Entry]\nType=Application\nName=AgentSweep\n"
            "Exec=/opt/agentsweep/AgentSweep\nIcon=agentsweep\n"
            "Terminal=false\nCategories=Utility;System;\n",
            encoding="utf-8",
        )
        icons = stage / "usr/share/icons/hicolor/scalable/apps"
        icons.mkdir(parents=True)
        shutil.copy(ROOT / "agentsweep/web/mark.svg", icons / "agentsweep.svg")
        (stage / "DEBIAN").mkdir()
        (stage / "DEBIAN/control").write_text(
            f"Package: agentsweep\nVersion: {VERSION}\nArchitecture: {arch}\n"
            "Section: utils\nPriority: optional\nMaintainer: AgentSweep\n"
            "Depends: libegl1, libgl1, libnss3, libxkbcommon-x11-0, libx11-xcb1, "
            "libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1, libxcb-image0, "
            "libxcb-render-util0, libxcb-randr0, libxcb-shape0, libxcb-xkb1, "
            "libxcomposite1, libxdamage1, libxrandr2, libxtst6, libgbm1, "
            "libcups2 | libcups2t64, libasound2 | libasound2t64\n"
            "Recommends: git\nDescription: Lokale Speicherbereinigung für Entwicklungsprojekte\n",
            encoding="utf8",
        )
        run("dpkg-deb", "--root-owner-group", "--build", stage, target)
    return target


if __name__ == "__main__":
    os.chdir(ROOT)
    freeze()
    installer = {"win32": windows, "darwin": macos, "linux": linux}[sys.platform]()
    print(installer)
