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
    "No elevation correction between the residual and flow hydrants.",
    "Is not a fire-flow approval or availability letter and carries no signature.",
]


def render_draft_report(staged: dict, hydrant: dict | None, source: dict | None) -> str:
    p = json.loads(staged["payload_json"]) if isinstance(staged.get("payload_json"), str) else staged["payload"]
    findings = json.loads(staged["findings_json"]) if isinstance(staged.get("findings_json"), str) else staged["findings"]
    f, r = p["fields"], p.get("result")
    esc = lambda x: html.escape(str(x)) if x is not None else "&mdash;"
    rows = [("Test hydrant", staged.get("residual_hydrant_id")),
            ("Flow hydrant(s)", ", ".join(f.get("flow_hydrant_ids") or [])),
            ("Test date and time", f"{f.get('test_date') or ''} {f.get('test_time') or ''}"),
            ("Tested by", f.get("tester_org")),
            ("Main diameter (GIS)", f"{hydrant['main_diameter_in']} in" if hydrant else None),
            ("Pressure zone (GIS)", hydrant.get("pressure_zone") if hydrant else None),
            ("Static pressure", f"{f['static_psi']:g} psi" if f.get("static_psi") is not None else None),
            ("Residual pressure", f"{f['residual_psi']:g} psi" if f.get("residual_psi") is not None else None)]
    out = [f"<div style='font-family:system-ui,sans-serif;max-width:760px'>",
           f"<div style='background:#fde68a;padding:8px 12px;font-weight:700'>{DRAFT_BANNER}</div>",
           f"<h2>Hydrant flow test: {esc(staged.get('residual_hydrant_id'))}</h2>",
           "<table>" + "".join(f"<tr><td style='padding-right:16px;color:#555'>{esc(k)}</td><td>{esc(v)}</td></tr>"
                               for k, v in rows) + "</table>"]
    if r:
        out.append("<h3>Results (computed in Python, calcs.py)</h3><table>")
        bases = r.get("outlet_flow_basis") or ["computed"] * len(r["outlet_flows_gpm"])
        used = [o for o in f["outlets"] if (o.get("diameter_in") and o.get("pitot_psi")) or o.get("reported_flow_gpm")]
        for i, (o, q, b) in enumerate(zip(used, r["outlet_flows_gpm"], bases), 1):
            if b == "computed":
                desc = (f"{o['diameter_in']:g} in, pitot {o['pitot_psi']:g} psi, C = {o.get('coefficient') or 0.9:g}")
            else:
                desc = "flow as reported by the tester (pitot or outlet size not provided)"
            out.append(f"<tr><td>Outlet {i}: {desc}</td><td>{q:,.0f} gpm</td></tr>")
        out.append(f"<tr><td>Total test flow</td><td><b>{r['total_flow_gpm']:,.0f} gpm</b></td></tr>"
                   f"<tr><td>Pressure drop</td><td>{r['pressure_drop_psi']:g} psi ({r['pressure_drop_pct']:.1f}%)</td></tr>"
                   f"<tr><td>Available flow at {r['rating_psi']:g} psi residual</td>"
                   f"<td><b>{r.get('flow_at_rating_rounded_gpm') or r['flow_at_rating_gpm']:,.0f} gpm</b> "
                   f"(computed {r['flow_at_rating_gpm']:,.0f} gpm; rounded per NFPA 291 4.10.2.3)</td></tr></table>")
    else:
        out.append("<p><b>No result computed.</b> The submission needs a person (see findings).</p>")
    out.append("<h3>Findings</h3><ul>")
    from . import registry
    for fd in findings:
        quotes = fd.get("quotes")
        if quotes is None:
            quotes = registry.pinned_quotes(fd.get("clause_ids") or [fd["clause_id"]])
        qhtml = "".join(f"<blockquote style='margin:4px 0 4px 16px;color:#444'>&ldquo;{esc(q['quote'])}&rdquo; "
                        f"<small>({esc(q['citation'])})</small></blockquote>" for q in quotes)
        out.append(f"<li><b>{esc(fd['level'].upper())} {esc(fd['code'])}</b>: {esc(fd['message'])} "
                   f"<i>({esc(fd['citation'])})</i>{qhtml}</li>")
    out.append("</ul>")
    if source:
        out.append(f"<p>Original submission: {esc(source['original_name'])} (SHA-256 {esc(source['sha256'][:16])}...)</p>")
    out.append("<h3>What this report does not do</h3><ul>" + "".join(f"<li>{esc(x)}</li>" for x in DOES_NOT_DO) + "</ul>")
    out.append(f"<div style='background:#fde68a;padding:8px 12px;font-weight:700'>{DRAFT_BANNER}</div></div>")
    return "\n".join(out)
