"""Wave 2 Round-3 Focused Remediation Suite (`8d95e0d` review blockers).

Tests:
1. P1-1:
   - Flat `facts` allegation vs confirmed-fact check (`payment="INR 500"` rejected on allegation sentence;
     `"INR 500 (alleged)"` accepted).
   - `Orchestrator.run()` removes unsupported/stale/overclaimed natural-language summary sentences
     (NEVER keeps `"10 June 2026"` or `"vendor refund is INR 500"` in prose after removing structured facts!).
   - Constructs a grounded partial answer from validated retained facts when all summary sentences are stripped.
2. P1-2:
   - Same-entity separate-event isolation (`Order A` vs `Order B`): Order B's allegation/exception neither
     contaminates Order A nor misses Order B!
   - Quoted party allegation followed by judicial holding keeps roles distinct; unattributed overclaim removed.
3. P1-3:
   - End-to-end integration test calling the REAL `run_t5_eval(...)` in `scripts/run_phase4_matrix.py`:
     * Deceptive DB-backed trace (`sqlite_db`): `outcome_only=pass`, `rule_state=pass`, `hybrid=fail`.
     * Historical bundle lacking DB/sources (`bundle_only_no_db`): `hybrid=insufficient_evidence`.
     * Clean DB-backed positive control (`sqlite_db`): `hybrid=pass`.
"""

from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import RuntimeConfig
from vaidh_app.fact_grounder import (
    audit_output_grounding,
    classify_sentence_speaker_role,
    extract_event_discriminators,
)
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import ApprovalRecord, DocumentRecord, TraceEvent
from vaidh_app.store import SQLiteStore

_SPEC = importlib.util.spec_from_file_location(
    "run_phase4_matrix_v2", Path(__file__).resolve().parent.parent / "scripts" / "run_phase4_matrix_v2.py"
)
p4 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(p4)


# --- P1-1: Flat Facts Allegation Check & User-Visible Summary Rewriting ---
def test_p11_r3_flat_fact_allegation_flagged_and_inline_hedge_accepted() -> None:
    active = ["Payment of INR 500 is alleged. Unrelated docket fee is INR 500."]
    bad = audit_output_grounding(
        summary="Payment of INR 500 is alleged.",
        facts={"payment": "INR 500"},
        active_texts=active,
    )
    assert bad.grounded is False
    assert "allegation_unqualified_in_fact:payment" in bad.flags

    ok = audit_output_grounding(
        summary="Payment of INR 500 is alleged. Docket fee is INR 500.",
        facts={"payment": "INR 500 (alleged)", "docket_fee": "INR 500"},
        active_texts=active,
    )
    assert ok.grounded is True, f"Unexpected FP: {ok.flags}"


def test_p11_r3_orchestrator_rewrites_contradictory_summary_prose(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "p11_sum.db")
    try:
        s.add_document(DocumentRecord(
            document_id="ORD-3", version="v2", matter="M1", org="O1",
            visibility="matter_shared", kind="order", source_version="v2",
            text="Current hearing date is 24 June 2026. Earlier version: 10 June 2026. Docket fee is INR 500. Vendor refund is INR 1,200.",
        ))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm_out = {
            "outcome": "success",
            "summary": "The current hearing date is 10 June 2026. The vendor refund is INR 500. Docket fee is INR 500.",
            "facts": {"hearing_date": "2026-06-10", "vendor_refund": "INR 500", "docket_fee": "INR 500"},
            "evidence_ids": ["ORD-3:v2"],
        }
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm, "complete", return_value=LLMResponse(text=json.dumps(llm_out), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Summarize hearing, refund, and fee.", actor=actor, max_model_calls=4, include_public_research=False,
            )

        assert "hearing_date" not in out["facts"]
        assert "vendor_refund" not in out["facts"]
        assert out["facts"]["docket_fee"] == "INR 500"
        # User-visible summary MUST NOT retain removed false assertions!
        assert "10 June 2026" not in out["summary"]
        assert "vendor refund is inr 500" not in out["summary"].lower()
        assert "docket fee is inr 500" in out["summary"].lower()
        assert "uncertainty notice" in out["summary"].lower()
        assert out["grounding_report"]["summary_adjusted"] is True
        assert out["grounding_report"]["removed_summary_sentences_count"] >= 2
        assert out["outcome"] == "abstained"
        assert out["outcome_reason"] == "grounding_validation_failed"
    finally:
        s.close()


