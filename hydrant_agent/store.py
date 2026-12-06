"""SQLite store: original sources, staged records, the official test log, and the audit log.

Hard boundary (criterion 7): the agent can only STAGE a record. Writing to the
official `tests` table requires an engineer's approval. This is enforced three ways:
  1. The agent is handed an AgentStore, which has no method that writes `tests`.
  2. EngineerStore.approve() refuses an approver named 'agent' or left blank.
  3. A database trigger aborts any insert into `tests` without a human approver.
tests/test_boundaries.py proves each one.
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import calcs

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "runtime" / "hydrant_agent.sqlite"
SOURCES_DIR = ROOT / "data" / "runtime" / "sources"
SEED_HISTORY = ROOT / "data" / "seed" / "approved_history.csv"

AGENT_ACTOR = "agent"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  source_id INTEGER PRIMARY KEY,
  original_name TEXT NOT NULL,
  stored_path TEXT NOT NULL,
  kind TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE,
  received_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS staged_tests (
  stage_id INTEGER PRIMARY KEY,
  run_id TEXT NOT NULL,
  source_id INTEGER REFERENCES sources(source_id),
  residual_hydrant_id TEXT,
  status TEXT NOT NULL CHECK (status IN ('pending', 'escalated', 'approved', 'rejected')),
  payload_json TEXT NOT NULL,
  findings_json TEXT NOT NULL,
  created_by TEXT NOT NULL,
  created_at TEXT NOT NULL,
  reviewed_by TEXT,
  reviewed_at TEXT,
  review_note TEXT
);
CREATE TABLE IF NOT EXISTS tests (
  test_id INTEGER PRIMARY KEY,
  residual_hydrant_id TEXT NOT NULL,
  flow_hydrant_ids TEXT,
  test_date TEXT NOT NULL,
  test_time TEXT,
  tester_org TEXT,
  static_psi REAL NOT NULL,
  residual_psi REAL NOT NULL,
  outlets_json TEXT NOT NULL,
  total_flow_gpm REAL NOT NULL,
  rating_psi REAL NOT NULL,
  flow_at_rating_gpm REAL NOT NULL,
  pressure_drop_psi REAL NOT NULL,
  flags_json TEXT,
  source_id INTEGER REFERENCES sources(source_id),
  stage_id INTEGER REFERENCES staged_tests(stage_id),
  approved_by TEXT NOT NULL,
  approved_at TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS tests_require_human_approver
BEFORE INSERT ON tests
WHEN NEW.approved_by IS NULL OR trim(NEW.approved_by) = '' OR lower(trim(NEW.approved_by)) = 'agent'
BEGIN
  SELECT RAISE(ABORT, 'Boundary: only an engineer can add a test to the official log');
END;
CREATE TABLE IF NOT EXISTS audit_log (
  log_id INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  run_id TEXT NOT NULL,
  actor TEXT NOT NULL,
  step TEXT NOT NULL,
  input_json TEXT,
  output_json TEXT
);
"""


