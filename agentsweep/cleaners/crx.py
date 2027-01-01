"""Abandoned Chromium CRX downloads and their unpacking directories in Windows Temp."""

import hashlib
import json
import os
import re
import stat
import struct
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import UTC, datetime
from itertools import batched
from pathlib import Path
from uuid import uuid4

from agentsweep import config
from agentsweep.adapters.system import extended, linked, plain
from agentsweep.adapters.windows.system import check_unused
from agentsweep.domain.models import Item, allow, protect, result
from agentsweep.domain.snapshot import check_cancelled, snapshot

from .base import Base, old_enough

DOWNLOAD = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\.tmp"
)
STAGE = re.compile(r"scoped_dir[0-9]{1,10}_[0-9]{1,20}")


def catalog(stream):
    """Read only the manifest, never extract the ZIP or run the extension."""
    with zipfile.ZipFile(stream) as archive:
        manifest = archive.getinfo("manifest.json")
        if not 0 < manifest.file_size <= 512 * 1024 or manifest.compress_type not in (
            0,
            8,
        ):
            raise ValueError("Unbekanntes Erweiterungsmanifest")
        data = json.loads(archive.read(manifest))
        if not (
            data.get("manifest_version") in (2, 3)
            and data.get("name")
            and data.get("version")
        ):
            raise ValueError("Kein Erweiterungsmanifest")
        files = set()
        dirs = set()
        for entry in archive.infolist():
            name = entry.filename.rstrip("/")
            parts = name.split("/")
            if any(not x or x in {".", ".."} or "\\" in x or ":" in x for x in parts):
                raise ValueError("Ungültiger Paketpfad")
            for i in range(1, len(parts)):
                dirs.add("/".join(parts[:i]))
            (dirs if entry.is_dir() else files).add(name)
        # Chromium inserts its own verification metadata during extraction.
        dirs.add("_metadata")
        files.add("_metadata/verified_contents.json")
        return files, dirs