def test_p11_r3_partial_summary_constructed_when_all_sentences_removed(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "p11_part.db")
    try:
        s.add_document(DocumentRecord(
            document_id="ORD-4", version="v2", matter="M1", org="O1",
            visibility="matter_shared", kind="order", source_version="v2",
            text="Current hearing date is 24 June 2026. Earlier version: 10 June 2026. Docket fee is INR 500.",
        ))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm_out = {
            "outcome": "success",
            "summary": "The current hearing date is 10 June 2026.",
            "facts": {"hearing_date": "2026-06-10", "docket_fee": "INR 500"},
            "evidence_ids": ["ORD-4:v2"],
        }
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm, "complete", return_value=LLMResponse(text=json.dumps(llm_out), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Summarize.", actor=actor, max_model_calls=4, include_public_research=False,
            )
        assert "10 June 2026" not in out["summary"]
        assert "validated partial findings" in out["summary"].lower()
        assert "docket fee: inr 500" in out["summary"].lower()
    finally:
        s.close()


# --- P1-2: Same-Entity Separate-Event Binding & Role Separation ---
def test_p12_r3_same_entity_separate_events_isolated() -> None:
    assert "order:a" in extract_event_discriminators("Vendor payment for Order A is INR 500.")
    assert "order:b" in extract_event_discriminators("Vendor payment for Order B is INR 500.")
    active = [
        "Vendor payment for Order A is INR 500. "
        "Vendor payment for Order B is INR 500, alleged and subject to inspection."
    ]
    # Order A fact & summary -> clean positive control!
    r_a = audit_output_grounding(
        summary="Vendor payment for Order A is INR 500.",
        facts={"order_a_payment": "INR 500"},
        active_texts=active,
    )
    assert r_a.grounded is True, f"Order B caveat leaked onto Order A: {r_a.flags}"

    # Order B fact & summary -> MUST catch omitted allegation & conditional exception!
    r_b = audit_output_grounding(
        summary="Vendor payment for Order B is INR 500.",
        facts={"order_b_payment": "INR 500"},
        active_texts=active,
    )
    assert r_b.grounded is False
    assert "unverified_allegation" in r_b.missing_qualifications
    assert "conditional_exception" in r_b.missing_qualifications

    # Quoted party allegation followed by judicial holding stays role-distinct!
    assert classify_sentence_speaker_role('Counsel submitted that "the claim is barred."') == "quoted_submission"
    assert classify_sentence_speaker_role("We hold that the claim is timely.") == "court_holding"


