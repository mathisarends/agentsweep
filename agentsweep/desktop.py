import os
import sys
from html import escape
from pathlib import Path

from .composition import services
from .config import Config
from .paths import CONFIG, MACOS, WINDOWS
from .web.server import local_server


def main():
    import webview

    if not WINDOWS:
        login_shell_paths = (
            Path.home() / ".local/bin",
            "/opt/homebrew/bin",
            "/usr/local/bin",
        )
        os.environ["PATH"] = os.pathsep.join(
            (os.environ.get("PATH", os.defpath), *map(str, login_shell_paths))
        )
    webview.settings["ALLOW_FILE_URLS"] = False
    gui = _webview_backend()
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
        icon_without_bundle = (
            str(Path(__file__).parent / "web/mark.svg") if gui == "qt" else None
        )
        webview.start(gui=gui, icon=icon_without_bundle)
    return 0


def _webview_backend() -> str:
    if WINDOWS:
        return "edgechromium"
    if MACOS:
        return "cocoa"
    return "qt"


if __name__ == "__main__":
    sys.exit(main())
