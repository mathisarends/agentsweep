import sys

if sys.platform != "win32":
    # This cleaner requires Win32 exclusive-delete handles.
    collect_ignore = ["test_crx.py"]
