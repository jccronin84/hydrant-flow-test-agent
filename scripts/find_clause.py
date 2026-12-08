"""Find a rule in your licensed standards (standards/*.pdf) so you can pin it in registry/clauses.yaml.

Usage:
  python scripts/find_clause.py "20 psi"
  python scripts/find_clause.py "0.54" --doc NFPA
  python scripts/find_clause.py "at least 10 psi" --doc 291 --width 300

Prints every match: file, PDF page, the printed page number if one is found near the top or bottom of the
page, and the text around the match. Searches exact words (case-insensitive, any spacing), not keywords.
Nothing is written anywhere; this only reads your local copies.
"""

from __future__ import annotations

import argparse
import logging
import re
from pathlib import Path

from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)
STANDARDS = Path(__file__).resolve().parents[1] / "standards"


def printed_page(text: str) -> str | None:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    for ln in lines[:3] + lines[-3:]:
        m = re.search(r"(?:^|\s)(\d{1,3})$", ln) or re.match(r"^(\d{1,3})(?:\s|$)", ln)
        if m:
            return m.group(1)
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("phrase")
    ap.add_argument("--doc", default="", help="only files whose name contains this, e.g. NFPA or M17")
    ap.add_argument("--width", type=int, default=220, help="characters of context on each side")
    a = ap.parse_args()
    words = [re.escape(w) for w in a.phrase.split()]
    pat = re.compile(r"\s+".join(words), re.I)
    pdfs = [p for p in sorted(STANDARDS.glob("*.pdf")) if a.doc.lower() in p.name.lower()]
    if not pdfs:
        print(f"No PDFs in {STANDARDS} matching '{a.doc}'.")
        return
    hits = 0
    for pdf in pdfs:
        try:
            pages = list(PdfReader(str(pdf)).pages)
        except Exception as e:  # e.g. AES-protected PDF without the cryptography package
            print(f"\n!!! Could not open {pdf.name}: {e}")
            print("    If it mentions 'cryptography', run: pip install cryptography")
            continue
        for n, page in enumerate(pages, 1):
            text = page.extract_text() or ""
            flat = " ".join(text.split())
            for m in pat.finditer(flat):
                hits += 1
                s, e = max(0, m.start() - a.width), min(len(flat), m.end() + a.width)
                pp = printed_page(text)
                print(f"\n=== {pdf.name} | PDF page {n}" + (f" | printed page {pp}" if pp else ""))
                print(("..." if s else "") + flat[s:m.start()] + ">>" + m.group(0) + "<<" + flat[m.end():e]
                      + ("..." if e < len(flat) else ""))
    print(f"\n{hits} match(es). Copy the section, printed page, PDF page and one or two sentences into "
          "registry/clauses.yaml, then set verified: true.")


if __name__ == "__main__":
    main()
