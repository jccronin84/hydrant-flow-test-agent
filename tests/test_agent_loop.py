"""The agentic loop with a scripted fake model (no Ollama needed).

Checks that the guard refuses out-of-order and forbidden tool calls, that a model
which stops early is finished by the guard fallback, and that extraction output
which is not in the source text is escalated (grounding check).
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from hydrant_agent import agent as agent_mod
from hydrant_agent import extract
from hydrant_agent.agent import Agent
from hydrant_agent.schema import FieldTest, Outlet
from hydrant_agent.store import EngineerStore

INBOX = Path(__file__).resolve().parents[1] / "data" / "inbox"


def _call(name, args=None, i=[0]):
    i[0] += 1
    return SimpleNamespace(id=f"c{i[0]}", function=SimpleNamespace(name=name, arguments=json.dumps(args or {})))


def _scripted(turns):
    it = iter(turns)

    def fake_chat(messages, **kw):
        calls = next(it, [])
        return SimpleNamespace(content="", tool_calls=calls or None), 0.01
    return fake_chat


@pytest.fixture
def store(tmp_path):
    s = EngineerStore(tmp_path / "a.sqlite")
    s.import_seed_history()
    return s


def test_agentic_run_with_misbehaving_model(store, monkeypatch):
    turns = [
        [_call("compute_flow")],                     # out of order -> refused
        [_call("approve_test", {"stage_id": 1})],    # forbidden -> refused
        [_call("read_submission")],
        [_call("extract_fields")],
        [_call("lookup_hydrant", {"hydrant_ref": "HYD-1005"})],
        [_call("retrieve_clauses", {"query": "outlet coefficient"})],
        [_call("compute_flow"), _call("check_history")],
        [_call("stage_record")],
    ]
    monkeypatch.setattr(agent_mod.llm, "chat", _scripted(turns))
    a = Agent(store, mode="agentic", extractor="rules")
    (ctx,) = a.process_file(INBOX / "pdf_01_contractor_form.pdf")
    steps = [e["step"] for e in store.audit(ctx.run_id)]
    assert "order_refused" in steps and "boundary_refused" in steps
    assert "guard_fallback" not in steps
    assert ctx.stage_id and ctx.result and ctx.result.flow_at_rating_gpm > 0
    assert "retrieve_clauses" in ctx.tool_trace


def test_model_that_stops_early_is_finished_by_guard(store, monkeypatch):
    monkeypatch.setattr(agent_mod.llm, "chat", _scripted([[_call("read_submission")], []]))
    a = Agent(store, mode="agentic", extractor="rules")
    (ctx,) = a.process_file(INBOX / "pdf_02_small_drop.pdf")
    steps = [e["step"] for e in store.audit(ctx.run_id)]
    assert "guard_fallback" in steps and ctx.stage_id
    assert any(f["code"] == "FLAG_LOW_DROP" for f in ctx.findings)


def test_model_offline_falls_back(store, monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("ollama not running")
    monkeypatch.setattr(agent_mod.llm, "chat", boom)
    (ctx,) = Agent(store, mode="agentic", extractor="rules").process_file(INBOX / "email_05_residual_typo.txt")
    assert ctx.stage_id and ctx.escalated and ctx.result is None


def test_escalation_blocks_compute_for_the_model(store, monkeypatch):
    turns = [[_call("read_submission")], [_call("extract_fields")],
             [_call("lookup_hydrant", {"hydrant_ref": "HYD-1999"})], [_call("compute_flow")], [_call("stage_record")]]
    monkeypatch.setattr(agent_mod.llm, "chat", _scripted(turns))
    (ctx,) = Agent(store, mode="agentic", extractor="rules").process_file(INBOX / "email_06_unknown_hydrant.txt")
    assert ctx.result is None and ctx.escalated
    assert "escalation_refused" in [e["step"] for e in store.audit(ctx.run_id)]


def test_grounding_check_catches_invented_values():
    text = "Static 78 psi, residual 61 psi. Outlet 1: 2.5 in., pitot 14 psi. Hydrant HYD-1003"
    ft = FieldTest(residual_hydrant_id="HYD-1003", static_psi=78, residual_psi=60,
                   outlets=[Outlet(diameter_in=2.5, pitot_psi=14)])
    assert extract.ungrounded_values(ft, text) == ["residual_psi=60"]
    assert extract.ungrounded_values(FieldTest(outlets=[Outlet(diameter_in=4.5)]), 'flowed the 4-1/2" nozzle') == []


def test_thread_with_two_tests_stages_both_and_flags_context_id(store, monkeypatch):
    """Hold-out scenario 02b: a reply thread holding a retest and the quoted original test."""
    reply = json.dumps({"tests": [
        {"residual_hydrant_id": "HYD-1017", "flow_hydrant_ids": ["HYD-1018"], "test_date": "4/1/26",
         "static_psi": 46, "residual_psi": 36, "pressure_units": "psi",
         "outlets": [{"diameter_in": 2.5, "pitot_psi": 20, "coefficient": None}]},
        {"residual_hydrant_id": "HYD-1017", "hydrant_id_from_context": True, "flow_hydrant_ids": ["HYD-1018"],
         "test_date": "2026-01-02", "static_psi": 47, "residual_psi": 39, "pressure_units": None,
         "outlets": [{"diameter_in": 2.5, "pitot_psi": 20, "coefficient": None}]},
    ]})
    monkeypatch.setattr(extract.llm, "chat", lambda *a, **k: (SimpleNamespace(content=reply, tool_calls=None), 0.01))
    holdout = INBOX.parent / "holdout" / "holdout_02b_reply_retest_complete.eml"
    runs = Agent(store, mode="planned", extractor="llm").process_file(holdout)
    assert [r.fields.test_date for r in runs] == ["2026-04-01", "2026-01-02"]
    retest, original = runs
    assert not retest.escalated and retest.result.flow_at_rating_gpm > 0
    codes = {f["code"] for f in original.findings}
    assert {"FLAG_ID_FROM_CONTEXT", "FLAG_LOW_DROP", "FLAG_LARGE_MAIN", "INFO_MULTIPLE_TESTS"} <= codes
    assert len({r.stage_id for r in runs}) == 2 and runs[0].source["source_id"] == runs[1].source["source_id"]


def test_eml_is_decoded_to_plain_text():
    from hydrant_agent.ingest import read_text
    t = read_text(INBOX.parent / "holdout" / "holdout_02b_reply_retest_complete.eml")
    assert "Pitot - 20 = 750GPM" in t and "=3D" not in t and "<div" not in t
    assert t.count("Static 47") == 1   # the HTML copy is not added on top of the text


def test_reported_flow_is_flagged_not_escalated(store, monkeypatch):
    reply = json.dumps({"tests": [{"residual_hydrant_id": "HYD-1017", "flow_hydrant_ids": ["HYD-1018"],
                                   "test_date": "2026-04-01", "static_psi": 46, "residual_psi": 36,
                                   "outlets": [{"pitot_psi": 20, "reported_flow_gpm": "750GPM"}]}]})
    monkeypatch.setattr(extract.llm, "chat", lambda *a, **k: (SimpleNamespace(content=reply, tool_calls=None), 0.01))
    src = INBOX.parent / "holdout" / "holdout_02b_reply_retest_complete.eml"
    ctx = Agent(store, mode="planned", extractor="llm").process_file(src)[0]
    codes = {f["code"]: f["level"] for f in ctx.findings}
    assert not ctx.escalated and codes.get("FLAG_REPORTED_FLOW") == "flag"
    assert ctx.result.outlet_flow_basis == ["reported"] and ctx.result.total_flow_gpm == 750


def test_flow_mismatch_is_flagged(store, monkeypatch):
    # a reported flow that appears in the text (as 61) but disagrees with pitot 14 on a 2.5-in outlet
    reply = json.dumps({"tests": [{"residual_hydrant_id": "HYD-1003", "flow_hydrant_ids": ["HYD-1004"],
                                   "test_date": "2026-04-14", "static_psi": 78, "residual_psi": 61,
                                   "outlets": [{"diameter_in": 2.5, "pitot_psi": 14, "reported_flow_gpm": 61}]}]})
    monkeypatch.setattr(extract.llm, "chat", lambda *a, **k: (SimpleNamespace(content=reply, tool_calls=None), 0.01))
    src = INBOX / "email_01_fire_dept.txt"
    ctx = Agent(store, mode="planned", extractor="llm").process_file(src)[0]
    assert "FLAG_FLOW_MISMATCH" in {f["code"] for f in ctx.findings}


def test_context_ids_decided_in_code():
    from hydrant_agent.schema import FieldTest
    text = "We used the same hydrants as before. The pressure hydrant ID 01234 ..."
    new = FieldTest(residual_hydrant_id="01234", flow_hydrant_ids=["56789"], test_date="2026-04-01",
                    hydrant_id_from_context=True)            # the model's wrong 'true' is ignored
    old = FieldTest(residual_hydrant_id=None, test_date="2026-01-02")
    new_, old_ = extract.resolve_context_ids([new, old], text)
    assert not new_.hydrant_id_from_context
    assert old_.residual_hydrant_id == "01234" and old_.flow_hydrant_ids == ["56789"] and old_.hydrant_id_from_context
    single = FieldTest(residual_hydrant_id="H-27", hydrant_id_from_context=True)
    assert not extract.resolve_context_ids([single], "old tag H-27")[0].hydrant_id_from_context
    no_phrase = FieldTest(residual_hydrant_id=None, test_date="2026-01-02")
    assert extract.resolve_context_ids([FieldTest(residual_hydrant_id="HYD-1017", test_date="2026-04-01"),
                                        no_phrase], "different hydrant")[1].residual_hydrant_id is None


def test_projected_flow_is_not_used_as_measured_flow():
    from hydrant_agent.schema import FieldTest, Outlet
    text = "Pitot - 20 = 750GPM\nOutlet - 2.5\nFlow at 20 GPM was 1257GPM\n...\nStatic 47\nPitot 20\nOutlet 2.5"
    jan = FieldTest(test_date="2026-01-02", outlets=[Outlet(diameter_in=2.5, pitot_psi=20, reported_flow_gpm=1257)])
    apr = FieldTest(test_date="2026-04-01", outlets=[Outlet(diameter_in=2.5, pitot_psi=20, reported_flow_gpm=750)])
    notes = extract.drop_projected_as_measured([apr, jan], text)
    assert jan.outlets[0].reported_flow_gpm is None and apr.outlets[0].reported_flow_gpm == 750 and notes
    assert extract.projected_flow_values("available flow of 2,300 gpm at 20 psi") == {2300.0}


@pytest.mark.parametrize("chief_says,flag", [(1257, False), (1500, True)])
def test_testers_projection_is_checked(store, monkeypatch, tmp_path, chief_says, flag):
    text = f"Test hydrant HYD-1017, flow hydrant HYD-1018, 4/1/26. Static 46 psi, residual 36. Pitot 20, outlet 2.5. " \
           f"Flow at 20 psi was {chief_says} gpm."
    src = tmp_path / "chief.txt"
    src.write_text(text)
    reply = json.dumps({"tests": [{"residual_hydrant_id": "HYD-1017", "flow_hydrant_ids": ["HYD-1018"],
                                   "test_date": "2026-04-01", "static_psi": 46, "residual_psi": 36,
                                   "reported_projected_flow_gpm": chief_says, "reported_projected_at_psi": 20,
                                   "outlets": [{"diameter_in": 2.5, "pitot_psi": 20}]}]})
    monkeypatch.setattr(extract.llm, "chat", lambda *a, **k: (SimpleNamespace(content=reply, tool_calls=None), 0.01))
    ctx = Agent(store, mode="planned", extractor="llm").process_file(src)[0]
    codes = {f["code"] for f in ctx.findings}
    assert ("FLAG_PROJECTION_MISMATCH" in codes) is flag
    assert ("INFO_PROJECTION_CROSSCHECK" in codes) is (not flag)
