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
