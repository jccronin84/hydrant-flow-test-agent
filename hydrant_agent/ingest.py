"""Turn a submitted file into text (emails, PDFs) or structured rows (CSV crew exports)."""

from __future__ import annotations

import csv
from pathlib import Path

import logging

from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)

from .schema import FieldTest, Outlet


def read_eml(path: Path) -> str:
    """Decode a saved email (.eml): header summary + the plain-text body, quoted replies included.

    Uses the text/plain part (quoted-printable and base64 decoded). Falls back to the HTML part with
    tags removed when there is no plain-text part. The HTML copy is never added on top of the text.
    """
    import email
    import html
    import re
    from email import policy

    msg = email.message_from_bytes(Path(path).read_bytes(), policy=policy.default)
    head = "\n".join(f"{k}: {msg[k]}" for k in ("From", "Date", "Subject") if msg[k])
    part = msg.get_body(preferencelist=("plain",))
    if part is not None:
        body = part.get_content()
    else:
        part = msg.get_body(preferencelist=("html",))
        raw = part.get_content() if part is not None else ""
        raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
        raw = re.sub(r"(?i)<br\s*/?>|</(div|p|tr|li)>", "\n", raw)
        body = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    body = body.replace("\r\n", "\n").replace("\xa0", " ").replace("\u202f", " ")
    return f"{head}\n\n{body.strip()}\n"


def read_text(path: Path) -> str:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return "\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages)
    if suffix == ".eml":
        return read_eml(path)
    return path.read_text(encoding="utf-8", errors="replace")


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
