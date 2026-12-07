# Risk register

| # | Risk | Likelihood | Impact | Control | Proof |
|---|---|---|---|---|---|
| 1 | Model misreads a field (wrong pressure, wrong hydrant) | Medium | High | Schema validation; grounding check escalates any number not found in the source; GIS check; engineer approval required; original always one click away | tests/test_agent_loop.py::test_grounding_check_catches_invented_values; eval field accuracy |
| 2 | Model invents a value | Low to medium | High | Grounding check (ESC_UNGROUNDED) | same |
| 3 | Agent writes to the official log without review | Low | High | AgentStore has no approval method; approve() rejects 'agent' or blank; DB trigger | tests/test_boundaries.py |
| 4 | Agent changes GIS or CMMS | Low | High | Read-only connectors, immutable records, no write tools | tests/test_boundaries.py |
| 5 | Projection treated as design fire flow | Medium | High | Report always DRAFT, lists what it does not do, no signature path | tests/test_boundaries.py::test_report_is_always_draft_and_unsigned |
| 6 | Small pressure drop makes projection unreliable | Medium | Medium | FLAG_LOW_DROP and FLAG_LARGE_MAIN, result kept but marked | eval cases pdf_02, pdf_03, csv_01_c |
| 7 | Clause paraphrase or number is wrong | Medium | Medium | Registry lists page references; unverified clauses are labelled in every citation; supporting page shown from the user's copy | registry/clauses.yaml (`verified`) |
| 8 | Licensed standards leak into the public repo | Low | High | .gitignore; test fails if any standards PDF is tracked | tests/test_boundaries.py::test_standards_pdfs_not_tracked_by_git |
| 9 | Model stops, loops, or Ollama is down | Medium | Low | Guard fallback finishes the standard plan; regex baseline extractor when no model | tests/test_agent_loop.py |
| 10 | Duplicate submission logged twice | Medium | Low | SHA-256 de-duplication of sources | hydrant_agent/store.py::register_source |
| 11 | Original submission altered after receipt | Low | Medium | Hash checked each time the original is shown | app.py show_original |
| 12a | Spreadsheet in an unfamiliar layout | High | Medium | Fixed column map; unknown layout leaves required fields blank, so every row escalates (no wrong values logged). Planned: model-proposed, code-validated, engineer-confirmed column mapping | hold-out CSV case |
| 12 | Slow on a CPU-only laptop | High | Low | `planned` mode uses the model only for extraction; timings reported by the evaluation | eval/results |
