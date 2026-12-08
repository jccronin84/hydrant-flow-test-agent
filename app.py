"""Hydrant Flow Test Agent: Streamlit app for the utility distribution engineer.

Run:  streamlit run app.py
"""

from __future__ import annotations

import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from hydrant_agent import calcs, ingest, llm, registry, report, retrieve, summary
from hydrant_agent.agent import Agent
from hydrant_agent.connectors.cmms import CMMSExport
from hydrant_agent.connectors.gis import GISLayer
from hydrant_agent.store import BoundaryViolation, EngineerStore

ROOT = Path(__file__).resolve().parent
INBOX = ROOT / "data" / "inbox"
UPLOADS = ROOT / "data" / "runtime" / "uploads"
GREEN = "#2e7d32"

st.set_page_config(page_title="Hydrant Flow Test Agent", layout="wide")


@st.cache_resource
def get_store() -> EngineerStore:
    s = EngineerStore()
    s.import_seed_history()
    return s


@st.cache_resource
def get_gis() -> GISLayer:
    return GISLayer()


store, gis = get_store(), get_gis()

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.header("Hydrant Flow Test Agent")
    engineer = st.text_input("Reviewing engineer", value=st.session_state.get("engineer", ""),
                             help="Your name is recorded on every approval. The agent cannot approve.")
    st.session_state["engineer"] = engineer
    st.divider()
    model = st.text_input("Local model", value=llm.MODEL)
    online = llm.available(model)
    st.caption(f"Ollama at {llm.BASE_URL}: " + ("connected" if online else "**not reachable**"))
    mode = st.radio("Agent mode", ["planned", "agentic"], horizontal=True,
                    help="agentic: the model chooses each tool and the guard enforces order. "
                         "planned: the standard plan runs in code and the model only extracts fields (faster).")
    extractor = "llm" if online else "rules"
    if not online:
        st.warning("No model available: using the regex baseline extractor in planned mode.")
        mode = "planned"
    st.divider()
    n_pdf = len(list(retrieve.STANDARDS_DIR.glob("*.pdf")))
    st.caption(f"Standards PDFs in standards/: {n_pdf}" + ("" if n_pdf else " (add your licensed PDFs)"))
    unpinned = [i for i in registry.clauses() if registry.is_standard(i) and not registry.is_pinned(i)]
    pinned = [i for i in registry.clauses() if registry.is_standard(i) and registry.is_pinned(i)]
    st.caption(f"Standards sections pinned: {len(pinned)}; not yet pinned: {len(unpinned)} "
               "(registry/clauses.yaml; pin with scripts/find_clause.py)")

tab_inbox, tab_review, tab_history, tab_audit, tab_about = st.tabs(
    ["1. Inbox", "2. Review queue", "3. Hydrant history", "4. Audit log", "About and limits"])


