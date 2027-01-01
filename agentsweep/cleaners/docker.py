import hashlib
import json
import re
from datetime import datetime

from agentsweep.paths import HOME, MACOS, WINDOWS
from agentsweep.ports.interfaces import CommandRunner

from .base import Base, Item, allow, old_enough, protect, result


def _engine():
    if WINDOWS:
        return "npipe:////./pipe/dockerDesktopLinuxEngine"
    elif MACOS and (HOME / ".docker/run/docker.sock").exists():
        return f"unix://{HOME}/.docker/run/docker.sock"
    else:
        return "unix:///var/run/docker.sock"


ENGINE = _engine()


# smelt: ignore[modeling/implicit-duration-unit] -- rename after the open Docker changes are merged
def docker(cmd: CommandRunner, *args: str, timeout: int = 60) -> str:
    return cmd.run("docker", "--host", ENGINE, *args, timeout_seconds=timeout)


# smelt: ignore[visibility/prefer-private-symbol] -- rename after the open Docker changes are merged
def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class DockerImages(Base):
    id = "docker_images"

    def inspect_many(self, kind, ids, template):
        for start in range(0, len(ids), 50):
            output = docker(
                self.cmd,
                kind,
                "inspect",
                "--format",
                template,
                *ids[start : start + 50],
            )
            yield from output.splitlines()

    def collect(self):
        images = sorted(
            set(docker(self.cmd, "image", "ls", "-aq", "--no-trunc").split())
        )
        containers = docker(self.cmd, "container", "ls", "-aq", "--no-trunc").split()
        used = set(self.inspect_many("container", containers, "{{.Image}}"))
        items = []
        for line in self.inspect_many(
            "image", images, "{{.Id}} {{.Created}} {{.Size}} {{json .RepoTags}}"
        ):
            image, created, size, tags = line.split(" ", 3)
            if not re.fullmatch("sha256:[0-9a-f]{64}", image):
                raise ValueError("Unbekannte Image-ID")
            date = datetime.fromisoformat(created)
            days = self.cfg.max_age_days.docker_images
            if image in used:
                verdict = protect("Von einem Container referenziert")
            elif not old_enough(date, days):
                verdict = protect("Image noch zu neu")
            else:
                verdict = allow(
                    f"Ungenutzt, mindestens {days} Tage alt. Lokale Builds können verloren gehen."
                )
            name = ", ".join(json.loads(tags) or []) or "Ohne Tag"
            items.append(
                Item(
                    category=self.id,
                    path=f"{name} · {image[7:19]}",
                    tool=image,
                    activity=date,
                    size=int(size),
                    verdict=verdict,
                    fingerprint=digest(line),
                )
            )
        return items

    def execute(self, item):
        docker(self.cmd, "image", "rm", "--no-prune", item.tool, timeout=600)
        return result(item, True, "Image entfernt")


class DockerBuildCache(Base):
    id = "docker_build_cache"

    def collect(self):
        lines = docker(
            self.cmd, "buildx", "du", "--builder", "default", "--format", "json"
        )
        entries = sorted(
            (json.loads(line) for line in lines.splitlines()), key=lambda e: e["ID"]
        )
        total = sum(int(e["Size"]) for e in entries)
        reclaim = sum(
            int(e["Size"]) for e in entries if e["Reclaimable"] and not e["Shared"]
        )
        limit = self.cfg.docker.build_cache_limit_gb
        excess = max(0, total - limit * 10**9)
        amount = min(excess, reclaim)
        reason = f"{total / 1e9:.2f} GB belegt, Limit {limit} GB"
        verdict = allow(reason) if amount else protect(reason + " · nichts freizugeben")
        # smelt: ignore[complexity/inline-aggregate-argument] -- repair after the open Docker changes are merged
        return [
            Item(
                category=self.id,
                path="Docker Desktop · Buildx",
                size=amount,
                activity=max(
                    (
                        datetime.fromisoformat(e.get("LastUsedAt") or e["CreatedAt"])
                        for e in entries
                    ),
                    default=None,
                ),
                fingerprint=digest(entries),
                verdict=verdict,
            )
        ]

    def execute(self, item):
        docker(
            self.cmd,
            "buildx",
            "prune",
            "--builder",
            "default",
            "--max-used-space",
            f"{self.cfg.docker.build_cache_limit_gb}GB",
            "--force",
            timeout=1800,
        )
        return result(item, True, "Build-Cache bereinigt")
