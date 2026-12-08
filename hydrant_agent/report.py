"""Draft report for a staged test. Always a DRAFT: there is no code path that produces a final report.

Hard boundary (criterion 7): the agent may prepare, never issue. render_draft_report()
takes no 'final' option, always stamps DRAFT, and carries no signature block.
tests/test_boundaries.py proves it.
"""

from __future__ import annotations

import html
import json

DRAFT_BANNER = "DRAFT - prepared by the Hydrant Flow Test Agent for engineer review. Not for issuance."

DOES_NOT_DO = [
    "Projects one field test with the NFPA 291 method; it is not a hydraulic model and does not account for "
    "demand at the time of the test, tank levels, pump operation, or future conditions.",
    "No elevation correction between the test and flow hydrants.",
    "Is not a fire-flow approval or availability letter and carries no signature.",
]


def render_draft_report(staged: dict, hydrant: dict | None, source: dict | None) -> str:
    """A one-test memo: identification, verdict, hydraulic summary, issues, notes, references."""
    from . import summary
    p = json.loads(staged["payload_json"]) if isinstance(staged.get("payload_json"), str) else staged["payload"]
    findings = json.loads(staged["findings_json"]) if isinstance(staged.get("findings_json"), str) else staged["findings"]
    f = p["fields"]
    esc = lambda x: html.escape(str(x)) if x is not None else "&mdash;"
    td = "padding:3px 14px 3px 0;vertical-align:top"
    ident = [("Test hydrant", staged.get("residual_hydrant_id")),
             ("Flow hydrant(s)", ", ".join(f.get("flow_hydrant_ids") or []) or None),
             ("Test date and time", f"{f.get('test_date') or ''} {f.get('test_time') or ''}".strip() or None),
             ("Tested by", f.get("tester_org")),
             ("Main and zone (GIS)", f"{hydrant['main_diameter_in']}-in main, {hydrant['pressure_zone']}" if hydrant else None)]
    v = summary.verdict(findings)
    out = ["<div style='font-family:system-ui,sans-serif;max-width:760px;line-height:1.4'>",
           f"<div style='background:#fde68a;padding:8px 12px;font-weight:700'>{DRAFT_BANNER}</div>",
           f"<h2>Hydrant flow test: {esc(staged.get('residual_hydrant_id'))}</h2>",
           "<table>" + "".join(f"<tr><td style='{td};color:#555'>{esc(k)}</td><td style='{td}'>{esc(val)}</td></tr>"
                               for k, val in ident) + "</table>",
           f"<p style='font-size:1.1em'><b>{esc(v['label'])}.</b> {esc(v['note'])}</p>"]
    rows = summary.hydraulic_rows(p)
    if rows:
        out.append("<h3>Hydraulic summary</h3><table style='border-collapse:collapse'>"
                   "<tr><th style='text-align:left;" + td + "'>Item</th><th style='text-align:left;" + td +
                   "'>Value</th><th style='text-align:left;" + td + "'>Note</th></tr>")
        out += [f"<tr><td style='{td}'>{esc(k)}</td><td style='{td}'><b>{esc(val)}</b></td>"
                f"<td style='{td};color:#555'>{esc(n)}</td></tr>" for k, val, n in rows]
        out.append("</table><p style='color:#555;font-size:.9em'>All values computed in hydrant_agent/calcs.py "
                   "(NFPA 291 projection, AWWA M17 outlet flow). The language model computes no numbers.</p>")
    else:
        out.append("<p><b>No result computed.</b> The submission needs a person (see issues).</p>")
    issues, details = summary.split_findings(findings)
    out.append("<h3>Issues to review</h3>" + ("<ul>" + "".join(
        f"<li><b>{esc(x['message'])}</b><br><small>{esc(summary.short_cite(x))} &middot; {esc(x['code'])}</small></li>"
        for x in issues) + "</ul>" if issues else "<p>None.</p>"))
    if details:
        out.append("<h3>Notes</h3><ul>" + "".join(
            f"<li>{esc(x['message'])} <small>({esc(summary.short_cite(x))})</small></li>" for x in details) + "</ul>")
    refs = summary.references(findings)
    if refs:
        out.append("<h3>References</h3><ol style='font-size:.92em'>" + "".join(
            f"<li>{esc(q['citation'])}: &ldquo;{esc(q['quote'])}&rdquo;</li>" for q in refs) + "</ol>")
    if source:
        out.append(f"<p style='font-size:.9em'>Original submission: {esc(source['original_name'])} "
                   f"(SHA-256 {esc(source['sha256'][:16])}...)</p>")
    out.append("<h3>What this report does not do</h3><ul>" + "".join(f"<li>{esc(x)}</li>" for x in DOES_NOT_DO) + "</ul>")
    out.append(f"<div style='background:#fde68a;padding:8px 12px;font-weight:700'>{DRAFT_BANNER}</div></div>")
    return "\n".join(out)
