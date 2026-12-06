"""Clause registry: the citable rules behind every finding (registry/clauses.yaml)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

REGISTRY_PATH = Path(__file__).resolve().parents[1] / "registry" / "clauses.yaml"


@lru_cache(maxsize=1)
def clauses() -> dict[str, dict]:
    data = yaml.safe_load(REGISTRY_PATH.read_text())
    return {c["id"]: c for c in data["clauses"]}


def get(clause_id: str) -> dict:
    return clauses()[clause_id]


def value(clause_id: str):
    return clauses()[clause_id]["value"]


def cite(clause_id: str) -> str:
    """Short citation string, e.g. 'NFPA 291, cl. 4.3 (p. 12)' or 'NFPA 291 [NFPA291-MIN-DROP, clause not yet verified]'."""
    c = get(clause_id)
    if not c.get("verified") or c.get("clause") in (None, "TBD"):
        return f"{c['source']} [{clause_id}, clause not yet verified]"
    if c.get("clause") == "n/a":
        return f"{c['source']} [{clause_id}]"
    page = f", p. {c['page']}" if c.get("page") else ""
    return f"{c['source']}, cl. {c['clause']}{page} [{clause_id}]"
