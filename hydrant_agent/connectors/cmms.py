"""Read-only CMMS work-order export (maintained by Operations)."""

from __future__ import annotations

import csv
from pathlib import Path
from types import MappingProxyType

from . import _ReadOnly

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "cmms" / "work_orders.csv"


class CMMSExport(_ReadOnly):
    def __init__(self, path: Path = DEFAULT_PATH):
        with Path(path).open(newline="") as f:
            self._rows = tuple(MappingProxyType(dict(r)) for r in csv.DictReader(f))
        self._sealed = True

    def work_orders_for(self, hydrant_id: str, activity: str | None = None) -> list[dict]:
        rows = [dict(r) for r in self._rows if r["ASSET_ID"] == hydrant_id]
        if activity:
            rows = [r for r in rows if r["ACTIVITY"].upper() == activity.upper()]
        return sorted(rows, key=lambda r: r["WORK_DATE"], reverse=True)

    def matching_flow_test(self, hydrant_id: str, test_date: str | None) -> dict | None:
        """The completed FLOW TEST work order for this hydrant on the test date, if any."""
        for r in self.work_orders_for(hydrant_id, "FLOW TEST"):
            if test_date and r["WORK_DATE"] == test_date:
                return r
        return None
