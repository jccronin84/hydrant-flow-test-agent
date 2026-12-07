"""Validated shape of one extracted flow test. LLM output is never trusted until it passes this."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator


def looks_like_hydrant_id(value) -> bool:
    """An ID code (HYD-1017, H-27, 01234, FH 552A), not a location or description such as 'Elm St and 3rd'."""
    v = str(value).strip()
    return bool(re.fullmatch(r"[A-Za-z]{0,5}[- ]?\d{1,7}[A-Za-z]?", v))


class Outlet(BaseModel):
    diameter_in: float | None = None
    pitot_psi: float | None = None
    coefficient: float | None = None
    reported_flow_gpm: float | None = None   # flow the tester wrote down, e.g. read off a flow-scale gauge face

    @field_validator("reported_flow_gpm", mode="before")
    @classmethod
    def _flow(cls, v):
        if isinstance(v, str):
            v = v.replace(",", "").lower().replace("gpm", "").strip() or None
        return v


class FieldTest(BaseModel):
    residual_hydrant_id: str | None = None
    flow_hydrant_ids: list[str] = Field(default_factory=list)
    test_date: str | None = None          # YYYY-MM-DD
    test_time: str | None = None          # HH:MM
    tester_org: str | None = None
    static_psi: float | None = None
    residual_psi: float | None = None
    pressure_units: str | None = None     # "psi" when stated or clearly implied, else what was written, or null
    outlets: list[Outlet] = Field(default_factory=list)
    notes: str | None = None
    hydrant_id_from_context: bool = False
    reported_projected_flow_gpm: float | None = None  # the tester's own projection, e.g. "flow at 20 psi was 1257"
    reported_projected_at_psi: float | None = None    # the residual pressure that projection is for

    @field_validator("reported_projected_flow_gpm", "reported_projected_at_psi", mode="before")
    @classmethod
    def _num(cls, v):
        if isinstance(v, str):
            v = v.replace(",", "").lower().replace("gpm", "").replace("psi", "").strip() or None
        return v  # ID stated elsewhere in the thread ("same hydrants as before")

    @field_validator("test_date", mode="before")
    @classmethod
    def _date(cls, v):
        """Accept YYYY-MM-DD, or M/D/YY and M/D/YYYY as written in the field (converted, not guessed)."""
        if v is None or v == "":
            return None
        v = str(v).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            return v
        m = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})", v)
        if m:
            mo, d, y = int(m.group(1)), int(m.group(2)), m.group(3)
            year = int(y) + 2000 if len(y) == 2 else int(y)
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{year:04d}-{mo:02d}-{d:02d}"
        raise ValueError("test_date must be YYYY-MM-DD")

    @field_validator("flow_hydrant_ids", mode="before")
    @classmethod
    def _ids(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            v = [s.strip() for s in re.split(r"[;,]", v) if s.strip()]
        return [x for x in v if looks_like_hydrant_id(x)]   # drop street locations and descriptions

    @field_validator("residual_hydrant_id", mode="before")
    @classmethod
    def _rid(cls, v):
        return v if v is None or looks_like_hydrant_id(v) else None
