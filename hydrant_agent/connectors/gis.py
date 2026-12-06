"""Read-only GIS hydrant layer (GeoJSON export from the utility GIS group)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import MappingProxyType

from . import _ReadOnly

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "gis" / "hydrants.geojson"


def normalize_id(raw: str) -> str:
    s = re.sub(r"\s+", "", str(raw).upper()).replace("_", "-")
    m = re.fullmatch(r"HYD-?(\d+)", s)
    return f"HYD-{m.group(1)}" if m else s


class GISLayer(_ReadOnly):
    def __init__(self, path: Path = DEFAULT_PATH):
        fc = json.loads(Path(path).read_text())
        recs = []
        for f in fc["features"]:
            p = dict(f["properties"])
            p["lon"], p["lat"] = f["geometry"]["coordinates"]
            recs.append(MappingProxyType(p))
        self._records = tuple(recs)
        self._sealed = True

    def all_hydrants(self) -> list[dict]:
        return [dict(r) for r in self._records]

    def lookup(self, hydrant_ref: str) -> dict:
        """Resolve a hydrant reference from a field form.

        Returns {"status": "found"|"not_found"|"ambiguous", "hydrant": {...}|None, "candidates": [...]}.
        Matches the current hydrant ID first, then the legacy tag.
        """
        key = normalize_id(hydrant_ref or "")
        exact = [r for r in self._records if r["hydrant_id"] == key]
        if len(exact) == 1:
            return {"status": "found", "hydrant": dict(exact[0]), "candidates": [key]}
        legacy = [r for r in self._records if str(r.get("legacy_id", "")).upper() == key]
        if len(legacy) == 1:
            return {"status": "found", "hydrant": dict(legacy[0]), "candidates": [legacy[0]["hydrant_id"]],
                    "matched_on": "legacy_id"}
        if len(legacy) > 1:
            return {"status": "ambiguous", "hydrant": None, "candidates": [r["hydrant_id"] for r in legacy]}
        return {"status": "not_found", "hydrant": None, "candidates": []}
