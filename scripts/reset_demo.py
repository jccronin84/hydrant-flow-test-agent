"""Clear the local demo state: database and stored copies of submissions. Source data is not touched."""

import shutil
from pathlib import Path

RUNTIME = Path(__file__).resolve().parents[1] / "data" / "runtime"
if RUNTIME.exists():
    shutil.rmtree(RUNTIME)
print("Cleared data/runtime. Restart the app to reload the seeded history.")
