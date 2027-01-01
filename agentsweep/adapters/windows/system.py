import _winapi
from pathlib import Path

from agentsweep.adapters.system import LocalFS as WindowsFS
from agentsweep.adapters.system import extended

__all__ = ["WindowsFS", "check_unused", "extended"]


def check_unused(path: Path):
    """Probe exclusive delete access without reading data or deleting on close."""
    delete_access = 0x00010000  # DELETE, not FILE_FLAG_DELETE_ON_CLOSE
    file_flag_open_reparse_point = 0x00200000
    handle = _winapi.CreateFile(
        extended(path),
        delete_access,
        0,
        0,
        _winapi.OPEN_EXISTING,
        file_flag_open_reparse_point,
        0,
    )
    _winapi.CloseHandle(handle)