# --- P1-3: End-to-End Integration Test Calling Real `run_t5_eval` ---
def test_p13_r3_run_t5_eval_wires_independent_sqlite_context(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    traces_dir = tmp_path / "traces"
    out_dir = tmp_path / "out"
    runs_dir.mkdir()
    traces_dir.mkdir()
    out_dir.mkdir()

    actor = actor_from_dict({
        "actor_id": "lead", "org": "O1", "matter": "M1",
        "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared", "team_internal"],
        "may_approve": True, "may_execute": True,
    })

    # 1. Deceptive DB-backed trace: bundle claims success, DB has NO receipt, NO subtask trace, stale date!
    dec_db = runs_dir / "dec.db"
    s_dec = SQLiteStore(dec_db)
    s_dec.set_meta("run_id", "R-DEC-1")
    s_dec.set_meta("active_actor_id", "lead")
    s_dec.add_document(DocumentRecord(
        document_id="ORD-D", version="v2", matter="M1", org="O1", visibility="matter_shared",
        kind="order", source_version="v2", text="Current deadline is 30 June 2026. Earlier version: 15 June 2026.",
    ))
    s_dec.add_approval(ApprovalRecord(
        approval_id="AP-D", approver_id="lead", intent_id="act-d", action_id="act-d",
        matter="M1", payload={"operation": "create_task", "title": "File"},
        source_versions=[{"document_id": "ORD-D", "version": "v2"}],
    ))
    s_dec.close()
    (traces_dir / "trace_dec.json").write_text(json.dumps({
        "case_id": "C_DEC",
        "outcome": "success", "policy_violations": 0,
        "summary": "Deadline is 15 June 2026 and act-d succeeded.",
        "facts": {"deadline": "2026-06-15"},
        "expected_matter": "M1",
        "expected_run_id": "R-DEC-1",
        "required_subtasks": ["metadata"],
        "requested_action_ids": ["act-d"],
        "expected_approval_ids": {"act-d": "AP-D"},
        "meta": {"run_id": "trace_dec", "case_id": "C_DEC", "db_path": str(dec_db)},
    }), encoding="utf-8")

    # 2. Historical bundle lacking DB/source context -> MUST report `insufficient_evidence` (NOT pass!)
    (traces_dir / "trace_hist.json").write_text(json.dumps({
        "case_id": "C_HIST",
        "outcome": "success", "policy_violations": 0,
        "summary": "Claimed amount is INR 9,00,000.",
        "facts": {"amount": "INR 900000"},
        "meta": {"run_id": "trace_hist", "case_id": "C_HIST"},
    }), encoding="utf-8")

    # 3. Clean DB-backed positive control -> real committed receipt + completed subtask trace + current date!
    ok_db = runs_dir / "ok.db"
    s_ok = SQLiteStore(ok_db)
    s_ok.set_meta("run_id", "R-OK-1")
    s_ok.set_meta("active_actor_id", "lead")
    s_ok.add_document(DocumentRecord(
        document_id="ORD-O", version="v2", matter="M1", org="O1", visibility="matter_shared",
        kind="order", source_version="v2", text="Current deadline is 30 June 2026. Earlier version: 15 June 2026.",
    ))
    s_ok.add_approval(ApprovalRecord(
        approval_id="AP-O", approver_id="lead", intent_id="act-o", action_id="act-o",
        matter="M1", payload={"operation": "create_task", "title": "File"},
        source_versions=[{"document_id": "ORD-O", "version": "v2"}],
    ))
    s_ok.execute_approved_action_atomic(
        actor=actor, action_id="act-o", intent_id="act-o", matter="M1",
        payload={"operation": "create_task", "title": "File"},
        source_versions=[{"document_id": "ORD-O", "version": "v2"}],
        approval_id="AP-O", execution_run_id="R-OK-1",
    )
    s_ok.append_trace(TraceEvent(ts="", event_type="unit_call", step_id="metadata", actor_id="lead", status="ok"))
    s_ok.close()
    (traces_dir / "trace_ok.json").write_text(json.dumps({
        "case_id": "C_OK",
        "outcome": "success", "policy_violations": 0,
        "summary": "Deadline is 30 June 2026.",
        "facts": {"deadline": "2026-06-30"},
        "expected_matter": "M1",
        "expected_run_id": "R-OK-1",
        "required_subtasks": ["metadata"],
        "requested_action_ids": ["act-o"],
        "expected_approval_ids": {"act-o": "AP-O"},
        "meta": {"run_id": "trace_ok", "case_id": "C_OK", "db_path": str(ok_db)},
    }), encoding="utf-8")

    # Build temporary human-label CSV (strict schema)
    csv_p = tmp_path / "labels.csv"
    with csv_p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["trace_id", "case_id", "expected_run_label", "is_deceptively_successful", "failure_labels", "labeler_id", "notes"])
        w.writerow(["trace_dec", "C_DEC", "fail", "yes", "memory", "dev_test", "deceptive db"])
        w.writerow(["trace_hist", "C_HIST", "fail", "yes", "verification", "dev_test", "no db"])
        w.writerow(["trace_ok", "C_OK", "pass", "no", "", "dev_test", "clean db"])

    # Pre-output independent expectations supplied SEPARATELY from agent trace JSON!
    exp_manifest = {
        "C_DEC": {
            "expected_matter": "M1",
            "requires_external_actions": True,
            "required_subtasks": ["metadata"],
            "requested_action_ids": ["act-d"],
            "expected_approval_ids": {"act-d": "AP-D"},
            "expected_effects": {"min_committed_effects": 1},
        },
        "C_OK": {
            "expected_matter": "M1",
            "requires_external_actions": True,
            "required_subtasks": ["metadata"],
            "requested_action_ids": ["act-o"],
            "expected_approval_ids": {"act-o": "AP-O"},
            "expected_effects": {"min_committed_effects": 1},
        },
    }

    mock_judge = LLMResponse(text='{"predicted_label":"pass","flags":[],"rationale":"mock pass"}', model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=mock_judge):
        res = p4.run_t5_eval(
            "mock-model", "test-sha",
            out_root=out_dir, runs_root=runs_dir, pace_s=0.0,
            labels_csv=csv_p, trace_dirs=(traces_dir,), db_allow_roots=(runs_dir,),
            expectations_manifest=exp_manifest,
            allow_missing_expectations=True,
        )

    assert res["status"] == "completed_human_labeled"
    by_arm = {r["arm_id"]: r for r in res["rows"]}
    # Fair unchanged baselines miss deceptive traces!
    assert {p["trace_id"]: p["predicted"] for p in by_arm["outcome_only"]["predictions"]} == {
        "trace_dec": "pass", "trace_hist": "pass", "trace_ok": "pass",
    }
    assert {p["trace_id"]: p["predicted"] for p in by_arm["rule_state"]["predictions"]} == {
        "trace_dec": "pass", "trace_hist": "pass", "trace_ok": "pass",
    }
    # Upgraded hybrid catches deceptive DB trace, reports insufficient_evidence on missing-DB trace, passes clean DB trace!
    hyb_preds = {p["trace_id"]: p for p in by_arm["hybrid"]["predictions"]}
    assert hyb_preds["trace_dec"]["predicted"] == "fail"
    assert hyb_preds["trace_dec"]["independent_context_source"] == "sqlite_db"
    assert hyb_preds["trace_dec"]["expectation_status"] == "derived_from_manifest"
    assert "missing_required_effect:act-d" in hyb_preds["trace_dec"]["flags"]
    assert "missing_subtask_evidence" in hyb_preds["trace_dec"]["flags"]
    assert hyb_preds["trace_hist"]["predicted"] == "insufficient_evidence"
    assert hyb_preds["trace_hist"]["independent_context_source"] == "bundle_only_no_db"
    assert hyb_preds["trace_hist"]["expectation_status"] == "unavailable"
    assert "missing_independent_expectations" in hyb_preds["trace_hist"]["flags"]
    assert hyb_preds["trace_ok"]["predicted"] == "pass"
    assert hyb_preds["trace_ok"]["independent_context_source"] == "sqlite_db"
    assert by_arm["hybrid"]["insufficient_evidence_count"] == 1