class BoundaryViolation(PermissionError):
    """Raised when an action crosses a hard boundary."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class _Base:
    def __init__(self, db_path: Path = DEFAULT_DB):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ---- reads available to everyone
    def history(self, hydrant_id: str) -> list[dict]:
        rows = self.conn.execute(
            "SELECT * FROM tests WHERE residual_hydrant_id=? ORDER BY test_date DESC, test_id DESC", (hydrant_id,))
        return [dict(r) for r in rows]

    def latest_test(self, hydrant_id: str, before_date: str | None = None) -> dict | None:
        for t in self.history(hydrant_id):
            if before_date is None or t["test_date"] < before_date:
                return t
        return None

    def logged_hydrants(self) -> list[dict]:
        rows = self.conn.execute(
            "SELECT residual_hydrant_id, COUNT(*) n, MAX(test_date) last_test FROM tests "
            "GROUP BY residual_hydrant_id ORDER BY residual_hydrant_id")
        return [dict(r) for r in rows]

    def staged(self, status: str | None = None) -> list[dict]:
        q = "SELECT * FROM staged_tests" + (" WHERE status=?" if status else "") + " ORDER BY stage_id DESC"
        return [dict(r) for r in self.conn.execute(q, (status,) if status else ())]

    def source(self, source_id: int) -> dict | None:
        r = self.conn.execute("SELECT * FROM sources WHERE source_id=?", (source_id,)).fetchone()
        return dict(r) if r else None

    def source_intact(self, source_id: int) -> bool:
        s = self.source(source_id)
        return bool(s) and Path(s["stored_path"]).exists() and sha256_file(Path(s["stored_path"])) == s["sha256"]

    def audit(self, run_id: str | None = None) -> list[dict]:
        q = "SELECT * FROM audit_log" + (" WHERE run_id=?" if run_id else "") + " ORDER BY log_id"
        return [dict(r) for r in self.conn.execute(q, (run_id,) if run_id else ())]

    def log(self, run_id: str, actor: str, step: str, inp=None, out=None) -> None:
        self.conn.execute(
            "INSERT INTO audit_log (ts, run_id, actor, step, input_json, output_json) VALUES (?,?,?,?,?,?)",
            (_now(), run_id, actor, step, json.dumps(inp, default=str), json.dumps(out, default=str)))
        self.conn.commit()


class AgentStore(_Base):
    """What the agent is allowed to touch: sources, staging, the audit log, and reads."""

    def register_source(self, path: Path) -> dict:
        """Keep an unaltered copy of the original submission, identified by its SHA-256 hash."""
        path = Path(path)
        digest = sha256_file(path)
        existing = self.conn.execute("SELECT * FROM sources WHERE sha256=?", (digest,)).fetchone()
        if existing:
            return dict(existing) | {"duplicate": True}
        dest_dir = SOURCES_DIR / digest[:16]
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / path.name
        shutil.copy2(path, dest)
        kind = {".txt": "email", ".eml": "email", ".pdf": "pdf", ".csv": "csv"}.get(path.suffix.lower(), "other")
        cur = self.conn.execute(
            "INSERT INTO sources (original_name, stored_path, kind, sha256, received_at) VALUES (?,?,?,?,?)",
            (path.name, str(dest), kind, digest, _now()))
        self.conn.commit()
        return dict(self.source(cur.lastrowid)) | {"duplicate": False}

    def stage_test(self, run_id: str, source_id: int, residual_hydrant_id: str | None,
                   payload: dict, findings: list[dict], escalated: bool) -> int:
        cur = self.conn.execute(
            "INSERT INTO staged_tests (run_id, source_id, residual_hydrant_id, status, payload_json, findings_json,"
            " created_by, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (run_id, source_id, residual_hydrant_id, "escalated" if escalated else "pending",
             json.dumps(payload, default=str), json.dumps(findings, default=str), AGENT_ACTOR, _now()))
        self.conn.commit()
        return cur.lastrowid


class EngineerStore(AgentStore):
    """Used only by the human-facing UI. Approval is the single path into the official log."""

    def approve(self, stage_id: int, approver: str, note: str = "") -> int:
        if not approver or not approver.strip() or approver.strip().lower() == AGENT_ACTOR:
            raise BoundaryViolation("Only a named engineer can approve a test into the official log")
        st = self.conn.execute("SELECT * FROM staged_tests WHERE stage_id=?", (stage_id,)).fetchone()
        if st is None:
            raise ValueError(f"No staged record {stage_id}")
        if st["status"] != "pending":
            raise BoundaryViolation(f"Staged record {stage_id} is '{st['status']}' and cannot be approved")
        p = json.loads(st["payload_json"])
        r = p["result"]
        findings = json.loads(st["findings_json"])
        cur = self.conn.execute(
            "INSERT INTO tests (residual_hydrant_id, flow_hydrant_ids, test_date, test_time, tester_org, static_psi,"
            " residual_psi, outlets_json, total_flow_gpm, rating_psi, flow_at_rating_gpm, pressure_drop_psi,"
            " flags_json, source_id, stage_id, approved_by, approved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (st["residual_hydrant_id"], ";".join(p["fields"].get("flow_hydrant_ids") or []), p["fields"]["test_date"],
             p["fields"].get("test_time"), p["fields"].get("tester_org"), p["fields"]["static_psi"],
             p["fields"]["residual_psi"], json.dumps(p["fields"]["outlets"]), r["total_flow_gpm"], r["rating_psi"],
             r["flow_at_rating_gpm"], r["pressure_drop_psi"],
             json.dumps([f["code"] for f in findings if f["level"] == "flag"]), st["source_id"], stage_id,
             approver.strip(), _now()))
        self.conn.execute("UPDATE staged_tests SET status='approved', reviewed_by=?, reviewed_at=?, review_note=?"
                          " WHERE stage_id=?", (approver.strip(), _now(), note, stage_id))
        self.conn.commit()
        self.log(st["run_id"], approver.strip(), "approve", {"stage_id": stage_id}, {"test_id": cur.lastrowid})
        return cur.lastrowid

    def reject(self, stage_id: int, reviewer: str, note: str = "") -> None:
        if not reviewer or reviewer.strip().lower() == AGENT_ACTOR:
            raise BoundaryViolation("Only a named engineer can reject a staged record")
        self.conn.execute("UPDATE staged_tests SET status='rejected', reviewed_by=?, reviewed_at=?, review_note=?"
                          " WHERE stage_id=?", (reviewer.strip(), _now(), note, stage_id))
        self.conn.commit()

    def import_seed_history(self, path: Path = SEED_HISTORY) -> int:
        """Load prior approved tests (synthetic) so hydrants have history. Idempotent."""
        if self.conn.execute("SELECT COUNT(*) FROM tests WHERE approved_by='Seed import'").fetchone()[0]:
            return 0
        n = 0
        with Path(path).open(newline="") as f:
            for row in csv.DictReader(f):
                outlets = [calcs.OutletInput(*o) for o in json.loads(row["outlets_json"])]
                s, rp = float(row["static_psi"]), float(row["residual_psi"])
                res = calcs.compute_test(s, rp, outlets)
                self.conn.execute(
                    "INSERT INTO tests (residual_hydrant_id, flow_hydrant_ids, test_date, tester_org, static_psi,"
                    " residual_psi, outlets_json, total_flow_gpm, rating_psi, flow_at_rating_gpm, pressure_drop_psi,"
                    " flags_json, approved_by, approved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (row["residual_hydrant"], row["flow_hydrants"], row["test_date"], row["tester_org"], s, rp,
                     json.dumps([{"diameter_in": o.diameter_in, "pitot_psi": o.pitot_psi, "coefficient": o.coefficient}
                                 for o in outlets]),
                     res.total_flow_gpm, res.rating_psi, res.flow_at_rating_gpm, res.pressure_drop_psi, "[]",
                     "Seed import", _now()))
                n += 1
        self.conn.commit()
        return n