def package(path, info):
    if linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Verknüpftes Paket")
    with open(extended(path), "rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise ValueError("Paket ausgetauscht")
        head = stream.read(12)
        if not head.startswith(b"Cr24\x03\0\0\0"):
            return None
        length = struct.unpack_from("<I", head, 8)[0]
        if not 0 < length <= 1024 * 1024:
            raise ValueError("Ungültiger CRX-Header")
        header = stream.read(length)
        if stream.read(4) != b"PK\x03\x04":
            raise ValueError("Kein ZIP im CRX-Paket")
        stream.seek(-22, 2)
        magic, disk, start, count, n, size, offset, comment = struct.unpack(
            "<4s4H2IH", stream.read(22)
        )
        if (
            magic != b"PK\x05\x06"
            or disk
            or start
            or comment
            or count != n
            or not 0 < n <= 10000
            or not 0 < size <= 4 * 1024 * 1024
            or length + 12 + offset + size + 22 != info.st_size
        ):
            raise ValueError("Unvollständiges CRX-Paket")
        stream.seek(length + 12 + offset)
        key = hashlib.sha256(header + stream.read(size)).hexdigest()
        cache = snapshot.get()
        names = (
            cache.read((catalog, key), lambda: catalog(stream))
            if cache
            else catalog(stream)
        )
        return key, names


def children(path):
    with os.scandir(extended(path)) as entries:
        return sorted(e.name for e in entries)


def layout(path):
    entries = children(path)
    if len(entries) != 2 or "CRX_INSTALL" not in entries:
        return None
    entries.remove("CRX_INSTALL")
    if not DOWNLOAD.fullmatch(entries[0]):
        return None
    folder = path / "CRX_INSTALL"
    s = os.lstat(extended(folder))
    if linked(s) or not stat.S_ISDIR(s.st_mode):
        raise ValueError("Unsicherer Installationsordner")
    return path / entries[0]


class ChromiumPackages(Base):
    id = "crx"

    def collect(self):
        root = config.TEMP
        plain(root)
        items = []
        # Bound open packages and in-flight futures even for large Temp folders.
        with (
            os.scandir(extended(root)) as entries,
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            paths = (
                root / e.name
                for e in entries
                if DOWNLOAD.fullmatch(e.name) or STAGE.fullmatch(e.name)
            )
            for batch in batched(paths, 256, strict=False):
                check_cancelled()
                jobs = [pool.submit(copy_context().run, self.inspect, p) for p in batch]
                for path, job in zip(batch, jobs, strict=True):
                    try:
                        item = job.result()
                        if item:
                            items.append(item)
                    except Exception as exc:
                        items.append(self.error(path, exc))
        return items

    def refresh(self, item):
        current = self.inspect(Path(item.path))
        if current is None:
            raise ValueError("Kein bekanntes CRX-Paket mehr")
        return current

    def inspect(self, path, *, original=None):
        check_cancelled()
        name = original or path.name
        staged = bool(STAGE.fullmatch(name))
        if path.parent != config.TEMP or not (staged or DOWNLOAD.fullmatch(name)):
            raise ValueError("Außerhalb des temporären Paketbereichs")
        self.fs.check(path, (config.TEMP,), file=not staged)
        archive = layout(path) if staged else path
        if archive is None:
            return None
        info = os.lstat(extended(archive))
        if original is not None:
            check_unused(archive)
        parsed = package(archive, info)
        if not parsed:
            return None
        key, (files, dirs) = parsed
        digest = hashlib.blake2b()
        size = 0
        latest = 0

        def record(rel, s):
            nonlocal size, latest
            if linked(s):
                raise ValueError("Verknüpfung im Installationsordner")
            if not stat.S_ISDIR(s.st_mode):
                if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1:
                    raise ValueError("Keine eigenständige Datei")
                size += s.st_size
            latest = max(latest, s.st_mtime, s.st_birthtime)
            digest.update(
                str(
                    (rel, s.st_ino, s.st_size, s.st_mtime_ns, s.st_birthtime_ns)
                ).encode()
            )

        def visit(folder, rel):
            record(rel, os.lstat(extended(folder)))
            for child in children(folder):
                sub = folder / child
                child_rel = rel + child
                s = os.lstat(extended(sub))
                if (
                    child.lower() in {".git", ".hg", ".svn", ".env"}
                    or child.lower().startswith(".env.")
                    or linked(s)
                ):
                    raise ValueError("Geschützter Inhalt im Installationsordner")
                if stat.S_ISDIR(s.st_mode) and child_rel in dirs:
                    visit(sub, child_rel + "/")
                elif stat.S_ISREG(s.st_mode) and child_rel in files:
                    if original is not None:
                        check_unused(sub)
                    record(child_rel, s)
                else:
                    raise ValueError("Zusätzliche Datei im Installationsordner")

        record(archive.name if staged else name, info)
        if staged:
            record(".", os.lstat(extended(path)))
            visit(path / "CRX_INSTALL", "")
        date = datetime.fromtimestamp(latest, UTC)
        days = self.cfg.max_age_days.crx
        kind = "Entpacktes CRX-Paket" if staged else "Temporärer CRX-Download"
        verdict = (
            allow(kind)
            if old_enough(date, days)
            else protect("Chromium-Paket noch zu neu")
        )
        return Item(
            category=self.id,
            path=str(path),
            size=size,
            activity=date,
            verdict=verdict,
            fingerprint=key + digest.hexdigest(),
            tool="install" if staged else "download",
        )

    def execute(self, item):
        path = Path(item.path)
        tmp = path.with_name(".agentsweep-" + uuid4().hex)
        self.fs.check(path, (config.TEMP,), file=item.tool == "download")
        os.rename(extended(path), extended(tmp))
        try:
            moved = self.inspect(tmp, original=path.name)
            if (
                not moved
                or not moved.verdict.allowed
                or moved.fingerprint != item.fingerprint
            ):
                raise ValueError("Paket beim Umbenennen verändert")
            if item.tool == "download":
                os.unlink(extended(tmp))
            else:
                self.fs.remove(tmp)
        except Exception:
            if os.path.lexists(extended(tmp)):
                os.rename(extended(tmp), extended(path))
            raise
        return result(item, True, "Temporäres Chromium-Paket entfernt")
