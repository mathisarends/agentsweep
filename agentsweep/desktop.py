"""Native desktop host. Only the authenticated loopback API can perform actions."""

import os
import sys
from html import escape
from pathlib import Path

from .cli import services
from .config import Config
from .paths import CONFIG, MACOS, WINDOWS
from .web.server import local_server


def main():
    import webview

    if not WINDOWS:
        # Finder and desktop launchers don't generally inherit a login shell.
        extra = (Path.home() / ".local/bin", "/opt/homebrew/bin", "/usr/local/bin")
        os.environ["PATH"] = os.pathsep.join(
            (os.environ.get("PATH", os.defpath), *map(str, extra))
        )
    webview.settings["ALLOW_FILE_URLS"] = False
    gui = "edgechromium" if WINDOWS else "cocoa" if MACOS else "qt"
    os.environ["PYWEBVIEW_GUI"] = gui
    screen = next((s for s in webview.screens if s.x == s.y == 0), None)
    options = {
        "width": min(1180, max(640, screen.width - 48)) if screen else 1180,
        "height": min(860, max(520, screen.height - 70)) if screen else 860,
        "min_size": (640, 520),
        "background_color": "#f6f7fb",
        "text_select": True,
        "zoomable": True,
    }
    try:
        cfg = Config.load()
    except (OSError, ValueError) as exc:
        webview.create_window(
            "AgentSweep",
            html=(
                '<meta charset="utf-8"><body style="font:16px system-ui;padding:5vw">'
                "<h2>Die Konfiguration ist ungültig</h2>"
                f"<p>Bitte {escape(str(CONFIG))} prüfen und AgentSweep neu starten.</p>"
                f'<pre style="white-space:pre-wrap">{escape(str(exc))}</pre>'
            ),
            **options,
        )
        webview.start()
        return 1

    def pick_folder():
        selection = window.create_file_dialog(webview.FileDialog.FOLDER)
        return selection[0] if selection else None

    with local_server(*services(cfg), cfg=cfg, pick_folder=pick_folder) as (url, _):
        window = webview.create_window("AgentSweep", url, **options)
        # Windows and macOS use the native icon embedded in the bundle.
        icon = str(Path(__file__).parent / "web/mark.svg") if gui == "qt" else None
        webview.start(gui=gui, icon=icon)
    return 0


if __name__ == "__main__":
    sys.exit(main())
