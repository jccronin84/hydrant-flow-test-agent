# Project notes for Claude Code

Hydrant Flow Test Agent (CIVE 580C8 final project, Jon Cronin). See README.md and docs/scope.md.

Rules that must hold in every change:
- The model never computes a number that reaches a deliverable. All quantities come from hydrant_agent/calcs.py.
- Every finding cites a clause ID in registry/clauses.yaml. Thresholds are read from the registry.
- The agent can only stage records. Never add an agent tool or AgentStore method that writes the `tests`
  table, GIS, or CMMS, finalizes a report, or sends anything. tests/test_boundaries.py must stay green.
- Never commit files in standards/ except standards/README.md (licensed documents).
- Data is synthetic only (scripts/generate_synthetic.py). No client or employer data.
- Key every test record by the test hydrant's GIS hydrant_id so a future map view can join on it.
- Terminology: say "test hydrant" (where static and residual pressure are read), never "residual hydrant",
  in anything a person reads. The internal field name `residual_hydrant_id` is kept for compatibility.
- Large-main rule: 12 in and larger; recommend flowing more than one hydrant (registry UTIL-LARGE-MAIN).

Commands: `pytest -q`, `python eval/run_eval.py --mode planned`, `streamlit run app.py`.