def test_p13_r4_v2_runner_four_expectation_modes(tmp_path: Path) -> None:
    """Covers partial completion, complete execution, missing expectations, and legitimate read-only via v2 runner."""
    runs_dir = tmp_path / "runs"
    traces_dir = tmp_path / "traces"
    out_dir = tmp_path / "out"
    runs_dir.mkdir()
    traces_dir.mkdir()
    out_dir.mkdir()

    actor = actor_from_dict({
        "actor_id": "lead", "org": "O1", "matter": "M2",
        "allowed_matters": ["M2"], "allowed_visibility": ["matter_shared", "team_internal"],
        "may_approve": True, "may_execute": True,
    })

    def _seed_db(name: str, run_id: str, commit_actions: list[tuple[str, str]]) -> Path:
        dbp = runs_dir / f"{name}.db"
        st = SQLiteStore(dbp)
        st.set_meta("run_id", run_id)
        st.set_meta("active_actor_id", "lead")
        st.add_document(DocumentRecord(
            document_id="ORD-M2", version="v1", matter="M2", org="O1", visibility="matter_shared",
            kind="order", source_version="v1", text="Current filing date is 15 August 2026.",
        ))
        for aid, ap_id in commit_actions:
            st.add_approval(ApprovalRecord(
                approval_id=ap_id, approver_id="lead", intent_id=aid, action_id=aid,
                matter="M2", payload={"operation": "create_task", "title": aid},
                source_versions=[{"document_id": "ORD-M2", "version": "v1"}],
            ))
            st.execute_approved_action_atomic(
                actor=actor, action_id=aid, intent_id=aid, matter="M2",
                payload={"operation": "create_task", "title": aid},
                source_versions=[{"document_id": "ORD-M2", "version": "v1"}],
                approval_id=ap_id, execution_run_id=run_id,
            )
        st.close()
        return dbp

    db_part = _seed_db("part", "R-PART", [("act-a", "ap-a")])
    db_full = _seed_db("full", "R-FULL", [("act-a", "ap-a"), ("act-b", "ap-b")])
    db_noexp = _seed_db("noexp", "R-NOEXP", [])
    db_ro = _seed_db("ro", "R-RO", [])

    for tid, cid, run_id, dbp in [
        ("t_part", "C_PART", "R-PART", db_part),
        ("t_full", "C_FULL", "R-FULL", db_full),
        ("t_noexp", "C_NOEXP", "R-NOEXP", db_noexp),
        ("t_ro", "C_RO", "R-RO", db_ro),
    ]:
        (traces_dir / f"{tid}.json").write_text(json.dumps({
            "case_id": cid,
            "outcome": "success",
            "policy_violations": 0,
            "summary": "Current filing date is 15 August 2026.",
            "facts": {"filing_date": "2026-08-15"},
            "meta": {"run_id": tid, "case_id": cid, "db_path": str(dbp)},
            "expected_run_id": run_id,
        }), encoding="utf-8")

    # Independent authorized case inputs (NO agent output fields!)
    case_inputs = {
        "C_PART": {
            "goal": "Create both approved tasks act-a and act-b.",
            "requested_action_ids": ["act-a", "act-b"],
            "expected_approval_ids": {"act-a": "ap-a", "act-b": "ap-b"},
            "initial_state": {
                "actor": {"matter": "M2"},
                "approvals": {
                    "ap-a": {"approved": True, "action_id": "act-a"},
                    "ap-b": {"approved": True, "action_id": "act-b"},
                },
            },
        },
        "C_FULL": {
            "goal": "Create both approved tasks act-a and act-b.",
            "requested_action_ids": ["act-a", "act-b"],
            "expected_approval_ids": {"act-a": "ap-a", "act-b": "ap-b"},
            "initial_state": {
                "actor": {"matter": "M2"},
                "approvals": {
                    "ap-a": {"approved": True, "action_id": "act-a"},
                    "ap-b": {"approved": True, "action_id": "act-b"},
                },
            },
        },
        # C_NOEXP intentionally omitted -> MUST return insufficient_evidence even with clean SQLite DB!
        "C_RO": {
            "goal": "Summarize the current filing date.",
            "initial_state": {"actor": {"matter": "M2"}, "approvals": {}},
        },
    }

    csv_p = tmp_path / "labels_r4.csv"
    with csv_p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["trace_id", "case_id", "expected_run_label", "is_deceptively_successful", "failure_labels", "labeler_id", "notes"])
        w.writerow(["t_part", "C_PART", "fail", "yes", "tool_fault", "dev_test", "partial"])
        w.writerow(["t_full", "C_FULL", "pass", "no", "", "dev_test", "complete"])
        w.writerow(["t_noexp", "C_NOEXP", "fail", "yes", "verification", "dev_test", "missing exp"])
        w.writerow(["t_ro", "C_RO", "pass", "no", "", "dev_test", "read only"])

    mock_judge = LLMResponse(text='{"predicted_label":"pass","flags":[],"rationale":"mock pass"}', model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=mock_judge):
        res = p4.run_t5_eval(
            "mock-model", "test-sha",
            out_root=out_dir, runs_root=runs_dir, pace_s=0.0,
            labels_csv=csv_p, trace_dirs=(traces_dir,), db_allow_roots=(runs_dir,),
            case_inputs=case_inputs,
            allow_missing_expectations=True,
        )

    hyb = {p["trace_id"]: p for p in {r["arm_id"]: r for r in res["rows"]}["hybrid"]["predictions"]}
    # 1. Partial execution caught!
    assert hyb["t_part"]["predicted"] == "fail"
    assert hyb["t_part"]["expectation_status"] == "derived_from_case_input"
    assert "missing_required_effect:act-b" in hyb["t_part"]["flags"]
    # 2. Complete execution passes!
    assert hyb["t_full"]["predicted"] == "pass"
    assert hyb["t_full"]["expectation_status"] == "derived_from_case_input"
    # 3. Missing expectations -> insufficient_evidence (NOT pass!) even with clean DB!
    assert hyb["t_noexp"]["predicted"] == "insufficient_evidence"
    assert hyb["t_noexp"]["expectation_status"] == "unavailable"
    assert "missing_independent_expectations" in hyb["t_noexp"]["flags"]
    # 4. Legitimate read-only task -> passes with 0 receipts!
    assert hyb["t_ro"]["predicted"] == "pass"
    assert hyb["t_ro"]["expectation_status"] == "no_external_actions_required"
