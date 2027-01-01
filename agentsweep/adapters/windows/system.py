import _winapi
from pathlib import Path

from agentsweep.adapters.system import extended


def check_unused(path: Path):
    delete_access = 0x00010000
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