# ------------------------------------------------------------------ helpers
def curve_chart(curves: list[tuple[str, list[dict]]], rating_psi: float | None = None,
                markers: list[dict] | None = None):
    """Interactive pressure-flow curve: a hover line follows the cursor and shows flow and pressure, with
    labeled markers for the measured test point and the rating point (like the original calculator)."""
    df = pd.DataFrame([{"series": name, **p} for name, pts in curves for p in pts])
    df["label"] = df.apply(lambda r: f"{r.flow_gpm:,.0f} gpm, {r.residual_psi:.1f} psi", axis=1)
    x = alt.X("flow_gpm:Q", title="Flow (gpm)", axis=alt.Axis(format=",.0f", grid=True, gridDash=[3, 3]))
    y = alt.Y("residual_psi:Q", title="Pressure (psi)", scale=alt.Scale(zero=True),
              axis=alt.Axis(grid=True, gridDash=[3, 3]))
    # The first series is the highlighted one (green); every other series is a quiet grey line.
    names = [n for n, _ in curves]
    series_scale = alt.Scale(domain=names, range=["#7cc142"] + ["#a9aeb6"] * (len(names) - 1))
    focus = df[df["series"] == names[0]]
    color = alt.Color("series:N", title=None, scale=series_scale, legend=alt.Legend(orient="bottom"))
    nearest = alt.selection_point(nearest=True, on="pointerover", fields=["flow_gpm"], empty=False,
                                  clear="pointerout")
    no_tip = alt.value(None)
    line = alt.Chart(df).mark_line().encode(
        x=x, y=y, color=color, tooltip=no_tip,
        strokeWidth=alt.condition(alt.datum.series == names[0], alt.value(2.8), alt.value(1.5)))
    # hover reads only the highlighted series, so labels never stack when tests overlap
    selectors = alt.Chart(focus).mark_point(opacity=0).encode(x=x, y=y, tooltip=no_tip).add_params(nearest)
    rule = alt.Chart(focus).mark_rule(color="#9aa0a6").encode(x=x).transform_filter(nearest)
    dot = (alt.Chart(focus).mark_circle(size=60)
           .encode(x=x, y=y, color=alt.Color("series:N", scale=series_scale, legend=None), tooltip=no_tip)
           .transform_filter(nearest))
    text = (alt.Chart(focus).mark_text(align="left", dx=10, dy=-12, fontSize=13, fontWeight=600)
            .encode(x=x, y=y, text="label:N", tooltip=no_tip).transform_filter(nearest))
    layers = [line, selectors, rule, dot, text]
    if rating_psi:
        layers.append(alt.Chart(pd.DataFrame({"y": [rating_psi]}))
                      .mark_rule(strokeDash=[4, 4], color="#c0c4ca").encode(y="y:Q"))
    if markers:
        mk = pd.DataFrame(markers)
        mk["legend"] = mk.apply(lambda r: f"{r.kind} ({r.flow_gpm:,.0f} gpm, {r.residual_psi:g} psi)", axis=1)
        mk["color"] = ["#5b9a3c", "#e03131"][:len(mk)]
        pts = alt.Chart(mk).mark_circle(size=150, stroke="#222", strokeWidth=1, opacity=1).encode(
            x="flow_gpm:Q", y="residual_psi:Q", color=alt.Color("color:N", scale=None),
            tooltip=[alt.Tooltip("legend:N", title="Point")])
        def marker_label(kind: str, align: str, dx: int, dy: int):
            return (alt.Chart(mk[mk["kind"] == kind]).mark_text(align=align, dx=dx, dy=dy, fontSize=12)
                    .encode(x="flow_gpm:Q", y="residual_psi:Q", text="legend:N",
                            color=alt.Color("color:N", scale=None)))
        # below-left of the measured point and above-left of the rating point: clear of the hover label
        xmax = float(df["flow_gpm"].max()) or 1.0
        def side(kind: str, dy: int):  # keep labels inside the plot: right of points near the left edge
            row = mk[mk["kind"] == kind]
            near_left = len(row) and float(row["flow_gpm"].iloc[0]) < 0.35 * xmax
            return marker_label(kind, "left", 12, dy) if near_left else marker_label(kind, "right", -12, dy)
        layers += [pts, side("Measured", 18), side("Rating", -14)]
    return (alt.layer(*layers).resolve_scale(color="independent")
            .properties(height=380, title=alt.TitleParams("Pressure-flow curve", fontSize=15)))


def show_original(source_id: int, key: str):
    src = store.source(source_id)
    if not src:
        return
    intact = store.source_intact(source_id)
    st.caption(f"Original: **{src['original_name']}** received {src['received_at'][:16]} UTC · SHA-256 "
               f"`{src['sha256'][:16]}…` · " + ("unchanged since receipt" if intact else ":red[HASH MISMATCH]"))
    p = Path(src["stored_path"])
    with st.expander("View original submission"):
        if p.suffix.lower() in (".pdf", ".eml"):
            st.text(ingest.read_text(p))
        else:
            st.code(p.read_text(errors="replace"), language=None)
        st.download_button("Download original", p.read_bytes(), file_name=src["original_name"], key=f"dl-{key}")


def finding_line(f: dict):
    icon = {"escalate": "🛑", "flag": "⚠️", "info": "ℹ️"}[f["level"]]
    st.markdown(f"{icon} **{f['message']}**  \n<small>{summary.short_cite(f)} · {f['code']}</small>",
                unsafe_allow_html=True)


def findings_view(findings: list[dict], key: str):
    """Flags and escalations up front, one plain citation each, the standard's words a click away.
    Routine notes and the full citation list are collapsed."""
    issues, details = summary.split_findings(findings)
    if issues:
        st.markdown("**Issues to review**")
    for f in issues:
        finding_line(f)
        q = summary.primary_quote(f)
        if q:
            with st.expander(f"What the standard says: {q['citation']}"):
                st.markdown(f"> {q['quote']}")
    with st.expander(f"Details: {len(details)} note(s) and all references"):
        for f in details:
            finding_line(f)
        refs = summary.references(findings)
        if refs:
            st.markdown("**References cited in this record**")
            for q in refs:
                st.markdown(f"- {q['citation']}: \u201c{q['quote']}\u201d")
        st.caption("Every finding, with all of its citations, is also kept in the audit log.")

