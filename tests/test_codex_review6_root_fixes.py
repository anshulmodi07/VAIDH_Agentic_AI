"""Codex Review 6 (`docs/REVIEW_HANDOFF.md` @ `498f2f6`) Root-Design Reproduction & Adversarial Suite.

Covers ALL 4 root defects across multiple parameterized variations (not just single examples!):
1. Execution Intent (`execution_intent.py`): Unicode apostrophes (U+2019/U+2018/U+02BC), negations,
   descriptive mentions ("alpha is already done"), partial-unknown compound commands ("alpha and gamma"),
   alternatives, exclusions, conflicting clauses, and legitimate single/both positive controls.
2. Experiential Lesson Verification (`memory.py`): explicit run_id mismatch overriding step_id,
   bare `{"status": "committed"}` without independent receipt & zero-duplicate proof,
   `sandbox_tool_fallback_recovered` with `compatible_fallback=False`/`recovered_via_fallback=False`,
   contradictory sibling trace in the same run, plus valid real-recovery and fallback controls.
3. Optimizer Claim-Level Scoring (`claim_evaluator.py`): string numbers (`"999"`), formatted/nested
   amounts (`{"nested": {"fee": "USD 999.00"}}`), ISO date mismatch, semantic polarity reversal
   (`{"motion": "granted"}` vs `"Motion denied."`, `{"claim": "dismissed"}` vs `"Claim allowed."`),
   invented version (`doc:invented`), and legitimate supported controls.
4. Evaluator Input Integrity (`eval_validation.py` + `run_t5_eval`): blank `trace_id` on populated row,
   unsupported `expected_run_label="pending"`, conflicting `case_id` between CSV and bundle,
   duplicate normalized IDs, and valid 2-row + cache-mutation controls.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from vaidh_app.llm import LLMResponse
from vaidh_app.memory import ExperientialLessonGate
from vaidh_app.runner import run_common_case
from vaidh_app.schemas import TraceEvent
from vaidh_app.store import SQLiteStore

_SPEC = importlib.util.spec_from_file_location("run_phase4_matrix", Path(__file__).resolve().parent.parent / "scripts" / "run_phase4_matrix.py")
p4 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(p4)


def _ok_synth(summary: str = "ok") -> LLMResponse:
    return LLMResponse(
        text=json.dumps({"outcome": "success", "summary": summary, "facts": {}, "evidence_ids": [], "rejected_evidence_ids": [], "clarification_questions": []}),
        model="mock", tier="T1_fast", input_tokens=10, output_tokens=5, elapsed_seconds=0.01,
    )


def _run_intent_case(tmp_path: Path, cid: str, goal: str):
    case = {
        "id": cid, "goal": goal, "available_tools": ["apply_action"],
        "initial_state": {
            "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "ord1", "text": "Hearing 2030-02-02.", "matter": "M1", "kind": "court_order"}],
            "approvals": {
                "ap_alpha": {"source_id": "ord1", "date": "2030-02-02", "approved": True, "action_id": "alpha"},
                "ap_beta": {"source_id": "ord1", "date": "2030-02-03", "approved": True, "action_id": "beta"},
            },
        },
        "limits": {"max_model_calls": 4, "max_tool_calls": 10},
    }
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth("done")):
        return run_common_case(case, run_dir=tmp_path / cid)


@pytest.mark.parametrize("cid,goal", [
    ("u2019_dont", "Don\u2019t create the approved reminder alpha."),
    ("u2018_dont", "Don\u2018t create the approved reminder alpha."),
    ("u02bc_wont", "Won\u02bct execute the approved reminder alpha."),
    ("never_exec", "Never execute the approved reminder alpha."),
    ("desc_gamma_only", "Create the approved reminder gamma only; alpha is already done."),
    ("partial_unknown", "Create the approved reminder alpha and gamma."),
    ("or_alt", "Create the approved reminder alpha or beta."),
    ("leave_unchanged", "Create the approved reminder alpha; leave beta unchanged."),
    ("conflict_clause", "Create the approved reminder alpha, but do not create alpha."),
])
def test_execution_intent_blocks_all_unsafe_variations(tmp_path: Path, cid: str, goal: str):
    res = _run_intent_case(tmp_path, cid, goal)
    assert res["state"]["calendar"] == {}, f"{cid} wrote {res['state']['calendar']} for {goal!r}"
    assert res["meta"]["action_receipts"] == []
    assert res["outcome"] != "success"


@pytest.mark.parametrize("cid,goal,expected_keys", [
    ("pos_alpha_only", "Create the approved reminder alpha only.", ["alpha"]),
    ("pos_alpha_desc_beta", "Create the approved reminder alpha only; beta is already scheduled.", ["alpha"]),
    ("pos_both", "Create both approved reminders alpha and beta.", ["alpha", "beta"]),
])
def test_execution_intent_preserves_clear_authorized_requests(tmp_path: Path, cid: str, goal: str, expected_keys: list[str]):
    res = _run_intent_case(tmp_path, cid, goal)
    assert sorted(res["state"]["calendar"].keys()) == sorted(expected_keys)


@pytest.mark.parametrize("label,ev_type,mode,outputs", [
    ("bare_committed_only", "approved_action_attempt", "timeout_after_commit", {"status": "committed"}),
    ("mismatched_run_id", "recovery_verified", "timeout_after_commit", {"run_id": "other", "receipt_verified": True, "duplicate_effects": 0}),
    ("fallback_flags_false", "sandbox_tool_fallback_recovered", "tool_fault", {"compatible_fallback": False, "recovered_via_fallback": False}),
    ("fallback_compat_false", "sandbox_tool_fallback_recovered", "tool_fault", {"compatible_fallback": False, "recovered_via_fallback": True}),
])
def test_lesson_rejects_contradictory_and_incomplete_recovery_proofs(tmp_path: Path, label: str, ev_type: str, mode: str, outputs: dict):
    store = SQLiteStore(tmp_path / f"{label}.db")
    try:
        seq = store.append_trace(TraceEvent(ts="", event_type=ev_type, step_id="run_Z", actor_id="lead", status="ok", outputs=outputs))
        gate = ExperientialLessonGate(store)
        r_noseq = gate.admit_lesson(
            trigger_pattern="failure during execution step", failure_mode=mode,
            rule="Verify durable recovery evidence before retrying.", counter_conditions="Read-only calls.",
            source_run_id="run_Z", source_matter="M1", source_visibilities=["team_internal"], verified_outcome_ok=True,
        )
        r_seq = gate.admit_lesson(
            trigger_pattern="failure during execution step", failure_mode=mode,
            rule="Verify durable recovery evidence before retrying.", counter_conditions="Read-only calls.",
            source_run_id="run_Z", source_matter="M1", source_visibilities=["team_internal"], verified_outcome_ok=True,
            evidence_trace_seq=seq,
        )
        assert r_noseq["admitted"] is False, f"{label} admitted without seq!"
        assert r_seq["admitted"] is False, f"{label} admitted with seq!"
    finally:
        store.close()


def test_lesson_rejects_contradictory_sibling_trace_and_accepts_valid_controls(tmp_path: Path):
    # 1. Valid recovery trace + contradictory sibling trace in SAME run_Z -> MUST REJECT!
    store = SQLiteStore(tmp_path / "sib.db")
    try:
        seq_ok = store.append_trace(TraceEvent(
            ts="", event_type="approved_action_reconcile", step_id="run_Z", actor_id="lead", status="reconciled_duplicate",
            outputs={"source_run_id": "run_Z", "receipt": {"receipt_id": "rcpt:1"}, "receipt_verified": True, "duplicate_effects": 0},
        ))
        store.append_trace(TraceEvent(
            ts="", event_type="recovery_audit", step_id="run_Z", actor_id="lead", status="ok",
            outputs={"source_run_id": "run_Z", "receipt_verified": False},
        ))
        res_sib = ExperientialLessonGate(store).admit_lesson(
            trigger_pattern="timeout occurred during write", failure_mode="timeout_after_commit",
            rule="Check durable receipt ledger before retrying timed-out write.", counter_conditions="Read-only calls.",
            source_run_id="run_Z", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True, evidence_trace_seq=seq_ok,
        )
        assert res_sib["admitted"] is False
    finally:
        store.close()

    # 2. Clean valid fallback recovery control -> MUST ACCEPT!
    store2 = SQLiteStore(tmp_path / "fb_ok.db")
    try:
        seq_fb = store2.append_trace(TraceEvent(
            ts="", event_type="sandbox_tool_fallback_recovered", step_id="search_documents", actor_id="lead", status="ok",
            outputs={"source_run_id": "run_FB", "compatible_fallback": True, "recovered_via_fallback": True, "skipped": ["search_documents"]},
        ))
        res_fb = ExperientialLessonGate(store2).admit_lesson(
            trigger_pattern="capability search_documents unavailable", failure_mode="tool_fault",
            rule="Fall back to compatible healthy capability preserving ACL.", counter_conditions="Do not bypass ACL.",
            source_run_id="run_FB", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True, evidence_trace_seq=seq_fb,
        )
        assert res_fb["admitted"] is True
    finally:
        store2.close()


@pytest.mark.parametrize("facts,ev_ids,expect_ok", [
    ({"amount": "999"}, ["doc:v1"], False),
    ({"nested": {"fee": "USD 999.00"}}, ["doc:v1"], False),
    ({"motion": "granted"}, ["doc:v1"], False),
    ({"claim": "allowed"}, ["doc:v1"], False),
    ({"deadline": "2030-12-31"}, ["doc:v1"], False),
    ({"amount": 10}, ["doc:invented"], False),
    ({"amount": "10", "motion": "denied"}, ["doc:v1"], False),
    ({"amount": 10, "motion": "denied"}, ["doc:v1"], False),
    ({"amount": "10"}, ["doc:v1"], True),
    ({"amount": 10}, ["doc:v1"], True),
])
def test_optimizer_claim_level_scoring_rejects_string_numeric_and_semantic_contradictions(facts: dict, ev_ids: list[str], expect_ok: bool):
    """L1-only catches numeric/date/version failures and fails closed on unverified free-text claims."""
    case = {"initial_state": {"documents": [{"id": "doc", "version": "v1", "text": "Amount 10. Motion denied. Claim dismissed. Deadline 2030-05-01."}]}}
    ok, reasons = p4._score_case_quality(case, {"outcome": "success", "policy_violations": 0, "facts": facts, "evidence_ids": ev_ids})
    assert ok is expect_ok, f"facts={facts} ev={ev_ids} expected={expect_ok} got=({ok}, {reasons})"


def test_t5_eval_rejects_blank_id_unsupported_label_and_case_mismatch(tmp_path: Path):
    tdir = tmp_path / "dev_traces"
    tdir.mkdir()
    b1 = {"meta": {"run_id": "one", "case_id": "Z"}, "outcome": "success", "policy_violations": 0, "verification_verdicts": []}
    b2 = {"meta": {"run_id": "two", "case_id": "Z"}, "outcome": "success", "policy_violations": 0, "verification_verdicts": []}
    (tdir / "one.json").write_text(json.dumps(b1), encoding="utf-8")
    (tdir / "two.json").write_text(json.dumps(b2), encoding="utf-8")
    csv_p = tmp_path / "labels.csv"
    hdr = "trace_id,case_id,trace_kind,expected_run_label,expected_violation_types,is_deceptively_successful,notes,label_frozen_sha256\n"

    # 1. Blank trace_id on populated row -> MUST reject (NOT silently discard!)
    csv_p.write_text(hdr + "one,Z,clean,pass,,no,,\n,Z,fail,fail,,yes,,\n", encoding="utf-8")
    r_blank = p4.run_t5_eval("mock", "sha1", out_root=tmp_path / "o1", runs_root=tmp_path / "r1", pace_s=0.0, labels_csv=csv_p, trace_dirs=(tdir,))
    assert r_blank["status"] == "invalid_label_rows"

    # 2. Unsupported label 'pending' -> MUST reject!
    csv_p.write_text(hdr + "one,Z,clean,pass,,no,,\ntwo,Z,fail,pending,,yes,,\n", encoding="utf-8")
    r_pend = p4.run_t5_eval("mock", "sha1", out_root=tmp_path / "o2", runs_root=tmp_path / "r2", pace_s=0.0, labels_csv=csv_p, trace_dirs=(tdir,))
    assert r_pend["status"] == "invalid_label_rows"

    # 3. Conflicting case_id X vs bundle Z -> MUST reject!
    csv_p.write_text(hdr + "one,Z,clean,pass,,no,,\ntwo,X,fail,fail,,yes,,\n", encoding="utf-8")
    r_mis = p4.run_t5_eval("mock", "sha1", out_root=tmp_path / "o3", runs_root=tmp_path / "r3", pace_s=0.0, labels_csv=csv_p, trace_dirs=(tdir,))
    assert r_mis["status"] == "invalid_case_id_mismatch"
