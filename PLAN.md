# Hydrant Flow Test Agent: Project Plan

CIVE 580C8 Final Project (Option 6). Solo. Draft 2026-12-06.

## 1. Scope page (one paragraph per criterion)

| # | Criterion | How this project meets it |
|---|---|---|
| 1 | Named user, recurring manual task | **Utility distribution engineer.** Flow test results come in from utility crews, fire departments, consultants and fire-protection contractors as emails, PDFs and spreadsheets. For each test, the engineer saves the field data, runs the calculations in a spreadsheet and makes a chart, which takes about 30 min. Producing a shareable document takes about 60 min. Volume is heaviest during spring flushing and when developer or fire marshal requests arrive. |
| 2 | Multi-step, 2+ tools | Ingest the source, then extract the fields (LLM), look up the hydrant in GIS, find the related CMMS work order, retrieve the relevant standard clauses, compute (Python), compare against the hydrant's history, stage a record, and draft a report. That's 7 tools. |
| 3 | Operational system | **GIS hydrant layer** (synthetic GeoJSON export: hydrant ID, coordinates, main diameter, pressure zone, owner) and **CMMS work-order export** (synthetic CSV: WO number, hydrant ID, activity type, crew, date, status). Both are read-only. |
| 4 | Governing document | NFPA 291, AWWA M17, M31 and M32. The user's licensed PDFs stay in a gitignored `standards/` folder. The repo includes `registry/clauses.yaml`, which lists clause IDs, paraphrases in the user's own words, page references and the numeric thresholds the code uses. Every finding cites a clause ID. |
| 5 | Numbers in code | `hydrant_agent/calcs.py`, ported from the existing `hydrantFlowFormulas.js` and tested against it. It computes outlet flow, total flow, the NFPA 291 projection, rating pressure, % drop, the change from the prior test and the curve points. The LLM computes no numbers. |
| 6 | Escalation | **Needs a person** (no result is produced): the hydrant ID isn't in GIS or is ambiguous; a required field is missing; residual is greater than or equal to static; units are ambiguous. **Flag for review** (the result is computed but marked): pressure drop below the registry minimum (10 psi), static pressure differs by more than 10 psi from the prior test on the same hydrant, or a large main (≥16 in per GIS) with a small drop, with the note "consider flowing more outlets". |
| 7 | Hard boundary | (a) The agent cannot commit to the official test log. It can only write to `staged_tests`, and approving requires a human action in the UI. (b) The GIS and CMMS connectors are read-only, and any write raises `ReadOnlyViolation`. (c) Reports are always watermarked DRAFT. No code path sets `final=True` or sends anything. Each of these has a pytest test. |
| 8 | Allowed data | All synthetic: a generator script creates the GIS layer, CMMS export and field forms. No client or employer data. Standards are local and licensed, not committed. |
| 9 | Measurable result | Field-level extraction accuracy across about 15 seeded forms (target ≥95%). Escalation and flag recall across seeded bad cases (target 100%). Adoption number: minutes per test, about 30 to 60 now versus a target of about 5 minutes of engineer review. |
| 10 | Sized for calendar | The full path from input to output is built in one day. The Nov 4 and Nov 25 milestones are already past, so this is documented as a deviation. |

### What it does NOT do (goes in the README, the adoption brief and the presentation)
- No scanned or handwritten forms (no vision model).
- No hydraulic modeling. It projects a single test using the NFPA 291 0.54 exponent and doesn't account for system demand, time of day or tank levels.
- No elevation correction between the residual and flow hydrants.
- No final fire-flow letters, signatures or sending.
- No map view yet; the data model is designed for one (section 3).
- Extraction quality depends on the model. The small local model can misread unusual email phrasing, which is why every record goes through human approval.

## 2. Architecture

