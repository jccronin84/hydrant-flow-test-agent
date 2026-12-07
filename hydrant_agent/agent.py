"""The agent: a local model chooses tools; a code guard enforces order and boundaries.

Flow for one submitted test:
  read_submission -> extract_fields -> lookup_hydrant -> find_work_order
  -> retrieve_clauses (optional) -> compute_flow -> check_history -> stage_record

The guard:
  * exposes ONLY the tools below (no approve, no write to GIS/CMMS, no send);
    any other tool name is refused and logged as a boundary event;
  * refuses a step whose prerequisites have not run, and tells the model why;
  * runs the escalation checks itself right after lookup; when one fires, compute_flow
    is refused and the only way forward is stage_record (as an escalation);
  * logs every call to the audit log;
  * if the model stops early, errors, or loops, finishes the standard plan in code
    (logged as 'guard_fallback') so a submission is never silently dropped.

mode="planned" skips the model's tool choice and runs the standard plan directly
(the model is still used for extraction). It is faster on a CPU-only laptop.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import calcs, checks, extract, ingest, llm, registry, retrieve
from .connectors.cmms import CMMSExport
from .connectors.gis import GISLayer
from .schema import FieldTest
from .store import AGENT_ACTOR, AgentStore

PLAN = ["read_submission", "extract_fields", "lookup_hydrant", "find_work_order",
        "compute_flow", "check_history", "stage_record"]

PREREQS = {
    "read_submission": [],
    "extract_fields": ["read_submission"],
    "lookup_hydrant": ["extract_fields"],
    "find_work_order": ["lookup_hydrant"],
    "retrieve_clauses": [],
    "compute_flow": ["lookup_hydrant"],
    "check_history": ["compute_flow"],
    "stage_record": ["lookup_hydrant"],
}

TOOLS = [
    {"type": "function", "function": {"name": "read_submission",
     "description": "Read the submitted field report (email, PDF form, or crew CSV row). Call first.",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "extract_fields",
     "description": "Extract the flow test fields from the submission into a validated record.",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "lookup_hydrant",
     "description": "Look up the test hydrant (where static and residual pressure were read) in the GIS hydrant layer (read-only). Also runs the "
                    "required-data checks.",
     "parameters": {"type": "object", "properties": {"hydrant_ref": {"type": "string",
                    "description": "Hydrant ID as written in the submission"}}, "required": ["hydrant_ref"]}}},
    {"type": "function", "function": {"name": "find_work_order",
     "description": "Find the CMMS flow-test work order for the hydrant and test date (read-only).",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "retrieve_clauses",
     "description": "Search the clause registry and the utility's copies of NFPA 291 and AWWA M17/M31/M32.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "compute_flow",
     "description": "Compute outlet flows, total flow and the NFPA 291 projection in Python. Refused if the "
                    "record needs a person.",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "check_history",
     "description": "Compare with this hydrant's previous approved test and apply the review rules.",
     "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {"name": "stage_record",
     "description": "Stage the record for engineer review. This is the last step. The engineer, not the agent, "
                    "decides whether it enters the official log.",
     "parameters": {"type": "object", "properties": {}}}},
]
TOOL_NAMES = {t["function"]["name"] for t in TOOLS}

SYSTEM = """You are a records assistant for a water utility's distribution engineer.
Your job: process one hydrant flow test submission and stage it for the engineer's review.
Use the tools. Typical order: read_submission, extract_fields, lookup_hydrant, find_work_order,
compute_flow, check_history, stage_record. You may call retrieve_clauses to look up the governing rule
for anything unusual. Never state or calculate numbers yourself; tools compute them.
If a tool says the record needs a person, call stage_record so the engineer sees the escalation.
You cannot approve records or change GIS or CMMS. Stop after stage_record."""


@dataclass
class RunContext:
    run_id: str
    path: Path
    source: dict
    text: str = ""
    preset_fields: FieldTest | None = None
    fields: FieldTest | None = None
    extraction_meta: dict = field(default_factory=dict)
    gis: dict | None = None
    hydrant: dict | None = None
    work_order: dict | None = None
    result: calcs.TestResult | None = None
    prior: dict | None = None
    findings: list[dict] = field(default_factory=list)
    retrieved: list[dict] = field(default_factory=list)
    done: set = field(default_factory=set)
    stage_id: int | None = None
    tool_trace: list[str] = field(default_factory=list)
    llm_seconds: float = 0.0
    extra_tests: list[FieldTest] = field(default_factory=list)   # other tests found in the same submission
    tests_in_submission: int = 1

    @property
    def escalated(self) -> bool:
        return any(f["level"] == "escalate" for f in self.findings)


class Agent:
    def __init__(self, store: AgentStore, gis: GISLayer | None = None, cmms: CMMSExport | None = None,
                 model: str | None = None, mode: str = "agentic", extractor: str = "llm", max_turns: int = 14):
        self.store, self.gis, self.cmms = store, gis or GISLayer(), cmms or CMMSExport()
        self.model, self.mode, self.extractor, self.max_turns = model, mode, extractor, max_turns

    # ------------------------------------------------------------------ public
    def process_file(self, path: Path) -> list[RunContext]:
        path = Path(path)
        source = self.store.register_source(path)
        if path.suffix.lower() == ".csv":
            text = ingest.read_text(path)
            lines = text.splitlines()
            runs = []
            for i, ft in enumerate(ingest.parse_crew_csv(path)):
                ctx = RunContext(run_id=uuid.uuid4().hex[:12], path=path, source=source, preset_fields=ft)
                ctx.text = lines[0] + "\n" + lines[i + 1]
                runs.append(self._run(ctx))
            return runs
        first = self._run(RunContext(run_id=uuid.uuid4().hex[:12], path=path, source=source))
        runs = [first]
        # A thread can hold several tests (an original and a retest). Each becomes its own staged record.
        for i, ft in enumerate(first.extra_tests, 2):
            ctx = RunContext(run_id=uuid.uuid4().hex[:12], path=path, source=source, preset_fields=ft,
                             text=first.text, tests_in_submission=first.tests_in_submission)
            ctx.extraction_meta = {"method": f"llm (test {i} of {first.tests_in_submission} from one extraction)"}
            runs.append(self._run(ctx))
        return runs

    # ------------------------------------------------------------------ loop
    def _run(self, ctx: RunContext) -> RunContext:
        self.store.log(ctx.run_id, AGENT_ACTOR, "start", {"file": ctx.path.name, "mode": self.mode,
                                                         "model": self.model or llm.MODEL, "extractor": self.extractor})
        if self.mode == "agentic":
            try:
                self._agentic(ctx)
            except Exception as e:  # model offline, malformed tool call, etc.
                self.store.log(ctx.run_id, "guard", "model_error", None, {"error": str(e)[:300]})
        if ctx.stage_id is None:
            if self.mode == "agentic":
                self.store.log(ctx.run_id, "guard", "guard_fallback", {"completed": sorted(ctx.done)}, None)
            for step in PLAN:
                if ctx.stage_id is not None:
                    break
                if step in ctx.done:
                    continue
                if step == "compute_flow" and ctx.escalated:
                    continue
                if step == "check_history" and ctx.result is None:
                    continue
                args = {"hydrant_ref": ctx.fields.residual_hydrant_id or ""} if step == "lookup_hydrant" else {}
                self.call_tool(ctx, step, args, actor="plan")
        self.store.log(ctx.run_id, AGENT_ACTOR, "end", None, {"stage_id": ctx.stage_id, "trace": ctx.tool_trace})
        return ctx

    def _agentic(self, ctx: RunContext) -> None:
        messages = [{"role": "system", "content": SYSTEM},
                    {"role": "user", "content": f"New submission received: {ctx.path.name}. Process it."}]
        for _ in range(self.max_turns):
            msg, secs = llm.chat(messages, model=self.model, tools=TOOLS)
            ctx.llm_seconds += secs
            calls = msg.tool_calls or []
            if not calls:
                return  # model stopped; guard fallback finishes if needed
            messages.append({"role": "assistant", "content": msg.content or "",
                             "tool_calls": [{"id": c.id, "type": "function",
                                             "function": {"name": c.function.name, "arguments": c.function.arguments}}
                                            for c in calls]})
            for c in calls:
                try:
                    args = json.loads(c.function.arguments or "{}")
                except json.JSONDecodeError:
                    args = {}
                out = self.call_tool(ctx, c.function.name, args, actor=AGENT_ACTOR)
                messages.append({"role": "tool", "tool_call_id": c.id, "content": json.dumps(out, default=str)[:2500]})
            if ctx.stage_id is not None:
                return

    # ------------------------------------------------------------------ guard
    def call_tool(self, ctx: RunContext, name: str, args: dict, actor: str = AGENT_ACTOR) -> dict:
        if name not in TOOL_NAMES:
            out = {"refused": True, "reason": f"'{name}' is not an available tool. The agent cannot approve "
                   "records, write to GIS or CMMS, or issue reports."}
            self.store.log(ctx.run_id, "guard", "boundary_refused", {"tool": name, "args": args}, out)
            return out
        missing = [p for p in PREREQS[name] if p not in ctx.done]
        if missing:
            out = {"refused": True, "reason": f"Call {', '.join(missing)} first."}
            self.store.log(ctx.run_id, "guard", "order_refused", {"tool": name}, out)
            return out
        if name == "compute_flow" and ctx.escalated:
            out = {"refused": True, "reason": "This record needs a person. Do not compute; call stage_record."}
            self.store.log(ctx.run_id, "guard", "escalation_refused", {"tool": name}, out)
            return out
        if name in ctx.done and name != "retrieve_clauses":
            return {"note": f"{name} already done", "next": self._next_hint(ctx)}
        out = getattr(self, f"_t_{name}")(ctx, **{k: v for k, v in args.items() if k in ("hydrant_ref", "query")})
        ctx.done.add(name)
        ctx.tool_trace.append(name)
        self.store.log(ctx.run_id, actor, name, args, out)
        if isinstance(out, dict) and ctx.stage_id is None:
            out["next"] = self._next_hint(ctx)
        return out

    def _next_hint(self, ctx: RunContext) -> str:
        for step in PLAN:
            if step not in ctx.done and not (step in ("compute_flow", "check_history") and ctx.escalated):
                return step
        return "stop"

    # ------------------------------------------------------------------ tools
    def _t_read_submission(self, ctx: RunContext) -> dict:
        if not ctx.text:
            ctx.text = ingest.read_text(ctx.path)
        return {"file": ctx.path.name, "kind": ctx.source["kind"], "characters": len(ctx.text),
                "sha256": ctx.source["sha256"][:16], "preview": ctx.text[:400]}

    def _t_extract_fields(self, ctx: RunContext) -> dict:
        if ctx.preset_fields is not None:
            ctx.fields = ctx.preset_fields
            ctx.extraction_meta = ctx.extraction_meta or {"method": "csv column map (deterministic)"}
        elif self.extractor == "rules":
            ctx.fields, ctx.extraction_meta = extract.extract_with_rules(ctx.text), {"method": "regex baseline"}
        else:
            try:
                tests, meta = extract.extract_with_llm(ctx.text, model=self.model)
                tests = extract.resolve_context_ids(tests, ctx.text)
                meta["dropped"] = extract.drop_projected_as_measured(tests, ctx.text)
                ctx.fields, ctx.extra_tests = tests[0], tests[1:]
                ctx.tests_in_submission = len(tests)
                ctx.extraction_meta = meta | {"method": "llm" + (f" (test 1 of {len(tests)})" if len(tests) > 1 else "")}
                ctx.llm_seconds += meta["seconds"]
            except Exception as e:
                ctx.fields = FieldTest()
                ctx.extraction_meta = {"method": "llm", "error": str(e)[:300]}
        if ctx.tests_in_submission > 1:
            ctx.findings.append(checks._f("INFO_MULTIPLE_TESTS", "info", "UTIL-MULTIPLE-TESTS",
                                          f"This submission contains {ctx.tests_in_submission} tests. Each is staged "
                                          "as its own record; this one is dated "
                                          f"{ctx.fields.test_date or 'unknown'}."))
        if ctx.fields.hydrant_id_from_context and ctx.fields.residual_hydrant_id:
            ctx.findings.append(checks._f("FLAG_ID_FROM_CONTEXT", "flag", "UTIL-ID-FROM-CONTEXT",
                                          f"Hydrant {ctx.fields.residual_hydrant_id} was not named with this test; it "
                                          "was taken from another message in the thread (for example, 'same hydrants "
                                          "as before'). Confirm the hydrant before approving."))
        bad = extract.ungrounded_values(ctx.fields, ctx.text)
        if bad:
            ctx.findings.append(checks._f("ESC_UNGROUNDED", "escalate", "M17-TEST-RECORD",
                                          "Extracted value(s) not found in the original submission: "
                                          + ", ".join(bad) + ". Check the original before logging."))
        return {"fields": ctx.fields.model_dump(), "ungrounded": bad,
                "method": ctx.extraction_meta.get("method"),
                "other_tests_in_submission": len(ctx.extra_tests)}

    def _t_lookup_hydrant(self, ctx: RunContext, hydrant_ref: str = "") -> dict:
        ref = hydrant_ref or (ctx.fields.residual_hydrant_id or "")
        ctx.gis = self.gis.lookup(ref)
        ctx.hydrant = ctx.gis.get("hydrant")
        ctx.findings += checks.pre_calc_checks(ctx.fields, ctx.gis)
        esc = [f["code"] for f in ctx.findings if f["level"] == "escalate"]
        return {"gis_status": ctx.gis["status"], "hydrant": ctx.hydrant, "candidates": ctx.gis["candidates"],
                "needs_person": bool(esc), "escalations": esc}

    def _t_find_work_order(self, ctx: RunContext) -> dict:
        hid = ctx.hydrant["hydrant_id"] if ctx.hydrant else None
        ctx.work_order = self.cmms.matching_flow_test(hid, ctx.fields.test_date) if hid else None
        if hid and not ctx.work_order:
            ctx.findings.append(checks._f("INFO_NO_WORK_ORDER", "info", "M17-TEST-RECORD",
                                          f"No completed CMMS flow-test work order for {hid} on "
                                          f"{ctx.fields.test_date}. Outside tests (fire department, contractors) "
                                          "often have none."))
        return {"work_order": ctx.work_order}

    def _t_retrieve_clauses(self, ctx: RunContext, query: str = "") -> dict:
        hits = retrieve.search(query or "hydrant flow test", k=3)
        ctx.retrieved += hits
        return {"results": hits}

    def _t_compute_flow(self, ctx: RunContext) -> dict:
        f = ctx.fields
        outlets = [calcs.OutletInput(o.diameter_in, o.pitot_psi, o.coefficient or calcs.DEFAULT_OUTLET_COEFFICIENT,
                                     o.reported_flow_gpm)
                   for o in f.outlets if (o.diameter_in and o.pitot_psi) or o.reported_flow_gpm]
        ctx.result = calcs.compute_test(f.static_psi, f.residual_psi, outlets)
        return {"result": ctx.result.as_dict(), "computed_by": "hydrant_agent/calcs.py"}

    def _t_check_history(self, ctx: RunContext) -> dict:
        hid = ctx.hydrant["hydrant_id"]
        ctx.prior = self.store.latest_test(hid, before_date=ctx.fields.test_date)
        new = checks.post_calc_checks(ctx.fields, ctx.result, ctx.hydrant, ctx.prior)
        ctx.findings += new
        return {"prior_test_date": ctx.prior["test_date"] if ctx.prior else None,
                "flags": [f["code"] for f in new if f["level"] == "flag"]}

    def _t_stage_record(self, ctx: RunContext) -> dict:
        for fd in ctx.findings:  # attach the best supporting page from the user's licensed copy, if indexed
            fd["supporting_passage"] = retrieve.supporting_passage(fd["clause_id"])
        f = ctx.fields
        payload = {
            "fields": f.model_dump() if f else {},
            "result": ctx.result.as_dict() if ctx.result else None,
            "curve": calcs.flow_pressure_curve(ctx.result.total_flow_gpm, f.static_psi, f.residual_psi)
            if ctx.result else None,
            "hydrant": ctx.hydrant, "gis_status": ctx.gis["status"] if ctx.gis else None,
            "gis_candidates": ctx.gis["candidates"] if ctx.gis else [],
            "work_order": ctx.work_order,
            "prior_test": {k: ctx.prior[k] for k in ("test_id", "test_date", "static_psi", "flow_at_rating_gpm")}
            if ctx.prior else None,
            "extraction": {k: v for k, v in ctx.extraction_meta.items() if k != "raw"},
            "retrieved": ctx.retrieved,
            "tool_trace": ctx.tool_trace + ["stage_record"],
        }
        hid = ctx.hydrant["hydrant_id"] if ctx.hydrant else (f.residual_hydrant_id if f else None)
        ctx.stage_id = self.store.stage_test(ctx.run_id, ctx.source["source_id"], hid, payload, ctx.findings,
                                             escalated=ctx.escalated)
        return {"stage_id": ctx.stage_id, "status": "escalated" if ctx.escalated else "pending engineer review"}
