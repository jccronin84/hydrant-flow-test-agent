"""Retrieval over the clause registry and the user's local, licensed standards (standards/*.pdf).

BM25 keyword search: fast on a laptop CPU and needs no embedding model. The
standards PDFs are indexed page by page at runtime and never committed.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from pypdf import PdfReader
from rank_bm25 import BM25Okapi

from . import registry

STANDARDS_DIR = Path(__file__).resolve().parents[1] / "standards"


def _tok(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


@lru_cache(maxsize=1)
def _index():
    docs = []
    for c in registry.clauses().values():
        docs.append({"kind": "registry", "id": c["id"], "source": c["source"], "page": c.get("page"),
                     "text": c["paraphrase"]})
    for pdf in sorted(STANDARDS_DIR.glob("*.pdf")):
        try:
            for i, page in enumerate(PdfReader(str(pdf)).pages, 1):
                txt = (page.extract_text() or "").strip()
                if len(txt) > 80:
                    docs.append({"kind": "standard", "id": f"{pdf.stem}#p{i}", "source": pdf.stem, "page": i,
                                 "text": txt})
        except Exception:
            continue  # unreadable or protected PDF: skip, registry still works
    bm = BM25Okapi([_tok(d["text"] + " " + d["source"]) for d in docs]) if docs else None
    return docs, bm


def standards_indexed() -> int:
    return sum(1 for d in _index()[0] if d["kind"] == "standard")


def search(query: str, k: int = 3, kind: str | None = None) -> list[dict]:
    docs, bm = _index()
    if not bm:
        return []
    scores = bm.get_scores(_tok(query))
    ranked = sorted(range(len(docs)), key=lambda i: scores[i], reverse=True)
    out = []
    for i in ranked:
        d = docs[i]
        if kind and d["kind"] != kind:
            continue
        if scores[i] <= 0:
            break
        out.append({"kind": d["kind"], "id": d["id"], "source": d["source"], "page": d["page"],
                    "score": round(float(scores[i]), 2), "snippet": d["text"][:300]})
        if len(out) == k:
            break
    return out


def supporting_passage(clause_id: str) -> dict | None:
    """Best matching page in the user's copy of the clause's source document, to help verify the citation."""
    c = registry.get(clause_id)
    if c["source"].startswith("Utility"):
        return None
    src = c["source"].replace("AWWA ", "").replace(" ", "").lower()
    hits = [h for h in search(c["paraphrase"], k=10, kind="standard")
            if src in h["source"].replace(" ", "").replace("_", "").lower()]
    return hits[0] if hits else None