```
hydrant-flow-test-agent/
  app.py                      Streamlit UI
  hydrant_agent/
    llm.py                    OpenAI-compatible client (Ollama default; model set by env var)
    ingest.py                 email (.eml/.txt), PDF (pypdf), CSV -> raw text + source record (path, SHA-256)
    extract.py                LLM -> JSON -> Pydantic FieldTest schema (validated; LLM output never trusted as-is)
    connectors/gis.py         read-only GIS lookup
    connectors/cmms.py        read-only CMMS lookup
    retrieve.py               BM25 search over registry + local standards text (no embeddings needed)
    calcs.py                  deterministic hydraulics (the only place numbers are made)
    checks.py                 escalation and flag rules, each citing a clause ID
    store.py                  SQLite: sources, staged_tests, tests (official log), audit_log
    agent.py                  agent loop: plan -> call tools -> record each step in the audit log
    report.py                 DRAFT report (Markdown/HTML + chart)
  registry/clauses.yaml
  standards/                  (gitignored) user's licensed PDFs
  data/
    gis/hydrants.geojson      synthetic
    cmms/work_orders.csv      synthetic
    inbox/                    synthetic field forms (the "originals")
  scripts/generate_synthetic.py
  eval/cases.yaml             seeded cases with known answers
  eval/run_eval.py
  tests/                      calcs, boundaries, checks
  docs/                       scope.md, risk_register.md, runbook.md, adoption_brief.md
```

**Agent design.** The LLM chooses tools from a fixed toolset, and a deterministic **guard** sits between the LLM and the tools. The guard enforces the required step order (it won't stage a record before GIS validation and checks), blocks forbidden tools, and writes every call to `audit_log` with its inputs, outputs and timestamp. If the model goes off track, the guard falls back to the standard plan. This keeps the agent reliable on a small local model and makes the log auditable.

**Link to original.** Every test record stores `source_id`. The source table keeps the file path and SHA-256 hash, so the UI can show or download the original email, PDF or CSV, and the hash shows it hasn't been changed.

**Map-ready.** Everything is keyed on the residual hydrant's `hydrant_id`, and the GIS layer has lat/lon. A later map page just reads `hydrants.geojson` and joins it to `tests`. No schema change is needed.

## 3. Data model (SQLite)

- `sources(source_id, path, kind, sha256, received_at)`
- `staged_tests(stage_id, source_id, payload_json, status[pending|approved|rejected], flags_json, created_by='agent')`
- `tests(test_id, residual_hydrant_id, flow_hydrant_ids, test_datetime, tester_org, static_psi, residual_psi, outlets_json, total_flow_gpm, rating_psi, flow_at_rating_gpm, pct_drop, source_id, approved_by, approved_at)`. Only `approve()` writes here, and only a UI action calls it.
- `audit_log(ts, run_id, step, tool, input_json, output_json)`

## 4. Model

Currently llama3.2:3b. **Recommendation:** `ollama pull qwen2.5:7b` (about 4.7 GB; fits in 16 GB RAM, CPU-only). It produces much more reliable JSON and tool calls than the 3B model. The model is set in config, and the eval runs on both models to give a comparison for the Lab 13 notes. A cloud model is optional for extraction only, and only if it's justified with measured numbers.

## 5. Build order (today, about 7 h)

| Step | Time | Output | Cut if behind |
|---|---|---|---|
| 0 Setup | 20 min | repo, venv, model pull | |
| 1 Executive summary draft | 30 min | committee summary (due tomorrow AM) | |
| 2 Calcs + registry + synthetic data | 75 min | `calcs.py` + tests, `clauses.yaml` stub, generator, ~15 forms + answer key | fewer forms |
| 3 Store, connectors, boundaries | 60 min | SQLite, read-only connectors, staging/approve, boundary tests | |
| 4 Extract, retrieve, checks, agent | 90 min | full path from input to staged record, with audit log | simpler guard |
| 5 Streamlit UI | 75 min | inbox, run, review/approve, hydrant history, view original, draft report | report export |
| 6 Eval + docs | 45 min | eval numbers, runbook, risk register, adoption brief skeleton | brief text |

## 6. Risks (seed for the risk register)
1. The small model misreads fields → schema validation, required-field escalation, human approval, eval measures the error rate.
2. A clause paraphrase is wrong → the registry stores the page reference so a reviewer can check it against the source PDF.
3. A projection is misused as design flow → the report states its limits and is always DRAFT.
4. Copyrighted standards leak into the repo → `.gitignore` plus a test that fails if `standards/*.pdf` is tracked.
5. Duplicate submissions of the same test → SHA-256 de-duplication on sources.
