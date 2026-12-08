"""Hydrant Flow Test Agent: Streamlit app for the utility distribution engineer.

Run:  streamlit run app.py
"""

from __future__ import annotations

import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from hydrant_agent import calcs, ingest, llm, registry, report, retrieve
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
def curve_chart(curves: list[tuple[str, list[dict]]], rating_psi: float | None = None):
    rows = [{"series": name, **p} for name, pts in curves for p in pts]
    df = pd.DataFrame(rows)
    base = alt.Chart(df).mark_line(point=False).encode(
        x=alt.X("flow_gpm:Q", title="Flow (gpm)"),
        y=alt.Y("residual_psi:Q", title="Residual pressure (psi)", scale=alt.Scale(zero=True)),
        color=alt.Color("series:N", title=None), tooltip=["series", alt.Tooltip("flow_gpm:Q", format=",.0f"),
                                                        "residual_psi"])
    layers = [base]
    if rating_psi:
        layers.append(alt.Chart(pd.DataFrame({"y": [rating_psi]})).mark_rule(strokeDash=[4, 4], color="gray")
                      .encode(y="y:Q"))
    return alt.layer(*layers).properties(height=320)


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


def findings_view(findings: list[dict]):
    icon = {"escalate": "🛑", "flag": "⚠️", "info": "ℹ️"}
    for f in sorted(findings, key=lambda x: ["escalate", "flag", "info"].index(x["level"])):
        st.markdown(f"{icon[f['level']]} **{f['code']}**: {f['message']}  \n<small>Cited: {f['citation']}</small>",
                    unsafe_allow_html=True)
        # Pinned passages only: exact section, page and a short quote from the licensed standard.
        quotes = f.get("quotes")
        if quotes is None:  # records staged before pinned citations: recompute from the registry
            quotes = registry.pinned_quotes(f.get("clause_ids") or [f["clause_id"]])
        for q in quotes:
            with st.expander(f"Standard: {q['citation']}"):
                st.markdown(f"> {q['quote']}")
                if q.get("pdf_page"):
                    st.caption(f"PDF page {q['pdf_page']} of your copy in standards/.")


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
            c1, c2 = st.columns([1, 1])
            with c1:
                st.markdown("**Extracted fields** (" + p["extraction"].get("method", "") + ")")
                st.json(f, expanded=False)
                if hyd:
                    st.markdown(f"**GIS:** {hyd['hydrant_id']} · {hyd['address']} · {hyd['main_diameter_in']}-in main"
                                f" · {hyd['pressure_zone']}")
                st.markdown("**CMMS:** " + (f"{p['work_order']['WO_NUMBER']} ({p['work_order']['ACTIVITY']}, "
                                            f"{p['work_order']['STATUS']})" if p.get("work_order") else "no matching work order"))
                if r:
                    rounded = r.get("flow_at_rating_rounded_gpm") or calcs.round_nfpa291(r["flow_at_rating_gpm"])
                    st.metric("Available flow at %g psi residual (NFPA 291 rounding)" % r["rating_psi"],
                              f"{rounded:,.0f} gpm",
                              help=f"Computed {r['flow_at_rating_gpm']:,.0f} gpm in hydrant_agent/calcs.py; reported to the "
                                   "nearest 100 gpm (1,000 gpm or more) or 50 gpm per NFPA 291 4.10.2.3.")
                    st.caption(f"Test flow {r['total_flow_gpm']:,.0f} gpm · drop {r['pressure_drop_psi']:g} psi "
                               f"({r['pressure_drop_pct']:.1f}%)")
                show_original(s["source_id"], f"r{s['stage_id']}")
            with c2:
                if p.get("curve"):
                    curves = [("This test", p["curve"])]
                    if p.get("prior_test"):
                        prior = next((t for t in store.history(s["residual_hydrant_id"])
                                      if t["test_id"] == p["prior_test"]["test_id"]), None)
                        if prior:
                            curves.append((f"Prior {prior['test_date']}", calcs.flow_pressure_curve(
                                prior["total_flow_gpm"], prior["static_psi"], prior["residual_psi"])))
                    st.altair_chart(curve_chart(curves, r["rating_psi"]), width="stretch")
                findings_view(findings)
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
            curves = [(t["test_date"], calcs.flow_pressure_curve(t["total_flow_gpm"], t["static_psi"], t["residual_psi"]))
                      for t in hist]
            st.altair_chart(curve_chart(curves, hist[0]["rating_psi"]), width="stretch")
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
                                "Section": c.get("section") or "", "Page": c.get("page") or "",
                                "Pinned": registry.is_pinned(c["id"]) if registry.is_standard(c["id"]) else None,
                                "Quote": " ".join((c.get("quote") or "").split()),
                                "Rule (paraphrase)": " ".join(c["paraphrase"].split())}
                               for c in registry.clauses().values()]), hide_index=True, width="stretch")
