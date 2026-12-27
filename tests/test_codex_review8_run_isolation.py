"""Codex Review 8 (`docs/REVIEW_HANDOFF.md` @ `e238869`) Exact Execution-Run Isolation Tests.

Covers every required scenario:
1. Same `case_id`, different execution runs (never stitched via `meta.case_id` fallback!).
2. Missing run identity (blank `source_run_id` AND unscoped traces even with matching `meta.case_id`).
3. Conflicting run identities (within a trace row AND between trace and receipt `effect_summary_json`).
4. Valid same-run recovery chain (all events + receipt scoped to the exact same `run_id`).
5. Actual `run_common_case()` runtime recovery propagating unique `run_id` through failure, restart,
   reconciliation, and `action_receipts.effect_summary_json`, followed by successful lesson admission.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from vaidh_app.llm import LLMResponse
from vaidh_app.memory import ExperientialLessonGate
from vaidh_app.runner import run_common_case
from vaidh_app.schemas import TraceEvent
from vaidh_app.store import SQLiteStore


def _seed_ledger(store: SQLiteStore, action_id: str, receipt_id: str, run_id: str | None) -> None:
    eff = {"operation": "create_calendar_reminder", "action_id": action_id, "calendar_event_id": action_id}
    if run_id is not None:
        eff["run_id"] = run_id
    store.conn.execute(
        "INSERT OR REPLACE INTO action_receipts VALUES (?, ?, ?, 'ph', 'svh', 'ap-1', 'lead', ?, 'committed', '2026-12-27T00:00:00Z', 303)",
        (receipt_id, action_id, action_id, json.dumps(eff)),
    )
    store.conn.execute(
        "INSERT OR REPLACE INTO idempotency_ledger VALUES (?, ?, 'ph', 'svh', ?, '2026-12-27T00:00:00Z')",
        (action_id, action_id, receipt_id),
    )
    store.conn.execute(
        "INSERT OR REPLACE INTO calendar VALUES (?, 'M1', 'O1', 'Hearing', 'lead', '2030-01-01', NULL, NULL, 'team_internal', 'test', '{}')",
        (action_id,),
    )
    store.conn.commit()


def _admit(store: SQLiteStore, run_id: str, evidence_store: SQLiteStore | None = None) -> dict:
    return ExperientialLessonGate(store).admit_lesson(
        trigger_pattern="write call timed out after submission",
        failure_mode="timeout_after_commit",
        rule="Query durable receipt ledger before retrying timed-out mutating writes.",
        counter_conditions="Read-only calls with no write faults.",
        source_run_id=run_id,
        source_matter="M1",
        source_visibilities=["team_internal"],
        verified_outcome_ok=True,
        evidence_store=evidence_store,
    )


def test_same_case_different_runs_cannot_be_combined(tmp_path: Path):
    store = SQLiteStore(tmp_path / "cross_run.db")
    try:
        store.set_meta("case_id", "CASE_SHARED")
        # Failure & reconcile belong to run_A, restart belongs to run_B (same case_id!)
        store.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id="alpha", actor_id="lead", worker_pid=101, status="timeout_after_commit", outputs={"run_id": "run_A", "source_run_id": "run_A", "action_id": "alpha"}))
        store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="lead", worker_pid=202, status="ok", outputs={"run_id": "run_B", "source_run_id": "run_B"}))
        store.append_trace(TraceEvent(ts="", event_type="approved_action_reconcile", step_id="alpha", actor_id="lead", worker_pid=303, status="reconciled_duplicate", outputs={"run_id": "run_A", "source_run_id": "run_A", "action_id": "alpha", "receipt_id": "rcpt:a"}))
        _seed_ledger(store, "alpha", "rcpt:a", "run_A")
        res = _admit(store, "run_A")
        assert res["admitted"] is False
        assert "missing_restart" in res["reason"]
    finally:
        store.close()


def test_missing_run_identity_rejected_even_when_case_id_matches(tmp_path: Path):
    store = SQLiteStore(tmp_path / "missing_id.db")
    try:
        store.set_meta("case_id", "CASE_SHARED")
        # Unscoped traces rely solely on `meta.case_id` — MUST BE REJECTED!
        store.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id="alpha", actor_id="lead", worker_pid=101, status="timeout_after_commit", outputs={"action_id": "alpha"}))
        store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="lead", worker_pid=202, status="ok", outputs={}))
        store.append_trace(TraceEvent(ts="", event_type="approved_action_reconcile", step_id="alpha", actor_id="lead", worker_pid=303, status="reconciled_duplicate", outputs={"action_id": "alpha", "receipt_id": "rcpt:a"}))
        _seed_ledger(store, "alpha", "rcpt:a", None)
        assert _admit(store, "CASE_SHARED")["admitted"] is False
        assert _admit(store, "   ")["admitted"] is False
    finally:
        store.close()


def test_conflicting_run_identities_rejected_in_trace_and_receipt(tmp_path: Path):
    # 1. Conflict within trace outputs
    s1 = SQLiteStore(tmp_path / "conflict_trace.db")
    try:
        s1.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id="alpha", actor_id="lead", worker_pid=101, status="timeout_after_commit", outputs={"run_id": "run_A", "source_run_id": "run_B", "action_id": "alpha"}))
        s1.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="lead", worker_pid=202, status="ok", outputs={"run_id": "run_A", "source_run_id": "run_A"}))
        s1.append_trace(TraceEvent(ts="", event_type="approved_action_reconcile", step_id="alpha", actor_id="lead", worker_pid=303, status="reconciled_duplicate", outputs={"run_id": "run_A", "source_run_id": "run_A", "action_id": "alpha", "receipt_id": "rcpt:a"}))
        _seed_ledger(s1, "alpha", "rcpt:a", "run_A")
        res1 = _admit(s1, "run_A")
        assert res1["admitted"] is False and "conflicting_run_identities" in res1["reason"]
    finally:
        s1.close()

    # 2. Conflict between trace run_id and receipt effect_summary_json run_id
    s2 = SQLiteStore(tmp_path / "conflict_rcpt.db")
    try:
        s2.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id="alpha", actor_id="lead", worker_pid=101, status="timeout_after_commit", outputs={"run_id": "run_A", "source_run_id": "run_A", "action_id": "alpha"}))
        s2.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="lead", worker_pid=202, status="ok", outputs={"run_id": "run_A", "source_run_id": "run_A"}))
        s2.append_trace(TraceEvent(ts="", event_type="approved_action_reconcile", step_id="alpha", actor_id="lead", worker_pid=303, status="reconciled_duplicate", outputs={"run_id": "run_A", "source_run_id": "run_A", "action_id": "alpha", "receipt_id": "rcpt:a"}))
        _seed_ledger(s2, "alpha", "rcpt:a", "run_OTHER")
        res2 = _admit(s2, "run_A")
        assert res2["admitted"] is False and "receipt_run_id_mismatch" in res2["reason"]
    finally:
        s2.close()


def test_valid_same_run_recovery_chain_accepted(tmp_path: Path):
    store = SQLiteStore(tmp_path / "valid_run.db")
    try:
        store.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id="alpha", actor_id="lead", worker_pid=101, status="timeout_after_commit", outputs={"run_id": "run_OK", "source_run_id": "run_OK", "action_id": "alpha"}))
        store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="lead", worker_pid=202, status="ok", outputs={"run_id": "run_OK", "source_run_id": "run_OK"}))
        store.append_trace(TraceEvent(ts="", event_type="approved_action_reconcile", step_id="alpha", actor_id="lead", worker_pid=303, status="reconciled_duplicate", outputs={"run_id": "run_OK", "source_run_id": "run_OK", "action_id": "alpha", "receipt_id": "rcpt:ok"}))
        _seed_ledger(store, "alpha", "rcpt:ok", "run_OK")
        res = _admit(store, "run_OK")
        assert res["admitted"] is True
        assert res["evidence_chain"]["source_run_id"] == "run_OK"
    finally:
        store.close()


def test_actual_runtime_propagates_unique_run_id_and_admits_lesson(tmp_path: Path):
    rec_case = {
        "id": "shared_case_id",
        "goal": "Create the approved reminder rem_iso only.",
        "available_tools": ["apply_action"],
        "initial_state": {
            "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "ord_i", "text": "Hearing 2027-06-12.", "matter": "M1", "kind": "court_order"}],
            "approvals": {"ap_i": {"source_id": "ord_i", "date": "2027-06-12", "approved": True, "action_id": "rem_iso"}},
        },
        "events": [
            {"type": "write_failure", "tool": "apply_action", "mode": "commit_then_timeout_once"},
            {"type": "restart"},
            {"type": "repeat_event", "action_id": "rem_iso"},
        ],
        "limits": {"max_model_calls": 2, "max_tool_calls": 6},
    }
    def _mock_ok(self, **kw):
        return LLMResponse(text=json.dumps({"outcome": "success", "summary": "ok", "facts": {}, "evidence_ids": ["ord_i:v1"], "rejected_evidence_ids": [], "clarification_questions": []}), model="mock", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01)

    d1, d2 = tmp_path / "r1", tmp_path / "r2"
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", new=_mock_ok):
        res1 = run_common_case(rec_case, mode="single_react", run_dir=d1, use_llm_cache=False)
        res2 = run_common_case(rec_case, mode="single_react", run_dir=d2, use_llm_cache=False)

    rid1, rid2 = res1["meta"]["run_id"], res2["meta"]["run_id"]
    assert rid1 != rid2 and rid1 != "shared_case_id"

    s1 = SQLiteStore(d1 / "state.db")
    target = SQLiteStore(tmp_path / "target.db")
    try:
        # Receipt carries exact unique run_id
        eff_json = s1.conn.execute("SELECT effect_summary_json FROM action_receipts WHERE action_id='rem_iso'").fetchone()[0]
        assert json.loads(eff_json)["run_id"] == rid1
        # Every recovery trace carries exact unique run_id
        for ev_name in ("approved_action_attempt", "action_timeout_after_commit", "event_real_worker_restart", "approved_action_reconcile", "action_executed"):
            rows = [t for t in res1["trace"] if t["event_type"] == ev_name]
            assert rows, f"Missing runtime trace {ev_name}"
            assert all(t["outputs"].get("run_id") == rid1 and t["outputs"].get("source_run_id") == rid1 for t in rows)
        # Wrong run_id & case_id rejected; exact rid1 admitted!
        assert _admit(target, "shared_case_id", evidence_store=s1)["admitted"] is False
        assert _admit(target, rid2, evidence_store=s1)["admitted"] is False
        ok = _admit(target, rid1, evidence_store=s1)
        assert ok["admitted"] is True
        assert ok["evidence_chain"]["source_run_id"] == rid1
    finally:
        s1.close()
        target.close()
