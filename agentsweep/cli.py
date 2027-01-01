import argparse
import asyncio
import json
import subprocess
import sys
from collections import Counter

from .adapters.system import Commands
from .composition import CATEGORIES, services
from .config import Config
from .domain.models import size_text
from .features.cleanup.application import unique
from .paths import VOLUME_LABEL, WINDOWS


def main():
    parser = argparse.ArgumentParser(
        prog="agentsweep", description="Clean up local development files"
    )
    sub = parser.add_subparsers(dest="command")
    scan_args = sub.add_parser("scan", help="Scan without deleting anything")
    scan_args.add_argument("--json", action="store_true")
    scan_args.add_argument(
        "categories", nargs="*", help=", ".join(c.id for c in CATEGORIES)
    )
    clean = sub.add_parser("clean", help="Preview and clean up selected categories")
    clean.add_argument(
        "categories", nargs="*", help=", ".join(c.id for c in CATEGORIES)
    )
    clean.add_argument("--all", action="store_true")
    clean.add_argument("--yes", action="store_true")
    sub.add_parser("desktop", help="Open AgentSweep in a desktop window")
    if WINDOWS:
        sub.add_parser("compact-docker", help="Compact the Docker virtual disk")
    args = parser.parse_args()
    if args.command in {"scan", "clean"}:
        if set(args.categories) - {c.id for c in CATEGORIES}:
            parser.error("Unknown category")
        if args.command == "clean" and args.all == bool(args.categories):
            clean.error("Specify valid categories or --all")
        args.categories = list(dict.fromkeys(args.categories))
    try:
        if args.command == "desktop":
            from .desktop import main as launch

            return launch()
        if args.command == "compact-docker":
            from .adapters.windows.diskpart import compact

            return compact(Commands())
        cfg = Config.load()
        if args.command is None:
            from .server import serve

            return serve(cfg)
        return asyncio.run(_run(args, *services(cfg)))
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


async def _run(args, scan, clean):
    output_json = getattr(args, "json", False)
    categories = getattr(args, "categories", None)
    async for name, items in scan.scan(categories):
        if output_json:
            continue
        allowed = [i for i in items if i.verdict.allowed]
        allowed_size = sum(i.size for i in allowed)
        print(
            f"\n{name} · {len(allowed)} of {len(items)} eligible · {size_text(allowed_size)}",
            flush=True,
        )
        if name == "crx" and len(items) > 100:
            groups = Counter((i.verdict.allowed, i.verdict.reason) for i in items)
            for (ok, reason), count in groups.most_common(10):
                print(f"  {'eligible' if ok else 'protected'} · {count} · {reason}")
            print(
                "  See individual paths with agentsweep scan crx --json or in the app."
            )
            continue
        for i in items:
            date = (
                i.activity.astimezone().strftime("%Y-%m-%d %H:%M")
                if i.activity
                else "-"
            )
            label = "eligible" if i.verdict.allowed else "protected"
            shared = f" + {size_text(i.shared)} linked" if i.shared else ""
            print(
                f"  {label}  {i.path}  {size_text(i.size)}{shared}  {date}  {i.verdict.reason}",
                flush=True,
            )
    if output_json:
        rows = [i.model_dump(mode="json") for i in scan.items.values()]
        print(json.dumps(rows))
        return 0
    deletable = [i for i in scan.items.values() if i.verdict.allowed]
    selected = unique(deletable)
    if not selected:
        print("No items eligible for cleanup.")
        return 0
    estimate = sum(i.estimated_c for i in selected)
    print(
        f"\n{len(selected)} {'item' if len(selected) == 1 else 'items'} · {size_text(estimate)} estimated ({VOLUME_LABEL}, excluding Docker, uv, pnpm and hard links)"
    )
    if args.command == "scan":
        return 0
    if not args.yes and input(
        "Permanently delete the selected items? [y/N] "
    ).strip().lower() not in (
        "j",
        "ja",
        "y",
        "yes",
    ):
        return 0
    selected_ids = [i.id for i in selected]
    report = await clean.clean(selected_ids)
    for item, outcome in zip(selected, report.results, strict=True):
        if item.category == "crx" and outcome.success and len(selected) > 100:
            continue
        print(f"{item.path} · {outcome.reason}")
    print(
        f"{sum(r.success for r in report.results)} cleaned · {sum(not r.success for r in report.results)} skipped"
    )
    print(f"Space reclaimed ({VOLUME_LABEL}): {size_text(report.gained)}")
    any_skipped = any(not i.success for i in report.results)
    return int(any_skipped)


if __name__ == "__main__":
    sys.exit(main())
