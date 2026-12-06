"""Validated shape of one extracted flow test. LLM output is never trusted until it passes this."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field, field_validator


class Outlet(BaseModel):
    diameter_in: float | None = None
    pitot_psi: float | None = None
    coefficient: float | None = None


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

    @field_validator("test_date")
    @classmethod
    def _date(cls, v):
        if v is None:
            return v
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise ValueError("test_date must be YYYY-MM-DD")
        return v

    @field_validator("flow_hydrant_ids", mode="before")
    @classmethod
    def _ids(cls, v):
        if v is None:
            return []
        if isinstance(v, str):
            return [s.strip() for s in re.split(r"[;,]", v) if s.strip()]
        return v
