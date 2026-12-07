# Hydrant Flow Test Agent

An agentic AI app for a **utility distribution engineer**. It reads hydrant flow test submissions
(emails, typed PDF forms, crew CSV exports), checks them against the GIS hydrant layer and CMMS work
orders (read-only), computes the NFPA 291 projection in plain Python, cites the governing clause for
every finding, and stages each test for the engineer to approve into a per-hydrant log.

CIVE 580C8 Final Project (Option 6), Colorado State University, Fall 2026. Jon Cronin.

| Document | What it covers |
|---|---|
| [docs/scope.md](docs/scope.md) | The ten Option 6 criteria and how each is met |
| [docs/risk_register.md](docs/risk_register.md) | Risks, controls, and the test that proves each control |
| [docs/adoption_brief.md](docs/adoption_brief.md) | Adoption brief (numbers from the evaluation) |
| [PLAN.md](PLAN.md) | Original build plan |

## Runbook

Tested on Windows 11 with Python 3.13 and Ollama, on a 16 GB laptop with no GPU. Runs fully offline once installed.

### 1. Install

```powershell
git clone https://github.com/jccronin84/hydrant-flow-test-agent.git
cd hydrant-flow-test-agent
python -m venv .venv
.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
ollama pull qwen2.5:7b              # about 4.7 GB, one time
```

### 2. Add the governing documents (optional, local only)

Put your licensed PDFs of NFPA 291 and AWWA M17, M31 and M32 in `standards/`. They are gitignored and
are never committed. Without them the app still runs: findings cite the clause registry
(`registry/clauses.yaml`), but no supporting page is shown.

### 3. Check it

```powershell
pytest -q                                   # calculations, boundaries, agent loop (no model needed)
python eval/run_eval.py --mode planned      # score extraction and escalations on 15 seeded tests
python eval/run_eval.py                     # same, with the model choosing every tool (slower)
```

### 4. Run the app

```powershell
streamlit run app.py
```

1. Enter your name in the sidebar (needed to approve).
2. **Inbox:** choose one or more submissions in `data/inbox/` (or upload one) and click **Run agent**.
3. **Review queue:** check the extracted fields, the GIS and CMMS match, the flow-pressure curve and the
   cited findings; open the original submission; download the DRAFT report; approve or reject.
4. **Hydrant history:** every approved test for a test hydrant, with trend, curves and links to originals.
5. **Audit log:** every tool call, guard decision and approval.

To start over: `python scripts/reset_demo.py` (clears the local database and stored copies only).

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `HFA_MODEL` | `qwen2.5:7b` | Ollama model name |
| `HFA_BASE_URL` | `http://localhost:11434/v1` | OpenAI-compatible endpoint |

### Regenerating the synthetic data

`python scripts/generate_synthetic.py` rebuilds the GIS layer, CMMS export, seeded submissions,
prior-test history and the evaluation answer key (deterministic). All data is synthetic, for the
fictional Pinecrest Water Utility.

## How it works

```
submission -> read -> extract (LLM, schema + grounding check) -> GIS lookup -> escalation checks
           -> CMMS work order -> compute (calcs.py) -> history + review flags -> stage -> ENGINEER approves -> log
```

* **The model** reads and extracts, and in agentic mode chooses which tool to call next.
* **The guard** (`hydrant_agent/agent.py`) exposes only eight tools, refuses out-of-order and forbidden
  calls, blocks computation when a record needs a person, logs every call, and finishes the standard plan
  if the model stops early.
* **Every number** comes from `hydrant_agent/calcs.py`, ported from the author's published calculator and
  tested against it.
* **Every finding** cites a clause ID in `registry/clauses.yaml`.

| Repository path | Contents |
|---|---|
| `hydrant_agent/calcs.py` | Outlet flow, total flow, rating pressure, NFPA 291 projection, curve, change from prior test |
| `hydrant_agent/checks.py` | Escalation and review rules, each citing a clause |
| `hydrant_agent/extract.py` | LLM extraction prompt, regex baseline, grounding check |
| `hydrant_agent/agent.py` | Tool definitions, agent loop, guard |
| `hydrant_agent/store.py` | SQLite store; staging, approval and the database trigger |
| `hydrant_agent/connectors/` | Read-only GIS and CMMS connectors |
| `hydrant_agent/retrieve.py` | BM25 search over the registry and local standards |
| `hydrant_agent/report.py` | DRAFT report |
| `app.py` | Streamlit interface |
| `eval/` | Answer key, evaluation script, results |
| `tests/` | Unit and boundary tests |

## Planned improvements

In priority order, from gaps the evaluation found:

1. **Spreadsheet column mapping.** The model proposes how a new spreadsheet's columns map to the test fields;
   code validates the mapping; the engineer confirms it once per sender. Today only the crew-export columns are read.
2. **Excel (.xlsx) files.** Read the first sheet with the same column rules as CSV. Today spreadsheets must be saved as CSV.
3. **Several flow hydrants in one spreadsheet test.** Group rows (or outlet columns) that belong to one test. Today a
   CSV row is one test with one outlet.
4. **Duplicate detection across submissions.** Recognize a test that arrives twice (for example, in an original email
   and again quoted in a reply) and link it to the earlier record instead of staging it again.
5. **One escalation per unreadable file.** A spreadsheet the agent cannot read is escalated once, not once per row.
6. **Outlook .msg files.** Convert to the same text the .eml reader produces.
7. **Map view.** Show GIS hydrants on a map; select one to see its test history. Records are already keyed by GIS ID.

## What it does not do

* No scanned or handwritten forms. Outlook `.msg` files are not read; save or forward them as `.eml`.
* A test that arrives twice (for example in the original email and again quoted in a reply) is staged twice; duplicate detection across submissions is planned. The engineer rejects the copy.
* One spreadsheet layout: CSV files are read by code using the utility's crew-export column names. A spreadsheet with a different layout is escalated row by row as missing data. Mapping new layouts (model proposes the column map, code validates it, engineer confirms it once per sender) is the first planned improvement.
* Not a hydraulic model: it projects one test with the NFPA 291 0.54 exponent and ignores demand at the
  time of the test, tank levels, pump operation and future conditions.
* No elevation correction between the residual and flow hydrants.
* Never approves records, writes to GIS or CMMS, signs, or sends. Reports are always DRAFT.
* No map view yet. Tests are keyed to the test hydrant's GIS ID, and GIS carries coordinates, so a
  map page can be added without changing the data model.
* A small local model can misread unusual wording; the evaluation measures how often.
