import argparse
import asyncio
import json
import subprocess
import sys
from collections import Counter

from .adapters.system import Commands, LocalFS, Processes
from .app.services import CleanService, ScanService, unique
from .cleaners.branches import Branches
from .cleaners.browser_profiles import BrowserProfiles
from .cleaners.builds import Builds
from .cleaners.caches import Caches
from .cleaners.deps import Dependencies
from .cleaners.docker import DockerBuildCache, DockerImages
from .cleaners.worktrees import Worktrees
from .config import Config
from .domain.models import size_text
from .paths import VOLUME_LABEL, WINDOWS

if WINDOWS:
    from .cleaners.crx import ChromiumPackages

CATEGORIES = (
    Worktrees,
    Branches,
    Dependencies,
    Builds,
    BrowserProfiles,
    *((ChromiumPackages,) if WINDOWS else ()),
    DockerImages,
    DockerBuildCache,
    Caches,
)


def services(cfg):
    fs = LocalFS(cfg)
    processes = Processes()
    cmd = Commands()
    scan = ScanService([cls(cfg, fs, processes, cmd) for cls in CATEGORIES])
    return scan, CleanService(scan, fs)


async def run(args, scan, clean):
    output_json = getattr(args, "json", False)
    categories = getattr(args, "categories", None)
    async for name, items in scan.scan(categories):
        if output_json:
            continue
        allowed = [i for i in items if i.verdict.allowed]
        print(
            f"\n{name} · {len(allowed)} von {len(items)} freigegeben · {size_text(sum(i.size for i in allowed))}",
            flush=True,
        )
        if name == "crx" and len(items) > 100:
            groups = Counter((i.verdict.allowed, i.verdict.reason) for i in items)
            for (ok, reason), count in groups.most_common(10):
                print(f"  {'frei' if ok else 'geschützt'} · {count} · {reason}")
            print(
                "  Einzelpfade über agentsweep scan crx --json oder die lokale Seite."
            )
            continue
        for i in items:
            date = (
                i.activity.astimezone().strftime("%d.%m.%Y %H:%M")
                if i.activity
                else "-"
            )
            label = "frei" if i.verdict.allowed else "geschützt"
            shared = f" + {size_text(i.shared)} verlinkt" if i.shared else ""
            print(
                f"  {label}  {i.path}  {size_text(i.size)}{shared}  {date}  {i.verdict.reason}",
                flush=True,
            )
    if output_json:
        print(json.dumps([i.model_dump(mode="json") for i in scan.items.values()]))
        return 0
    selected = unique([i for i in scan.items.values() if i.verdict.allowed])
    if not selected:
        print("Keine löschbaren Einträge.")
        return 0
    estimate = sum(i.estimated_c for i in selected)
    print(
        f"\n{len(selected)} Einträge · {size_text(estimate)} geschätzt ({VOLUME_LABEL}, ohne Docker, uv, pnpm und Hardlinks)"
    )
    if args.command == "scan":
        return 0
    if not args.yes and input("Dauerhaft aufräumen? [j/N] ").strip().lower() not in (
        "j",
        "ja",
        "y",
        "yes",
    ):
        return 0
    report = await clean.clean([i.id for i in selected])
    for item, outcome in zip(selected, report.results, strict=True):
        if item.category == "crx" and outcome.success and len(selected) > 100:
            continue
        print(f"{item.path} · {outcome.reason}")
    print(
        f"{sum(r.success for r in report.results)} bereinigt · {sum(not r.success for r in report.results)} übersprungen"
    )
    print(f"Gewinn ({VOLUME_LABEL}): {size_text(report.gained)}")
    return int(any(not i.success for i in report.results))


def main():
    parser = argparse.ArgumentParser(
        prog="agentsweep", description="Lokale Entwicklungsdateien aufräumen"
    )
    sub = parser.add_subparsers(dest="command")
    scan_args = sub.add_parser("scan", help="Nur lesen")
    scan_args.add_argument("--json", action="store_true")
    scan_args.add_argument(
        "categories", nargs="*", help=", ".join(c.id for c in CATEGORIES)
    )
    clean = sub.add_parser("clean", help="Vorschau und Bereinigung")
    clean.add_argument(
        "categories", nargs="*", help=", ".join(c.id for c in CATEGORIES)
    )
    clean.add_argument("--all", action="store_true")
    clean.add_argument("--yes", action="store_true")
    sub.add_parser("desktop", help="AgentSweep im eigenen Fenster öffnen")
    if WINDOWS:
        sub.add_parser("compact-docker", help="Docker-Festplatte komprimieren")
    args = parser.parse_args()
    if args.command in {"scan", "clean"}:
        if set(args.categories) - {c.id for c in CATEGORIES}:
            parser.error("Unbekannte Kategorie")
        if args.command == "clean" and args.all == bool(args.categories):
            clean.error("Gültige Kategorien oder --all angeben")
        args.categories = list(dict.fromkeys(args.categories))
    try:
        if args.command == "desktop":
            from .desktop import main as launch

            return launch()
        if args.command == "compact-docker":
            from .adapters.windows.diskpart import compact

            return compact(Commands())
        cfg = Config.load()
        scan, cleaner = services(cfg)
        if args.command is None:
            from .web.server import serve

            return serve(scan, cleaner, cfg)
        return asyncio.run(run(args, scan, cleaner))
    except (
        ValueError,
        OSError,
        RuntimeError,
        EOFError,
        subprocess.SubprocessError,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
