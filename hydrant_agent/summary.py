"""Hydraulics-first summary of a staged test, shared by the review screen and the DRAFT report.

Presentation only: every number here comes from the staged result (calcs.py) or is recomputed with calcs.py.
No check or threshold changes. Findings are grouped so the engineer sees the hydraulics and the verdict first,
then only the flags and escalations, with routine notes and references kept out of the way.
"""

from __future__ import annotations

from . import calcs, registry

# Info findings whose content is shown as rows of the hydraulic summary instead of as notes.
SHOWN_AS_ROWS = {"INFO_RATING", "INFO_HISTORY", "INFO_FLOW_CROSSCHECK", "INFO_PROJECTION_CROSSCHECK"}

VERDICTS = {
    "escalate": ("Needs a person", "🛑", "No result can be logged until an engineer resolves the escalation."),
    "flag": ("Usable with caution", "⚠️", "Result computed; review the flags before approving."),
    "ok": ("Good test", "✅", "No flags. Result computed and ready for approval."),
}


def verdict(findings: list[dict]) -> dict:
    levels = {f["level"] for f in findings}
    key = "escalate" if "escalate" in levels else "flag" if "flag" in levels else "ok"
    label, icon, note = VERDICTS[key]
    return {"key": key, "label": label, "icon": icon, "note": note}


def short_cite(finding: dict) -> str:
    """One plain citation per finding: the first pinned standard it cites, else its utility rule."""
    ids = finding.get("clause_ids") or [finding["clause_id"]]
    for cid in ids:
        if registry.is_standard(cid) and registry.is_pinned(cid):
            c = registry.get(cid)
            parts = [x.strip() for x in c["section"].split(",")]
            sec = ("§" + parts[-1].split(" (")[0]) if c["source"].startswith("NFPA") else parts[0]
            return f"{c['source']} ({c['edition']}), {sec}, p. {c['page']}"
    return "Utility practice" if registry.exists(ids[0]) else "Retired citation"


def primary_quote(finding: dict) -> dict | None:
    ids = finding.get("clause_ids") or [finding["clause_id"]]
    quotes = registry.pinned_quotes(ids)
    return quotes[0] if quotes else None


def references(findings: list[dict]) -> list[dict]:
    """Unique pinned standards cited anywhere in the record, for a References list."""
    seen, out = set(), []
    for f in findings:  # each finding's main standard only; the full list stays in the audit log
        q = primary_quote(f)
        if q and q["clause_id"] not in seen:
            seen.add(q["clause_id"])
            out.append(q)
    return out


def hydraulic_rows(payload: dict) -> list[tuple[str, str, str]]:
    """(item, value, note) rows. Empty when no result was computed (escalated record)."""
    f, r = payload["fields"], payload.get("result")
    if not r:
        return []
    rows = [
        ("Static pressure", f"{f['static_psi']:g} psi", ""),
        ("Residual pressure", f"{f['residual_psi']:g} psi", ""),
        ("Pressure drop", f"{r['pressure_drop_psi']:g} psi ({r['pressure_drop_pct']:.1f}%)",
         "AWWA M17: 10 psi minimum"),
    ]
    bases = r.get("outlet_flow_basis") or ["computed"] * len(r["outlet_flows_gpm"])
    used = [o for o in f["outlets"] if (o.get("diameter_in") and o.get("pitot_psi")) or o.get("reported_flow_gpm")]
    for i, (o, q, b) in enumerate(zip(used, r["outlet_flows_gpm"], bases), 1):
        if b == "computed":
            how = f"{o['diameter_in']:g} in, pitot {o['pitot_psi']:g} psi, C = {o.get('coefficient') or 0.9:g}"
        else:
            how = "reported by tester (unverified)"
        rows.append((f"Outlet {i} flow", f"{q:,.0f} gpm", how))
    rows.append(("Total test flow", f"{r['total_flow_gpm']:,.0f} gpm", ""))
    rounded = r.get("flow_at_rating_rounded_gpm") or calcs.round_nfpa291(r["flow_at_rating_gpm"])
    rows.append((f"Available flow at {r['rating_psi']:g} psi", f"{rounded:,.0f} gpm",
                 f"computed {r['flow_at_rating_gpm']:,.0f}; NFPA 291 rounding"))

    # The tester's own math, checked in code
    tol = float(registry.value("UTIL-FLOW-CROSSCHECK"))
    for i, (o, q, b) in enumerate(zip(used, r["outlet_flows_gpm"], bases), 1):
        if b == "computed" and o.get("reported_flow_gpm"):
            d = calcs.pct_difference(q, o["reported_flow_gpm"])
            rows.append((f"Tester's outlet {i} flow", f"{o['reported_flow_gpm']:,.0f} gpm",
                         f"computed {q:,.0f} gpm · {d:+.1f}% · {'agrees' if abs(d) <= tol else 'DIFFERS'}"))
    if f.get("reported_projected_flow_gpm"):
        at = f.get("reported_projected_at_psi") or r["rating_psi"]
        mine = calcs.projected_flow_gpm(r["total_flow_gpm"], f["static_psi"], f["residual_psi"], at)
        d = calcs.pct_difference(mine, f["reported_projected_flow_gpm"])
        rows.append((f"Tester's flow at {at:g} psi", f"{f['reported_projected_flow_gpm']:,.0f} gpm",
                     f"computed {mine:,.0f} gpm · {d:+.1f}% · {'agrees' if abs(d) <= tol else 'DIFFERS'}"))

    prior = payload.get("prior_test")
    if prior and prior.get("flow_at_rating_gpm"):
        ch = calcs.change_from_prior({"static_psi": f["static_psi"], "flow_at_rating_gpm": r["flow_at_rating_gpm"]},
                                     prior)
        pct = ch["flow_at_rating_change_pct"]
        rows.append((f"Change since {prior['test_date']}",
                     f"{ch['flow_at_rating_change_gpm']:+,.0f} gpm" + (f" ({pct:+.0f}%)" if pct is not None else ""),
                     f"static {ch['static_change_psi']:+g} psi"))
    else:
        rows.append(("Change since last test", "first test on file", ""))
    return rows


def split_findings(findings: list[dict]) -> tuple[list[dict], list[dict]]:
    """(issues: escalations then flags, details: remaining info notes not already shown as rows)."""
    issues = [f for f in findings if f["level"] == "escalate"] + [f for f in findings if f["level"] == "flag"]
    details = [f for f in findings if f["level"] == "info" and f["code"] not in SHOWN_AS_ROWS]
    return issues, details
