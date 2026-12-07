"""Clear the local demo state: database and stored copies of submissions. Source data is not touched.

Windows note: OneDrive sync or a running Streamlit app can lock files or folders. This script deletes
everything it can, keeps going past locked items, and lists anything left behind.
Close the app (Ctrl+C in its terminal) and pause OneDrive sync before running it.
"""

import os
import shutil
import stat
from pathlib import Path

RUNTIME = Path(__file__).resolve().parents[1] / "data" / "runtime"


def _retry(func, path, _exc):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass  # locked: reported below


if RUNTIME.exists():
    shutil.rmtree(RUNTIME, onexc=_retry)

left = [p for p in RUNTIME.rglob("*") if p.is_file()] if RUNTIME.exists() else []
if left:
    print("Could not delete these files (close the app and pause OneDrive, then run again):")
    for p in left:
        print("  ", p)
else:
    print("Cleared data/runtime (no files left; any empty folders left behind are harmless).")
    print("Restart the app to reload the seeded history.")
