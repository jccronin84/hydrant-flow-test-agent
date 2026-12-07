"""Turn a submitted file into text (emails, PDFs) or structured rows (CSV crew exports)."""

from __future__ import annotations

import csv
from pathlib import Path

import logging

from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)

from .schema import FieldTest, Outlet


def read_text(path: Path) -> str:
    path = Path(path)
    if path.suffix.lower() == ".pdf":
        return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
    return path.read_text(errors="replace")


# Column map for the utility's CMMS/crew CSV export. Deterministic: no model needed for structured data.
CSV_COLUMNS = {
    "residual_hydrant_id": "RESID_HYD", "flow_hydrant_ids": "FLOW_HYD", "test_date": "TEST_DATE",
    "test_time": "TEST_TIME", "tester_org": "CREW", "static_psi": "STATIC_PSI", "residual_psi": "RESID_PSI",
}


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def parse_crew_csv(path: Path) -> list[FieldTest]:
    out = []
    with Path(path).open(newline="") as f:
        for row in csv.DictReader(f):
            out.append(FieldTest(
                residual_hydrant_id=row.get("RESID_HYD") or None,
                flow_hydrant_ids=row.get("FLOW_HYD") or [],
                test_date=row.get("TEST_DATE") or None,
                test_time=row.get("TEST_TIME") or None,
                tester_org=row.get("CREW") or None,
                static_psi=_num(row.get("STATIC_PSI")),
                residual_psi=_num(row.get("RESID_PSI")),
                pressure_units="psi",
                outlets=[Outlet(diameter_in=_num(row.get("OUTLET_DIA_IN")), pitot_psi=_num(row.get("PITOT_PSI")),
                                coefficient=_num(row.get("OUTLET_COEF")))],
                notes=row.get("NOTES") or None,
            ))
    return out
