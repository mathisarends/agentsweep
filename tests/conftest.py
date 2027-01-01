import sys

WINDOWS_ONLY = ["test_crx.py"]

collect_ignore = [] if sys.platform == "win32" else WINDOWS_ONLY