# ------------------------------------------------------------------ 1. inbox
with tab_inbox:
    st.subheader("Incoming flow test submissions")
    st.write("Emails, typed PDF forms and crew CSV exports. The agent extracts the test, checks it against GIS, "
             "CMMS and the governing documents, computes the projection in Python, and stages it for your review.")
    up = st.file_uploader("Add a submission", type=["txt", "eml", "pdf", "csv"])
    if up:
        UPLOADS.mkdir(parents=True, exist_ok=True)
        (UPLOADS / up.name).write_bytes(up.getvalue())
        st.success(f"Saved {up.name}")
    HOLDOUT = ROOT / "data" / "holdout"
    files = (sorted(INBOX.glob("*")) + sorted(p for p in HOLDOUT.glob("*") if p.suffix.lower() in (".eml", ".txt", ".pdf", ".csv"))
             + sorted(UPLOADS.glob("*") if UPLOADS.exists() else []))
    choice = st.multiselect("Choose submissions to process", [f.name for f in files])
    if st.button("Run agent", type="primary", disabled=not choice):
        agent = Agent(store, model=model, mode=mode, extractor=extractor)
        for name in choice:
            path = next(f for f in files if f.name == name)
            with st.status(f"Processing {name} ({mode}, {model if extractor == 'llm' else 'regex baseline'})",
                           expanded=True) as status:
                ctxs = agent.process_file(path)
                for ctx in ctxs:
                    esc = [f["code"] for f in ctx.findings if f["level"] == "escalate"]
                    flags = [f["code"] for f in ctx.findings if f["level"] == "flag"]
                    st.write(f"**{ctx.fields.residual_hydrant_id if ctx.fields else '?'}**: "
                             + ("🛑 needs a person: " + ", ".join(esc) if esc else
                                "staged for review" + (" with ⚠️ " + ", ".join(flags) if flags else "")))
                    st.caption(" → ".join(ctx.tool_trace) + f" · model time {ctx.llm_seconds:.0f} s")
                status.update(label=f"{name}: done", state="complete")
        st.info("Open the Review queue to approve or reject.")


