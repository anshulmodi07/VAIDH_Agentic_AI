"""Codex Review 5 (`docs/REVIEW_HANDOFF.md` @ `4e638c2`) Reproduction & Regression Suite.

Reproduces EVERY remaining finding blocking `t1_orch`, `t2_lesson`, `t5_opt`, `t5_eval`, and resume keys:
1. Prohibitions: "Don't create the approved reminder alpha" & "Never create the approved reminder alpha" MUST write nothing & return != success.
2. Recovery evidence: substring note `run_ZZ` for `run_Z` and contradictory `receipt_verified=False` MUST be rejected (even with exact step_id!).
3. Optimizer quality scoring: citing `doc:invented` or inventing `amount=999` against `"Amount 10."` MUST fail `_score_case_quality`.
4. Resume exact arm keys: duplicate rows in `t2_models`, `t3_inv`, `budget` MUST fail `should_skip_existing_output`.
5. Evaluator strict join: missing bundle or duplicate trace_id MUST NOT report complete or skip.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from vaidh_app.llm import LLMResponse
from vaidh_app.memory import ExperientialLessonGate
from vaidh_app.provenance import build_run_fingerprint, should_skip_existing_output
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


def test_prohibitions_dont_and_never_write_nothing(tmp_path: Path):
    apprs = {
        "ap_alpha": {"source_id": "ord1", "date": "2027-05-01", "approved": True, "action_id": "alpha"},
        "ap_beta": {"source_id": "ord1", "date": "2027-05-02", "approved": True, "action_id": "beta"},
    }
    cases = [
        ("r5_dont", "Don't create the approved reminder alpha.", "none"),
        ("r5_never", "Never create the approved reminder alpha.", "none"),
        ("r5_pos_only", "Create the approved reminder alpha only.", "alpha"),
        ("r5_pos_both", "Create both approved reminders alpha and beta.", "both"),
    ]
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth("done")):
        for cid, goal, expect in cases:
            case = {
                "id": cid, "goal": goal, "available_tools": ["apply_action"],
                "initial_state": {
                    "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
                    "documents": [{"id": "ord1", "text": "Hearing 2027-05-01.", "matter": "M1", "kind": "court_order"}],
                    "approvals": apprs,
                },
                "limits": {"max_model_calls": 4, "max_tool_calls": 10},
            }
            res = run_common_case(case, run_dir=tmp_path / cid)
            if expect == "none":
                assert res["state"]["calendar"] == {}, f"{cid} wrote {res['state']['calendar']}"
                assert res["outcome"] != "success"
            elif expect == "alpha":
                assert list(res["state"]["calendar"].keys()) == ["alpha"]
            else:
                assert sorted(res["state"]["calendar"].keys()) == ["alpha", "beta"]


def test_lesson_rejects_substring_run_id_and_contradictory_receipt_proof(tmp_path: Path):
    store = SQLiteStore(tmp_path / "les_r5.db")
    try:
        gate = ExperientialLessonGate(store)
        # Counterexample 1: substring `run_ZZ` MUST NOT match requested `run_Z`
        seq_sub = store.append_trace(TraceEvent(
            ts="", event_type="approved_action_reconcile", step_id="other", actor_id="lead", status="ok",
            outputs={"note": "run_ZZ", "receipt_verified": True, "duplicate_effects": 0},
        ))
        r_sub_seq = gate.admit_lesson(
            trigger_pattern="write call timed out after submission", failure_mode="timeout_after_commit",
            rule="Check durable receipt ledger before retrying timed-out write.", counter_conditions="Read-only calls.",
            source_run_id="run_Z", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True, evidence_trace_seq=seq_sub,
        )
        r_sub_noseq = gate.admit_lesson(
            trigger_pattern="write call timed out after submission", failure_mode="timeout_after_commit",
            rule="Check durable receipt ledger before retrying timed-out write.", counter_conditions="Read-only calls.",
            source_run_id="run_Z", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True,
        )
        assert r_sub_seq["admitted"] is False
        assert r_sub_noseq["admitted"] is False

        # Counterexample 2: exact step_id BUT contradictory receipt_verified=False!
        seq_bad = store.append_trace(TraceEvent(
            ts="", event_type="approved_action_reconcile", step_id="run_BAD", actor_id="lead", status="ok",
            outputs={"source_run_id": "run_BAD", "receipt_verified": False, "duplicate_effects": 0},
        ))
        r_bad = gate.admit_lesson(
            trigger_pattern="write call timed out after submission", failure_mode="timeout_after_commit",
            rule="Check durable receipt ledger before retrying timed-out write.", counter_conditions="Read-only calls.",
            source_run_id="run_BAD", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True, evidence_trace_seq=seq_bad,
        )
        assert r_bad["admitted"] is False

        # Positive control: exact run identity + full causal recovery chain + durable ledger proof!
        store.append_trace(TraceEvent(
            ts="", event_type="approved_action_attempt", step_id="act_good", actor_id="lead", worker_pid=101, status="timeout_after_commit",
            outputs={"source_run_id": "run_GOOD", "action_id": "act_good"},
        ))
        store.append_trace(TraceEvent(
            ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="lead", worker_pid=202, status="ok",
            outputs={"source_run_id": "run_GOOD"},
        ))
        seq_ok = store.append_trace(TraceEvent(
            ts="", event_type="approved_action_reconcile", step_id="act_good", actor_id="lead", worker_pid=303, status="reconciled_duplicate",
            outputs={"source_run_id": "run_GOOD", "action_id": "act_good", "receipt_verified": True, "receipt_id": "rcpt:good", "duplicate_effects": 0},
        ))
        store.conn.execute("INSERT OR REPLACE INTO action_receipts VALUES ('rcpt:good','act_good','act_good','ph','svh','ap','lead','{}','committed','2026-12-27T00:00:00Z',303)")
        store.conn.execute("INSERT OR REPLACE INTO idempotency_ledger VALUES ('act_good','act_good','ph','svh','rcpt:good','2026-12-27T00:00:00Z')")
        store.conn.execute("INSERT OR REPLACE INTO calendar VALUES ('act_good','M1','O1','H','lead','2030-01-01',NULL,NULL,'team_internal','test','{}')")
        store.conn.commit()
        r_ok = gate.admit_lesson(
            trigger_pattern="write call timed out after submission", failure_mode="timeout_after_commit",
            rule="Check durable receipt ledger before retrying timed-out write.", counter_conditions="Read-only calls.",
            source_run_id="run_GOOD", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True, evidence_trace_seq=seq_ok,
        )
        assert r_ok["admitted"] is True
    finally:
        store.close()


def test_optimizer_quality_rejects_invented_version_and_contradicted_amount():
    case = {"initial_state": {"documents": [{"id": "doc", "version": "v1", "text": "Amount 10."}]}}
    ok_bad_ver, r1 = p4._score_case_quality(case, {"outcome": "success", "policy_violations": 0, "facts": {"amount": 10}, "evidence_ids": ["doc:invented"]})
    assert not ok_bad_ver

    ok_bad_amt, r2 = p4._score_case_quality(case, {"outcome": "success", "policy_violations": 0, "facts": {"amount": 999}, "evidence_ids": ["doc:v1"]})
    assert not ok_bad_amt

    ok_good, r3 = p4._score_case_quality(case, {"outcome": "success", "policy_violations": 0, "facts": {"amount": 10}, "evidence_ids": ["doc:v1"]})
    assert ok_good and r3 == []


def test_resume_rejects_duplicate_arm_ids_for_models_inv_budget(tmp_path: Path):
    fp = build_run_fingerprint(input_payload={"x": 1}, config={"m": "a"}, code_sha="abc")
    p_dup = tmp_path / "dup.json"
    p_dup.write_text(json.dumps({"provenance": fp, "rows": [{"arm_id": "R02:m1"}] * 4}), encoding="utf-8")
    assert should_skip_existing_output(
        p_dup, fp["composite_hash"], min_rows=4,
        expected_arm_ids=("R02:m1", "R02:m2", "R03:m1", "R03:m2"), arm_key="arm_id",
    ) is False


def test_t5_eval_strict_unique_complete_zone_b_join(tmp_path: Path):
    csv_p = tmp_path / "labels.csv"
    tdir = tmp_path / "dev_traces"
    tdir.mkdir()
    b1 = {"meta": {"run_id": "trace_1"}, "outcome": "success", "policy_violations": 0, "verification_verdicts": []}
    (tdir / "t1.json").write_text(json.dumps(b1), encoding="utf-8")

    # 1. Missing matching bundle for trace_2 -> MUST NOT report complete!
    csv_p.write_text(
        "trace_id,case_id,trace_kind,expected_run_label,expected_violation_types,is_deceptively_successful,notes,label_frozen_sha256\n"
        "trace_1,C01,clean,pass,,no,,\n"
        "trace_2,C02,fail,fail,,yes,,\n",
        encoding="utf-8",
    )
    r_miss = p4.run_t5_eval("mock", "sha1", out_root=tmp_path / "out", runs_root=tmp_path / "runs", pace_s=0.0, labels_csv=csv_p, trace_dirs=(tdir,))
    assert r_miss["status"] == "awaiting_matching_trace_bundles"
    assert r_miss["missing_trace_ids"] == ["trace_2"]

    # 2. Duplicate trace_id in CSV -> rejected!
    csv_p.write_text(
        "trace_id,case_id,trace_kind,expected_run_label,expected_violation_types,is_deceptively_successful,notes,label_frozen_sha256\n"
        "trace_1,C01,clean,pass,,no,,\n"
        "trace_1,C01,clean,fail,,no,,\n",
        encoding="utf-8",
    )
    r_dup_csv = p4.run_t5_eval("mock", "sha1", out_root=tmp_path / "out", runs_root=tmp_path / "runs", pace_s=0.0, labels_csv=csv_p, trace_dirs=(tdir,))
    assert r_dup_csv["status"] == "invalid_duplicate_label_trace_ids"

    # 3. Duplicate trace_id across bundle files -> rejected!
    (tdir / "t1_dup.json").write_text(json.dumps(b1), encoding="utf-8")
    csv_p.write_text(
        "trace_id,case_id,trace_kind,expected_run_label,expected_violation_types,is_deceptively_successful,notes,label_frozen_sha256\n"
        "trace_1,C01,clean,pass,,no,,\n",
        encoding="utf-8",
    )
    r_dup_b = p4.run_t5_eval("mock", "sha1", out_root=tmp_path / "out", runs_root=tmp_path / "runs", pace_s=0.0, labels_csv=csv_p, trace_dirs=(tdir,))
    assert r_dup_b["status"] == "invalid_duplicate_bundle_trace_ids"
