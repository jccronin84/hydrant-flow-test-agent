# Scope page

**User:** utility distribution engineer, Pinecrest Water Utility (fictional).
**Task:** turn each hydrant flow test submission into a checked, calculated, logged test record.

## The ten Option 6 criteria

| # | Criterion | How it is met | Where to look |
|---|---|---|---|
| 1 | Named user, recurring manual task | Distribution engineer receives flow tests from crews, the fire department, consultants and fire-protection contractors. Today: about 30 min per test to log and calculate, about 60 min to produce a shareable document. Heaviest in spring flushing and when developer or fire marshal requests arrive. | docs/adoption_brief.md |
| 2 | Multi-step workflow, two or more tools | Up to 8 tools: read, extract, GIS lookup, CMMS lookup, clause retrieval, compute, history check, stage. In agentic mode the model chooses the order; the guard enforces prerequisites. | hydrant_agent/agent.py |
| 3 | Operational system | GIS hydrant layer (GeoJSON export, GIS group) and CMMS work-order export (CSV, Operations). Both read-only. | data/gis, data/cmms, hydrant_agent/connectors |
| 4 | Governing document | NFPA 291; AWWA M17, M31, M32. Clause registry with paraphrases and thresholds; licensed PDFs indexed locally, not committed. | registry/clauses.yaml, hydrant_agent/retrieve.py |
| 5 | Numbers in code | Every quantity comes from calcs.py, tested against the author's published JS calculator. The model never computes. | hydrant_agent/calcs.py, tests/test_calcs.py |
| 6 | Stated escalation | Needs a person: hydrant not in GIS or ambiguous; required field missing (including no flow at all); residual at or above static; units implausible; extracted value not found in the source. Flag for review: drop below 10 psi; small drop on a 12-in or larger main (recommend flowing more than one hydrant); static more than 10 psi from prior test; flow taken as reported (no pitot or outlet size); computed and reported flow differ by more than 5%; the tester's projected flow differs from the computed projection by more than 5%; hydrant ID taken from another message in the thread. | hydrant_agent/checks.py |
| 7 | Hard boundary | Agent cannot write the official log (no method, approver check, DB trigger); GIS/CMMS read-only; reports always DRAFT; tool allowlist. | tests/test_boundaries.py |
| 8 | Allowed data | Synthetic generator for every dataset. No client, employer or NDA data. Standards are the author's licensed copies, kept local. | scripts/generate_synthetic.py |
| 9 | Measurable result | Field accuracy, escalation recall, flag recall, false alarms, seconds per test on 15 seeded cases. Adoption number: engineer minutes per test. | eval/run_eval.py, eval/results |
| 10 | Sized for the calendar | One complete path from submission to approved record, built and evaluated, with the remaining gaps listed as planned improvements. | README.md (Planned improvements) |

## Out of scope
Scanned or handwritten forms; spreadsheets in layouts other than the crew export (escalated as missing data); hydraulic modeling; elevation correction; map view (designed for, not built);
issuing fire-flow letters.