# ------------------------------------------------------------------ 2. review
with tab_review:
    st.subheader("Review queue")
    pend = store.staged("pending") + store.staged("escalated")
    if not pend:
        st.write("Nothing waiting. Run the agent on a submission in the Inbox.")
    for s in sorted(pend, key=lambda x: x["stage_id"], reverse=True):
        p = json.loads(s["payload_json"])
        findings = json.loads(s["findings_json"])
        f, r, hyd = p["fields"], p["result"], p.get("hydrant")
        esc = s["status"] == "escalated"
        label = (f"{'🛑' if esc else ('⚠️' if any(x['level'] == 'flag' for x in findings) else '✅')} "
                 f"#{s['stage_id']} · {s['residual_hydrant_id'] or 'unidentified hydrant'} · {f.get('test_date') or ''}"
                 f" · {f.get('tester_org') or ''}")
        with st.expander(label, expanded=False):
            v = summary.verdict(findings)
            box = {"escalate": st.error, "flag": st.warning, "ok": st.success}[v["key"]]
            box(f"{v['icon']} **{v['label']}.** {v['note']}")
            c1, c2 = st.columns([1, 1])
            with c1:
                rows = summary.hydraulic_rows(p)
                if rows:
                    st.markdown("**Hydraulic summary** (computed in hydrant_agent/calcs.py)")
                    st.dataframe(pd.DataFrame(rows, columns=["Item", "Value", "Note"]), hide_index=True,
                                 width="stretch")
                else:
                    st.markdown("**No result computed.** The submission needs a person; see the issues.")
                gis_txt = (f"{hyd['hydrant_id']} · {hyd['address']} · {hyd['main_diameter_in']}-in main · "
                       f"{hyd['pressure_zone']}" if hyd else "not matched")
                wo = (f"{p['work_order']['WO_NUMBER']} ({p['work_order']['STATUS']})" if p.get("work_order")
                      else "no matching work order")
                st.caption(f"GIS: {gis_txt}  \nCMMS: {wo}  \nFlow hydrant(s): "
                           f"{', '.join(f.get('flow_hydrant_ids') or []) or 'not stated'}")
                show_original(s["source_id"], f"r{s['stage_id']}")
                with st.expander("Extracted fields (" + p["extraction"].get("method", "") + ")"):
                    st.json(f, expanded=True)
            with c2:
                if p.get("curve"):
                    curves = [("This test", calcs.flow_pressure_curve(r["total_flow_gpm"], f["static_psi"],
                                                                      f["residual_psi"], step_psi=0.5))]
                    if p.get("prior_test"):
                        prior = next((t for t in store.history(s["residual_hydrant_id"])
                                      if t["test_id"] == p["prior_test"]["test_id"]), None)
                        if prior:
                            curves.append((f"Prior {prior['test_date']}", calcs.flow_pressure_curve(
                                prior["total_flow_gpm"], prior["static_psi"], prior["residual_psi"], step_psi=0.5)))
                    mk = [{"kind": "Measured", "flow_gpm": r["total_flow_gpm"], "residual_psi": f["residual_psi"]},
                          {"kind": "Rating", "flow_gpm": r["flow_at_rating_gpm"], "residual_psi": r["rating_psi"]}]
                    st.altair_chart(curve_chart(curves, r["rating_psi"], mk), width="stretch")
                findings_view(findings, f"r{s['stage_id']}")
            st.caption("Agent steps: " + " → ".join(p.get("tool_trace", [])))
            html = report.render_draft_report(s, hyd, store.source(s["source_id"]))
            st.download_button("Download DRAFT report (HTML)", html, file_name=f"DRAFT_flow_test_{s['stage_id']}.html",
                               key=f"rep{s['stage_id']}")
            note = st.text_input("Review note", key=f"note{s['stage_id']}")
            b1, b2 = st.columns(2)
            if b1.button("Approve into official log", key=f"ap{s['stage_id']}", type="primary",
                         disabled=esc or not engineer.strip(),
                         help="Escalated records cannot be approved." if esc else "Enter your name in the sidebar."):
                try:
                    tid = store.approve(s["stage_id"], engineer, note)
                    st.success(f"Logged as test #{tid}")
                    st.rerun()
                except BoundaryViolation as e:
                    st.error(str(e))
            if b2.button("Reject", key=f"rj{s['stage_id']}", disabled=not engineer.strip()):
                store.reject(s["stage_id"], engineer, note)
                st.rerun()


# ------------------------------------------------------------------ 3. history
with tab_history:
    st.subheader("Hydrant history (official log)")
    logged = store.logged_hydrants()
    if not logged:
        st.write("No approved tests yet.")
    else:
        df_h = pd.DataFrame(logged)
        hid = st.selectbox("Test hydrant (static and residual pressure)", df_h["residual_hydrant_id"],
                           format_func=lambda h: f"{h} ({int(df_h.set_index('residual_hydrant_id').loc[h, 'n'])} tests)")
        g = gis.lookup(hid).get("hydrant") or {}
        st.caption(f"{g.get('address', '')} · {g.get('main_diameter_in', '?')}-in main · {g.get('pressure_zone', '')} · "
                   f"lat {g.get('lat')}, lon {g.get('lon')}")
        hist = store.history(hid)
        tbl = pd.DataFrame([{"Test date": t["test_date"], "Tested by": t["tester_org"], "Static (psi)": t["static_psi"],
                             "Residual (psi)": t["residual_psi"], "Test flow (gpm)": round(t["total_flow_gpm"]),
                             "Flow at rating (gpm)": round(t["flow_at_rating_gpm"]), "Rating (psi)": t["rating_psi"],
                             "Flags": ", ".join(json.loads(t["flags_json"] or "[]")), "Approved by": t["approved_by"]}
                            for t in hist])
        st.dataframe(tbl, hide_index=True, width="stretch")
        c1, c2 = st.columns(2)
        with c1:
            trend = pd.DataFrame([{"date": t["test_date"], "Flow at rating (gpm)": t["flow_at_rating_gpm"]} for t in hist])
            st.altair_chart(alt.Chart(trend).mark_line(point=True, color=GREEN).encode(
                x=alt.X("date:T", title="Test date"), y=alt.Y("Flow at rating (gpm):Q", scale=alt.Scale(zero=True)),
                tooltip=["date:T", alt.Tooltip("Flow at rating (gpm):Q", format=",.0f")]).properties(height=280),
                width="stretch")
        with c2:
            opts = {f"{t['test_date']} · {t['tester_org'] or ''} (test #{t['test_id']})": t for t in hist}
            pick = st.selectbox("Highlight test", list(opts), index=0,
                                help="The highlighted test gets the hover readout and labeled points; "
                                     "other tests are shown as grey lines for comparison.")
            sel = opts[pick]
            others = [t for t in hist if t["test_id"] != sel["test_id"]]
            curves = [(f"{t['test_date']} (#{t['test_id']})",
                       calcs.flow_pressure_curve(t["total_flow_gpm"], t["static_psi"], t["residual_psi"], step_psi=0.5))
                      for t in [sel] + others]
            mk = [{"kind": "Measured", "flow_gpm": sel["total_flow_gpm"], "residual_psi": sel["residual_psi"]},
                  {"kind": "Rating", "flow_gpm": sel["flow_at_rating_gpm"], "residual_psi": sel["rating_psi"]}]
            st.altair_chart(curve_chart(curves, sel["rating_psi"], mk), width="stretch")
        for t in hist:
            if t["source_id"]:
                st.markdown(f"**{t['test_date']}**")
                show_original(t["source_id"], f"h{t['test_id']}")


