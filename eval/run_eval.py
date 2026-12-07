"""Run the agent on every seeded submission and score it against eval/cases.yaml.

Usage:
  python eval/run_eval.py                       # qwen2.5:7b, agentic mode, LLM extraction
  python eval/run_eval.py --model llama3.2:3b
  python eval/run_eval.py --mode planned        # standard plan, model used only for extraction
  python eval/run_eval.py --extractor rules     # no model at all (regex baseline)

Metrics (all computed in this file):
  field accuracy     extracted fields that match the answer key / fields checked
  escalation recall  expected escalations raised / expected escalations
  flag recall        expected review flags raised / expected flags
  false alarms       escalations or flags raised that the key does not expect
  seconds per test   wall-clock time per submitted test
Writes eval/results/<label>.json and prints a summary table.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hydrant_agent import llm  # noqa: E402
from hydrant_agent.agent import Agent  # noqa: E402
from hydrant_agent.store import EngineerStore  # noqa: E402

FIELDS = ["residual_hydrant_id", "flow_hydrant_ids", "test_date", "static_psi", "residual_psi"]


def score_fields(expected: dict, got: dict) -> tuple[int, int, list[str]]:
    ok, n, misses = 0, 0, []
    for k in FIELDS:
        n += 1
        e, g = expected.get(k), got.get(k)
        if k == "flow_hydrant_ids":
            match = sorted(e or []) == sorted(g or [])
        elif isinstance(e, (int, float)) and g is not None:
            match = abs(float(e) - float(g)) < 1e-6
        else:
            match = (e or None) == (g or None)
        ok += match
        if not match:
            misses.append(f"{k}: expected {e!r}, got {g!r}")
    for k in [k for k in ("reported_projected_flow_gpm",) if k in expected]:
        n += 1
        e, g = expected[k], got.get(k)
        match = (g is None) if e is None else (g is not None and abs(float(g) - float(e)) < 1e-6)
        ok += match
        if not match:
            misses.append(f"{k}: expected {e!r}, got {g!r}")
    eo, go = expected.get("outlets") or [], got.get("outlets") or []
    for i, o in enumerate(eo):
        for k in [k for k in ("diameter_in", "pitot_psi", "coefficient", "reported_flow_gpm") if k in o]:
            n += 1
            gv = go[i].get(k) if i < len(go) else None
            if o.get(k) is None:  # the answer key says this value is not in the submission
                match = gv is None
            else:
                if k == "coefficient" and gv is None:
                    gv = 0.9  # documented default (M17-OUTLET-COEFFICIENT)
                match = gv is not None and abs(float(gv) - float(o[k])) < 1e-6
            ok += match
            if not match:
                misses.append(f"outlet {i + 1} {k}: expected {o[k]!r}, got {gv!r}")
    return ok, n, misses


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=llm.MODEL)
    ap.add_argument("--mode", default="agentic", choices=["agentic", "planned"])
    ap.add_argument("--extractor", default="llm", choices=["llm", "rules"])
    ap.add_argument("--set", default="seeded", choices=["seeded", "holdout"],
                    help="seeded: eval/cases.yaml + data/inbox. holdout: data/holdout/cases.yaml + data/holdout/")
    a = ap.parse_args()
    uses_model = a.extractor == "llm" or a.mode == "agentic"
    if uses_model and not llm.available(a.model):
        sys.exit(f"Model '{a.model}' is not available at {llm.BASE_URL}. Start Ollama and `ollama pull {a.model}`, "
                 "or run with --extractor rules --mode planned.")
    label = f"{a.model if uses_model else 'no-model'}_{a.mode}_{a.extractor}".replace(":", "-")
    if a.set == "holdout":
        label += "_holdout"
        case_file, folder = ROOT / "data" / "holdout" / "cases.yaml", ROOT / "data" / "holdout"
    else:
        case_file, folder = ROOT / "eval" / "cases.yaml", ROOT / "data" / "inbox"
    cases = [c for c in yaml.safe_load(case_file.read_text())["cases"] if c.get("file") and not c.get("skip")]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        store = EngineerStore(Path(tmp) / "eval.sqlite")
        store.import_seed_history()
        agent = Agent(store, model=a.model, mode=a.mode, extractor=a.extractor)
        runs, timings = {}, {}
        files = sorted({c["file"] for c in cases})
        print(f"Running {label} on {len(files)} files...", flush=True)
        for n, file in enumerate(files, 1):
            print(f"  [{n}/{len(files)}] {file}", end=" ", flush=True)
            t0 = time.perf_counter()
            ctxs = agent.process_file(folder / file)
            per = (time.perf_counter() - t0) / max(len(ctxs), 1)
            print(f"{time.perf_counter() - t0:.0f} s", flush=True)
            for ctx in ctxs:
                runs.setdefault(file, []).append(ctx)
                timings[file] = per

        rows, tot_ok, tot_n = [], 0, 0
        esc_exp = esc_hit = flag_exp = flag_hit = false_alarms = 0
        for c in cases:
            # match a case to the run for the same file and test date; else the run for the same residual
            # hydrant; else the first run for the file (a test the agent missed scores against it)
            cands = runs.get(c["file"], [])
            e = c["expected"]
            same = lambda x, k: x.fields and getattr(x.fields, k) == e.get(k)
            ctx = (next((x for x in cands if same(x, "test_date") and same(x, "residual_hydrant_id")), None)
                   or next((x for x in cands if same(x, "test_date")), None)
                   or next((x for x in cands if x.fields and x.fields.residual_hydrant_id == e.get("residual_hydrant_id")), None)
                   or (cands[0] if cands else None))
            key = c["file"]
            got = ctx.fields.model_dump() if ctx and ctx.fields else {}
            ok, n, misses = score_fields(c["expected"], got)
            tot_ok, tot_n = tot_ok + ok, tot_n + n
            raised_esc = {f["code"] for f in ctx.findings if f["level"] == "escalate"} if ctx else set()
            raised_flag = {f["code"] for f in ctx.findings if f["level"] == "flag"} if ctx else set()
            exp_esc, exp_flag = set(c["expected_escalations"]), set(c["expected_flags"])
            esc_exp += len(exp_esc)
            esc_hit += len(exp_esc & raised_esc)
            flag_exp += len(exp_flag)
            flag_hit += len(exp_flag & raised_flag)
            fa = sorted((raised_esc - exp_esc) | (raised_flag - exp_flag))
            false_alarms += len(fa)
            rows.append({"case": c["case"], "fields_ok": f"{ok}/{n}", "misses": misses,
                         "expected": sorted(exp_esc | exp_flag), "raised": sorted(raised_esc | raised_flag),
                         "false_alarms": fa, "seconds": round(timings.get(key, 0.0), 1),
                         "trace": ctx.tool_trace if ctx else [],
                         "fallback": any(e["step"] == "guard_fallback" for e in store.audit(ctx.run_id)) if ctx else None})
        store.conn.close()  # Windows cannot delete an open SQLite file

    summary = {
        "label": label, "model": a.model if uses_model else None, "mode": a.mode, "extractor": a.extractor,
        "tests": len(cases),
        "field_accuracy_pct": round(100 * tot_ok / tot_n, 1),
        "escalation_recall_pct": round(100 * esc_hit / esc_exp, 1) if esc_exp else None,
        "flag_recall_pct": round(100 * flag_hit / flag_exp, 1) if flag_exp else None,
        "false_alarms": false_alarms,
        "mean_seconds_per_test": round(sum(r["seconds"] for r in rows) / len(rows), 1),
        "median_seconds_per_test": round(sorted(r["seconds"] for r in rows)[len(rows) // 2], 1),
        "guard_fallbacks": sum(1 for r in rows if r["fallback"]),
    }
    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{label}.json").write_text(json.dumps({"summary": summary, "cases": rows}, indent=1))

    print(f"\n{'case':<11} {'fields':>7}  {'expected':<38} {'raised':<38} {'sec':>5}")
    for r in rows:
        print(f"{r['case']:<11} {r['fields_ok']:>7}  {','.join(r['expected']) or '-':<38} "
              f"{','.join(r['raised']) or '-':<38} {r['seconds']:>5}")
        for m in r["misses"]:
            print(f"{'':<13}miss: {m}")
    print("\n" + json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
