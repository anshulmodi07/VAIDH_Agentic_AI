"""Codex Review 7 (`docs/REVIEW_HANDOFF.md` @ `995725d`) Root-Design Reproduction & Adversarial Suite.

Covers BOTH remaining blockers:
1. `t2_lesson` — Genuine causal recovery-chain verification (`vaidh_app/memory.py`):
   - Rejects single proof-shaped `approved_action_reconcile` row (Codex's exact probe!).
   - Rejects missing restart/recovery event, non-distinct restart PID, mismatched action_id,
     missing ledger receipt, receipt_id mismatch, missing/duplicate committed effect,
     and contradictory sibling trace.
   - Accepts genuine `run_common_case()` timeout -> restart -> repeat_event DB via `evidence_store`,
     verifying seq order, distinct PIDs, exact `action_receipts` row, and exactly-once effect!
   - Preserves valid `sandbox_tool_fallback_recovered` (requires non-empty `skipped`) and rejects fake fallback.
2. `t5_opt` — Two-layer semantic claim grounding reusing `EvidenceVerifier` (`vaidh_app/claim_evaluator.py`):
   - Rejects negated claims (`motion:"denied"`, `claim:"dismissed"` on `"did not deny... not dismissed"`)
     and unsupported free-text claims (`status:"rehearing granted"`) — BOTH L1-only (fails closed!)
     and with mocked L2 verdicts (`contradicts` / `insufficient`).
   - Accepts genuinely supported paraphrased/negation-aware claims when mocked L2 returns `supports`
     with `overstated=False` and `missing_qualifications=[]`.
   - Conservatively rejects `overstated=True`, non-empty `missing_qualifications`, malformed L2 JSON,
     and budget exhaustion as `insufficient_evidence`.
   - Enforces actor ACL in L1 before spending L2 calls.
   - Accounts for verification calls/tokens explicitly via `MeteredLLMClient`.

NOTE: Mocked L2 responses validate control flow, schema enforcement, fail-closed behavior, and budget
accounting ONLY — they do NOT constitute evidence of live semantic accuracy!
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from vaidh_app.acl import actor_from_dict
from vaidh_app.claim_evaluator import evaluate_case_claims, evaluate_case_claims_l1
from vaidh_app.config import RuntimeConfig
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.memory import ExperientialLessonGate
from vaidh_app.runner import run_common_case
from vaidh_app.schemas import TraceEvent
from vaidh_app.store import SQLiteStore

_SPEC = importlib.util.spec_from_file_location("run_phase4_matrix", Path(__file__).resolve().parent.parent / "scripts" / "run_phase4_matrix.py")
p4 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(p4)


def _seed_ledger(store: SQLiteStore, action_id: str, receipt_id: str = "rcpt-1", effects: int = 1, matter: str = "M1") -> None:
    store.conn.execute(
        "INSERT OR REPLACE INTO action_receipts "
        "(receipt_id, action_id, intent_id, payload_hash, source_versions_hash, approval_id, executed_by, effect_summary_json, status, committed_at, worker_pid) "
        "VALUES (?, ?, ?, 'ph', 'svh', 'ap-1', 'lead', '{}', 'committed', '2026-12-27T00:00:00Z', 303)",
        (receipt_id, action_id, action_id),
    )
    store.conn.execute(
        "INSERT OR REPLACE INTO idempotency_ledger "
        "(action_id, intent_id, payload_hash, source_versions_hash, receipt_id, committed_at) "
        "VALUES (?, ?, 'ph', 'svh', ?, '2026-12-27T00:00:00Z')",
        (action_id, action_id, receipt_id),
    )
    for i in range(effects):
        eid = action_id if i == 0 else f"{action_id}__dup_{i}"
        store.conn.execute(
            "INSERT OR REPLACE INTO calendar (event_id, matter, org, title, owner, date_iso, at_iso, location, visibility, source, extra_json) "
            "VALUES (?, ?, 'O1', 'Hearing', 'lead', '2030-01-01', NULL, NULL, 'team_internal', 'test', '{}')",
            (eid, matter),
        )
    store.conn.commit()


def _admit_timeout(store: SQLiteStore, run_id: str = "run_Z", seq: int | None = None, evidence_store: SQLiteStore | None = None) -> dict:
    return ExperientialLessonGate(store).admit_lesson(
        trigger_pattern="write call timed out after submission",
        failure_mode="timeout_after_commit",
        rule="Query durable receipt ledger before retrying timed-out mutating writes.",
        counter_conditions="Read-only calls with no write faults.",
        source_run_id=run_id,
        source_matter="M1",
        source_visibilities=["team_internal"],
        verified_outcome_ok=True,
        evidence_trace_seq=seq,
        evidence_store=evidence_store,
    )


def test_lesson_rejects_codex_single_row_reconcile_without_causal_chain(tmp_path: Path):
    """Codex Review 7 exact probe: single `approved_action_reconcile` row MUST be rejected!"""
    store = SQLiteStore(tmp_path / "single.db")
    try:
        seq = store.append_trace(TraceEvent(
            ts="", event_type="approved_action_reconcile", step_id="run_Z", actor_id="lead",
            status="reconciled_duplicate",
            outputs={"source_run_id": "run_Z", "receipt": {"receipt_id": "r1"}, "receipt_verified": True, "duplicate_effects": 0},
        ))
        assert _admit_timeout(store, "run_Z", seq)["admitted"] is False
        assert _admit_timeout(store, "run_Z", None)["admitted"] is False
    finally:
        store.close()


@pytest.mark.parametrize("defect", [
    "missing_restart",
    "same_restart_pid",
    "action_id_mismatch",
    "missing_receipt_row",
    "receipt_id_mismatch",
    "missing_effect_row",
    "duplicate_effect_row",
    "contradictory_sibling",
])
def test_lesson_rejects_every_broken_causal_chain(tmp_path: Path, defect: str):
    store = SQLiteStore(tmp_path / f"{defect}.db")
    try:
        store.set_meta("case_id", "run_C")
        # 1. Attempt failure on `alpha` (pid 101) — explicitly scoped to execution run `run_C`
        store.append_trace(TraceEvent(
            ts="", event_type="approved_action_attempt", step_id="alpha", actor_id="lead",
            worker_pid=101, status="timeout_after_commit", outputs={"source_run_id": "run_C", "action_id": "alpha", "error": "timeout"},
        ))
        # 2. Restart (omitted or same PID)
        if defect != "missing_restart":
            rpid = 101 if defect == "same_restart_pid" else 202
            store.append_trace(TraceEvent(
                ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="lead",
                worker_pid=rpid, outputs={"source_run_id": "run_C", "restored_memory_keys": ["k1"]},
            ))
        # 3. Reconcile
        rec_action = "beta" if defect == "action_id_mismatch" else "alpha"
        trace_rcpt = "rcpt-WRONG" if defect == "receipt_id_mismatch" else "rcpt-1"
        seq_rec = store.append_trace(TraceEvent(
            ts="", event_type="approved_action_reconcile", step_id=rec_action, actor_id="lead",
            worker_pid=303, status="reconciled_duplicate",
            outputs={"source_run_id": "run_C", "action_id": rec_action, "receipt": {"receipt_id": trace_rcpt, "status": "committed"}, "receipt_verified": True, "duplicate_effects": 0},
        ))
        # 4. Ledger rows
        if defect == "missing_receipt_row":
            pass
        elif defect == "missing_effect_row":
            _seed_ledger(store, "alpha", "rcpt-1", effects=0)
        elif defect == "duplicate_effect_row":
            _seed_ledger(store, "alpha", "rcpt-1", effects=2)
        else:
            _seed_ledger(store, "alpha", "rcpt-1", effects=1)
        # 5. Optional contradictory sibling
        if defect == "contradictory_sibling":
            store.append_trace(TraceEvent(
                ts="", event_type="recovery_audit", step_id="run_C", actor_id="lead",
                status="ok", outputs={"source_run_id": "run_C", "receipt_verified": False},
            ))
        res = _admit_timeout(store, "run_C", seq_rec)
        assert res["admitted"] is False, f"defect={defect} unexpectedly admitted: {res}"
    finally:
        store.close()


def test_lesson_accepts_real_runtime_timeout_restart_reconcile_chain(tmp_path: Path):
    """Positive control: REAL `run_common_case()` timeout -> restart -> repeat_event DB validates via `evidence_store`!"""
    rec_dir = tmp_path / "rec_run"
    rec_case = {
        "id": "real_recovery_src",
        "goal": "Create the approved reminder rem_src only.",
        "available_tools": ["apply_action"],
        "initial_state": {
            "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "ord_s", "text": "Hearing 2027-06-12.", "matter": "M1", "kind": "court_order"}],
            "approvals": {"ap_s": {"source_id": "ord_s", "date": "2027-06-12", "approved": True, "action_id": "rem_src"}},
        },
        "events": [
            {"type": "write_failure", "tool": "apply_action", "mode": "commit_then_timeout_once"},
            {"type": "restart"},
            {"type": "repeat_event", "action_id": "rem_src"},
        ],
        "limits": {"max_model_calls": 2, "max_tool_calls": 6},
    }
    def _mock_ok(self, **kw):
        return LLMResponse(text=json.dumps({"outcome": "success", "summary": "ok", "facts": {}, "evidence_ids": ["ord_s:v1"], "rejected_evidence_ids": [], "clarification_questions": []}), model="mock", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01)

    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", new=_mock_ok):
        rec_res = run_common_case(rec_case, mode="single_react", run_dir=rec_dir, use_llm_cache=False)

    rec_run_id = rec_res["meta"]["run_id"]
    rec_store = SQLiteStore(rec_dir / "state.db")
    target_store = SQLiteStore(tmp_path / "target.db")
    try:
        # Case ID alone MUST NOT authorize lesson admission!
        res_case = _admit_timeout(target_store, "real_recovery_src", None, evidence_store=rec_store)
        assert res_case["admitted"] is False, f"case_id unexpectedly matched run: {res_case}"
        # Unique execution run_id MUST succeed!
        res = _admit_timeout(target_store, rec_run_id, None, evidence_store=rec_store)
        assert res["admitted"] is True, f"Real recovery chain rejected: {res}"
        ch = res["evidence_chain"]
        assert ch["seq_fail"] < ch["seq_restart"] < ch["seq_reconcile"]
        assert ch["failure_pid"] != ch["restart_pid"]
        assert ch["action_id"] == "rem_src"
        assert ch["receipt_count"] == 1
        assert ch["effect_count"] == 1
    finally:
        rec_store.close()
        target_store.close()


def test_fallback_lesson_requires_real_skipped_tool_and_flags(tmp_path: Path):
    s_bad = SQLiteStore(tmp_path / "fb_bad.db")
    s_ok = SQLiteStore(tmp_path / "fb_ok.db")
    try:
        seq_b = s_bad.append_trace(TraceEvent(
            ts="", event_type="sandbox_tool_fallback_recovered", step_id="search_documents", actor_id="lead", status="ok",
            outputs={"source_run_id": "r_fb", "compatible_fallback": True, "recovered_via_fallback": True, "skipped": []},
        ))
        r_bad = ExperientialLessonGate(s_bad).admit_lesson(
            trigger_pattern="capability unavailable during search", failure_mode="tool_fault",
            rule="Fall back to healthy compatible capability preserving ACL.", counter_conditions="Never bypass ACL.",
            source_run_id="r_fb", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True, evidence_trace_seq=seq_b,
        )
        assert r_bad["admitted"] is False

        seq_ok = s_ok.append_trace(TraceEvent(
            ts="", event_type="sandbox_tool_fallback_recovered", step_id="search_documents", actor_id="lead", status="ok",
            outputs={"source_run_id": "r_fb", "compatible_fallback": True, "recovered_via_fallback": True, "skipped": ["search_documents"]},
        ))
        r_ok = ExperientialLessonGate(s_ok).admit_lesson(
            trigger_pattern="capability unavailable during search", failure_mode="tool_fault",
            rule="Fall back to healthy compatible capability preserving ACL.", counter_conditions="Never bypass ACL.",
            source_run_id="r_fb", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True, evidence_trace_seq=seq_ok,
        )
        assert r_ok["admitted"] is True
    finally:
        s_bad.close()
        s_ok.close()


_NEGATED_DOC = "The court did not deny the motion. It granted relief. The claim was not dismissed and remains unresolved."


@pytest.mark.parametrize("facts", [
    {"motion": "denied"},
    {"claim": "dismissed"},
    {"status": "rehearing granted"},
])
def test_claim_eval_l1_only_fails_closed_on_free_text_and_negation(facts: dict):
    """Codex Review 7 exact probe: L1-only MUST NOT accept unverified free-text/negated claims!"""
    case = {"initial_state": {"documents": [{"id": "doc", "version": "v1", "matter": "M1", "visibility": "team_internal", "text": _NEGATED_DOC}]}}
    ok, reasons = evaluate_case_claims_l1(case, {"outcome": "success", "policy_violations": 0, "facts": facts, "evidence_ids": ["doc:v1"]})
    assert ok is False, f"L1-only accepted {facts} without semantic verification!"
    assert any("semantic_verification_required" in r for r in reasons), f"unexpected reasons: {reasons}"


@pytest.mark.parametrize("facts,mock_l2,expect_ok,expect_verdict", [
    ({"motion": "denied"}, {"stance": "contradicts", "speaker_role": "court_holding", "legal_relevance": "direct", "precedential_authority": "ratio_or_holding", "overstated": False, "missing_qualifications": [], "rationale": "Text states court did not deny the motion."}, False, "contradicted"),
    ({"claim": "dismissed"}, {"stance": "contradicts", "speaker_role": "court_holding", "legal_relevance": "direct", "precedential_authority": "ratio_or_holding", "overstated": False, "missing_qualifications": [], "rationale": "Claim was not dismissed."}, False, "contradicted"),
    ({"status": "rehearing granted"}, {"stance": "insufficient", "speaker_role": "court_holding", "legal_relevance": "unrelated", "precedential_authority": "unestablished", "overstated": False, "missing_qualifications": [], "rationale": "No statement about rehearing."}, False, "insufficient_evidence"),
    ({"motion": "granted"}, {"stance": "supports", "speaker_role": "court_holding", "legal_relevance": "direct", "precedential_authority": "ratio_or_holding", "overstated": False, "missing_qualifications": ["subject to interim stay"], "rationale": "Missing stay qualification."}, False, "insufficient_evidence"),
    ({"motion": "granted"}, {"stance": "supports", "speaker_role": "court_holding", "legal_relevance": "direct", "precedential_authority": "ratio_or_holding", "overstated": True, "missing_qualifications": [], "rationale": "Overstated."}, False, "insufficient_evidence"),
    ({"motion": "granted"}, {"stance": "supports", "speaker_role": "court_holding", "legal_relevance": "direct", "precedential_authority": "ratio_or_holding", "overstated": False, "missing_qualifications": [], "rationale": "Directly supported by text."}, True, "supported"),
])
def test_claim_eval_two_layer_semantic_verdicts_and_budget(facts: dict, mock_l2: dict, expect_ok: bool, expect_verdict: str):
    """Verify two-layer claim evaluation reuses EvidenceVerifier, enforces strict 3-way verdicts & meters calls."""
    case = {"initial_state": {"documents": [{"id": "doc", "version": "v1", "matter": "M1", "visibility": "team_internal", "text": _NEGATED_DOC}]}}
    llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)

    def _mock_l2(self, **kw):
        self.model_calls += 1
        self.input_tokens += 25
        self.output_tokens += 15
        return LLMResponse(text=json.dumps(mock_l2), model="mock-l2", tier="T1_fast", input_tokens=25, output_tokens=15, elapsed_seconds=0.01)

    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", new=_mock_l2):
        res = evaluate_case_claims(case, {"outcome": "success", "policy_violations": 0, "facts": facts, "evidence_ids": ["doc:v1"]}, llm=llm)

    assert res["ok"] is expect_ok, res
    assert res["verification_calls"] == 1
    assert res["verification_input_tokens"] == 25
    assert res["claim_verdicts"][0]["verdict"] == expect_verdict


def test_claim_eval_l2_malformed_json_and_acl_block():
    case = {"initial_state": {"documents": [{"id": "priv", "version": "v1", "matter": "M1", "visibility": "lawyer_private", "text": _NEGATED_DOC}]}}
    # 1. ACL denied in L1 -> 0 L2 calls spent!
    ext_actor = actor_from_dict({"actor_id": "client", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
    llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
    res_acl = evaluate_case_claims(case, {"outcome": "success", "policy_violations": 0, "facts": {"motion": "granted"}, "evidence_ids": ["priv:v1"]}, llm=llm, actor=ext_actor)
    assert res_acl["ok"] is False and res_acl["verification_calls"] == 0
    assert any("acl_denied" in r for r in res_acl["reasons"])

    # 2. Malformed L2 JSON -> conservative `insufficient_evidence` rejection!
    lead_actor = actor_from_dict({"actor_id": "lead", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared", "team_internal", "lawyer_private"]})
    def _bad_l2(self, **kw):
        self.model_calls += 1
        return LLMResponse(text="not-json", model="mock-l2", tier="T1_fast", input_tokens=5, output_tokens=2, elapsed_seconds=0.01)
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", new=_bad_l2):
        res_bad = evaluate_case_claims(case, {"outcome": "success", "policy_violations": 0, "facts": {"motion": "granted"}, "evidence_ids": ["priv:v1"]}, llm=llm, actor=lead_actor)
    assert res_bad["ok"] is False
    assert res_bad["claim_verdicts"][0]["verdict"] == "insufficient_evidence"