# ------------------------------------------------------------------ 4. audit
with tab_audit:
    st.subheader("Audit log")
    st.write("Every tool call by the agent, every guard decision, and every approval, with inputs and outputs.")
    rows = store.audit()
    if rows:
        df = pd.DataFrame(rows)
        runs = list(dict.fromkeys(df["run_id"][::-1]))

        def run_label(rid: str) -> str:
            """File name, test hydrant, test date and time of the run, so a reviewer can find the test."""
            r = df[df["run_id"] == rid]
            start = r[r["step"] == "start"]
            file = json.loads(start["input_json"].iloc[0]).get("file", "?") if len(start) else "?"
            ext = r[r["step"] == "extract_fields"]
            fields = json.loads(ext["output_json"].iloc[0]).get("fields", {}) if len(ext) else {}
            hyd = fields.get("residual_hydrant_id") or "no hydrant ID"
            date = fields.get("test_date") or "no date"
            return f"{file} · {hyd} · test {date} · run {r['ts'].iloc[0][:16].replace('T', ' ')} UTC"

        labels = {rid: run_label(rid) for rid in runs}
        files = sorted({labels[r].split(" · ")[0] for r in runs})
        pick = st.selectbox("Original submission", ["All files"] + files)
        shown = [r for r in runs if pick == "All files" or labels[r].startswith(pick + " · ")]
        rid = st.selectbox("Run (one per test)", shown, format_func=lambda r: labels[r])
        st.dataframe(df[df["run_id"] == rid][["ts", "actor", "step", "input_json", "output_json"]],
                     hide_index=True, width="stretch")
        st.download_button("Download full audit log (CSV)", df.to_csv(index=False), file_name="audit_log.csv")


# ------------------------------------------------------------------ about
with tab_about:
    st.subheader("What this agent does not do")
    for x in report.DOES_NOT_DO + [
        "Does not read scanned or handwritten forms.",
        "One spreadsheet layout: CSV files are read by code using the utility's crew-export column names. A spreadsheet with a different layout is escalated row by row as missing data. Mapping new layouts (model proposes the column map, code validates it, engineer confirms it once per sender) is the first planned improvement.",
        "Does not approve records, write to GIS or CMMS, or send anything. These limits are enforced in code "
        "(tests/test_boundaries.py).",
        "A small local model can misread unusual wording. Every record needs engineer approval.",
    ]:
        st.markdown(f"- {x}")
    st.subheader("Clause registry")
    st.caption("Standards entries are cited only when pinned to an exact section, page and quote from the "
               "licensed copy. Utility-practice entries are this project's own rules.")
    st.dataframe(pd.DataFrame([{"ID": c["id"], "Source": c["source"] + (f" ({c['edition']})" if c.get("edition") not in (None, "TBD") else ""),
                                "Section": c.get("section") or "", "Page": str(c.get("page") or ""),
                                "Pinned": registry.is_pinned(c["id"]) if registry.is_standard(c["id"]) else None,
                                "Quote": " ".join((c.get("quote") or "").split()),
                                "Rule (paraphrase)": " ".join(c["paraphrase"].split())}
                               for c in registry.clauses().values()]), hide_index=True, width="stretch")
