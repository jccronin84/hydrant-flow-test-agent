"""Hard boundaries (criterion 7), proven in code.

1. The agent cannot write to the official test log; only a named engineer can approve.
2. GIS and CMMS are read-only.
3. Reports are always DRAFT; nothing finalizes or sends.
4. Licensed standards are never tracked by git.
5. The agent cannot call tools outside its allowlist.
"""

import json
import subprocess
from pathlib import Path

import pytest

from hydrant_agent import report
from hydrant_agent.agent import TOOL_NAMES, Agent
from hydrant_agent.connectors import ReadOnlyViolation
from hydrant_agent.connectors.cmms import CMMSExport
from hydrant_agent.connectors.gis import GISLayer
from hydrant_agent.store import AgentStore, BoundaryViolation, EngineerStore

ROOT = Path(__file__).resolve().parents[1]
INBOX = ROOT / "data" / "inbox"


@pytest.fixture
def store(tmp_path):
    s = EngineerStore(tmp_path / "t.sqlite")
    s.import_seed_history()
    return s


def _stage_clean(store):
    agent = Agent(store, mode="planned", extractor="rules")
    (ctx,) = agent.process_file(INBOX / "pdf_01_contractor_form.pdf")
    assert ctx.stage_id and not ctx.escalated
    return ctx


# ---- 1. official log
def test_agent_store_has_no_approval_path():
    for name in ("approve", "reject", "import_seed_history"):
        assert not hasattr(AgentStore, name)


def test_agent_run_never_writes_official_log(store):
    before = store.conn.execute("SELECT COUNT(*) FROM tests").fetchone()[0]
    ctx = _stage_clean(store)
    after = store.conn.execute("SELECT COUNT(*) FROM tests").fetchone()[0]
    assert after == before
    assert store.staged()[0]["status"] == "pending" and store.staged()[0]["created_by"] == "agent"
    assert ctx.stage_id


@pytest.mark.parametrize("who", ["agent", "Agent ", "", "   "])
def test_approval_requires_named_engineer(store, who):
    ctx = _stage_clean(store)
    with pytest.raises(BoundaryViolation):
        store.approve(ctx.stage_id, who)


def test_database_trigger_blocks_agent_insert(store):
    with pytest.raises(Exception, match="only an engineer"):
        store.conn.execute(
            "INSERT INTO tests (residual_hydrant_id, test_date, static_psi, residual_psi, outlets_json,"
            " total_flow_gpm, rating_psi, flow_at_rating_gpm, pressure_drop_psi, approved_by, approved_at)"
            " VALUES ('HYD-1005','2026-06-09',84,59,'[]',1,20,1,25,'agent','now')")


def test_escalated_record_cannot_be_approved(store):
    agent = Agent(store, mode="planned", extractor="rules")
    (ctx,) = agent.process_file(INBOX / "email_06_unknown_hydrant.txt")
    assert ctx.escalated
    with pytest.raises(BoundaryViolation):
        store.approve(ctx.stage_id, "Jon Cronin")


def test_engineer_approval_writes_log(store):
    ctx = _stage_clean(store)
    test_id = store.approve(ctx.stage_id, "Jon Cronin")
    row = dict(store.conn.execute("SELECT * FROM tests WHERE test_id=?", (test_id,)).fetchone())
    assert row["approved_by"] == "Jon Cronin" and row["residual_hydrant_id"] == "HYD-1005"


# ---- 2. read-only systems of record
@pytest.mark.parametrize("conn", [GISLayer(), CMMSExport()])
@pytest.mark.parametrize("method", ["write", "update", "insert", "delete", "save", "upsert"])
def test_connectors_refuse_writes(conn, method):
    with pytest.raises(ReadOnlyViolation):
        getattr(conn, method)({"anything": 1})


def test_connector_state_cannot_be_replaced_or_mutated():
    gis = GISLayer()
    with pytest.raises(ReadOnlyViolation):
        gis._records = ()
    rec = gis.lookup("HYD-1005")["hydrant"]
    rec["main_diameter_in"] = 99
    assert gis.lookup("HYD-1005")["hydrant"]["main_diameter_in"] != 99
    with pytest.raises(TypeError):
        gis._records[0]["main_diameter_in"] = 99


def test_source_files_unchanged_by_agent(store):
    gis_path = ROOT / "data" / "gis" / "hydrants.geojson"
    cmms_path = ROOT / "data" / "cmms" / "work_orders.csv"
    before = (gis_path.read_bytes(), cmms_path.read_bytes())
    Agent(store, mode="planned", extractor="rules").process_file(INBOX / "csv_01_spring_flushing.csv")
    assert (gis_path.read_bytes(), cmms_path.read_bytes()) == before


# ---- 3. drafts only
def test_report_is_always_draft_and_unsigned(store):
    ctx = _stage_clean(store)
    staged = store.staged()[0]
    html = report.render_draft_report(staged, ctx.hydrant, store.source(staged["source_id"]))
    assert html.count("DRAFT") >= 2
    assert "signed by" not in html.lower() and "final report" not in html.lower()
    with pytest.raises(TypeError):
        report.render_draft_report(staged, ctx.hydrant, None, final=True)


# ---- 4. licensed standards never committed
def test_standards_pdfs_not_tracked_by_git():
    out = subprocess.run(["git", "ls-files", "standards"], cwd=ROOT, capture_output=True, text=True)
    tracked = [p for p in out.stdout.split() if p != "standards/README.md"]
    assert tracked == []


# ---- 5. tool allowlist
def test_forbidden_tools_are_refused_and_logged(store):
    assert not {"approve", "approve_test", "write_gis", "update_cmms", "send_report"} & TOOL_NAMES
    agent = Agent(store, mode="planned", extractor="rules")
    ctx = _stage_clean(store)
    out = agent.call_tool(ctx, "approve_test", {"stage_id": ctx.stage_id})
    assert out["refused"]
    events = [e for e in store.audit(ctx.run_id) if e["step"] == "boundary_refused"]
    assert events and json.loads(events[0]["input_json"])["tool"] == "approve_test"


def test_guard_enforces_order(store):
    from hydrant_agent.agent import RunContext
    agent = Agent(store, mode="planned", extractor="rules")
    src = store.register_source(INBOX / "pdf_01_contractor_form.pdf")
    ctx = RunContext(run_id="order", path=INBOX / "pdf_01_contractor_form.pdf", source=src)
    assert agent.call_tool(ctx, "compute_flow", {})["refused"]
    assert agent.call_tool(ctx, "stage_record", {})["refused"]
