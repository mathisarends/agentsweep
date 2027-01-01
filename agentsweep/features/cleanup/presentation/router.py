import json
import shutil
from collections.abc import AsyncGenerator
from contextlib import aclosing

from fastapi.responses import StreamingResponse
from fastapi_canon import CanonResponse, Inject, Router

from agentsweep.domain.models import Item, Report
from agentsweep.features.cleanup.application import Cleanup
from agentsweep.paths import VOLUME, VOLUME_LABEL, WINDOWS

from . import errors
from .schemas import Disk, Selection

_JSON_LINES = "application/x-ndjson"

router = Router(tags=["cleanup"])


@router.get("/disk")
async def disk(cleanup: Inject[Cleanup]) -> Disk:
    roots = cleanup.config.roots
    return Disk(
        free=cleanup.free(),
        total=shutil.disk_usage(VOLUME).total,
        categories=cleanup.categories,
        volume=VOLUME_LABEL,
        windows=WINDOWS,
        missing_roots=bool(roots) and not any(r.is_dir() for r in roots),
    )


@router.post("/scan", response=CanonResponse.stream(_JSON_LINES), raises=[errors.BUSY])
async def scan(cleanup: Inject[Cleanup]) -> StreamingResponse:
    batches = await cleanup.scan()
    return StreamingResponse(_json_lines(batches), media_type=_JSON_LINES)


@router.post(
    "/clean",
    raises=[errors.BUSY, errors.INVALID_SELECTION, errors.PROTECTED_ENTRY],
)
async def clean(selection: Selection, cleanup: Inject[Cleanup]) -> Report:
    return await cleanup.clean(selection.ids)


async def _json_lines(
    batches: AsyncGenerator[tuple[str, list[Item]]],
) -> AsyncGenerator[str]:
    async with aclosing(batches):
        async for category, items in batches:
            rows = [i.model_dump(mode="json") for i in items]
            yield json.dumps({"category": category, "items": rows}) + "\n"
