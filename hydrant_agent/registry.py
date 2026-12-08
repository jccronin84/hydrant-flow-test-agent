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


def exists(clause_id: str) -> bool:
    return clause_id in clauses()


def is_standard(clause_id: str) -> bool:
    return exists(clause_id) and not get(clause_id)["source"].startswith("Utility")


def is_pinned(clause_id: str) -> bool:
    """A standards entry the engineer can rely on: verified, with section, page and a quote."""
    if not exists(clause_id):
        return False
    c = get(clause_id)
    return bool(c.get("verified") and c.get("section") not in (None, "TBD") and c.get("page") and c.get("quote"))


def cite(clause_id: str) -> str:
    """Short citation, e.g. 'AWWA M17 (5th ed., 2016), Ch. 6 Flow Tests, step 3b, p. 53'."""
    if not exists(clause_id):  # cited by a record staged before the registry changed
        return f"[{clause_id}, retired citation]"
    c = get(clause_id)
    if not is_standard(clause_id):
        return f"{c['source']} [{clause_id}]"
    if not is_pinned(clause_id):
        return f"{c['source']} [{clause_id}, section not yet pinned]"
    ed = f" ({c['edition']})" if c.get("edition") not in (None, "TBD") else ""
    return f"{c['source']}{ed}, {c['section']}, p. {c['page']}"


def cite_all(clause_ids: list[str]) -> str:
    return " · ".join(cite(i) for i in clause_ids)


def pinned_quotes(clause_ids: list[str]) -> list[dict]:
    """The pinned passages to show beside a finding (standards entries only)."""
    out = []
    for i in clause_ids:
        if is_standard(i) and is_pinned(i):
            c = get(i)
            out.append({"clause_id": i, "citation": cite(i), "quote": " ".join(c["quote"].split()),
                        "pdf_page": c.get("pdf_page")})
    return out
