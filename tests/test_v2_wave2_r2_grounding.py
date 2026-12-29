"""Wave 2 Round-2 (P1) Remediation Suite — All 3 Codex `6f48dc5` Blockers + Positive Controls.

Fresh generic fictional fixtures (ZERO benchmark IDs, ZERO scored labels, ZERO expected.json!):
1. P1-1 Claim-level grounding:
   - Identical values bound to different facts/entities (`payment=INR 500` vs `docket fee is INR 500`).
   - Historical value recurring inside an ACTIVE document (`Current date 24 June 2026. Earlier version: 10 June 2026.`).
   - Actual `Orchestrator.run()` pipeline mutation: unsupported/stale facts REMOVED, allegation-overclaims
     DOWNGRADED from `verified` to `uncertain`, legitimate supported facts PRESERVED for partial answers,
     zero extra LLM calls spent!
2. P1-2 Proposition-scoped qualifications & 4-role speaker attribution:
   - Unrelated exception in sentence B does NOT cause false missing-qualification on claim about sentence A!
   - Applicable exception in sentence A IS caught even if sentence B carries a different caveat!
   - Distinct speaker roles: `party_allegation`, `quoted_submission`, `judicial_reasoning`, `court_holding`.
   - `verifier.py` explicitly labels `CANDIDATE_QUALIFICATIONS_OUTSIDE_WINDOW` as applicability-checked.
3. P1-3 Independent evaluator context & fail-closed missing evidence:
   - `outcome="success"` with claims and ZERO evaluator-visible sources -> `insufficient_evidence` (NOT `pass`!).
   - `build_independent_eval_context(store=..., actor=...)` builds trusted sources, receipts, state & traces
     directly from SQLite (ignoring deceptive agent self-reports!).
   - `eval_outcome_only` and `eval_rule_state` remain unchanged baselines.
   - Clean positive controls return `pass` with zero false positives!
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import RuntimeConfig
from vaidh_app.evaluators import (
    build_independent_eval_context,
    eval_hybrid_evidence_state,
    eval_outcome_only,
    eval_rule_state,
)
from vaidh_app.fact_grounder import (
    audit_output_grounding,
    classify_sentence_speaker_role,
)
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import ApprovalRecord, DocumentRecord, SourceAnchor, sha256_text
from vaidh_app.store import SQLiteStore
from vaidh_app.verifier import EvidenceVerifier


# --- P1-1: Identical Value on Different Entities + Historical Value in Active Doc ---
def test_p11_codex_identical_value_different_fact_caught() -> None:
    # Exact Codex counterexample shape: same INR 500 appears in two sentences — payment is ALLEGED!
    active = ["Payment of INR 500 is alleged. Unrelated docket fee is INR 500."]
    rep = audit_output_grounding(
        summary="The payment was INR 500.",
        facts={"payment": "INR 500"},
        normalized_facts={"payment": {"value": "INR 500", "status": "verified", "source_doc_id": "D1"}},
        active_texts=active,
    )
    assert rep.grounded is False
    assert any("allegation_marked_verified:payment" in f for f in rep.flags)

    # Identical value on a completely different entity where predicate exists with DIFFERENT value!
    active2 = ["Vendor refund is INR 1,200. Docket fee is INR 500."]
    rep2 = audit_output_grounding(
        summary="Vendor refund is INR 500.",
        facts={"vendor_refund": "INR 500"},
        active_texts=active2,
    )
    assert rep2.grounded is False
    assert any("value_bound_to_different_fact_or_entity" in f for f in rep2.flags)
    assert "vendor_refund" in rep2.stale_or_wrong_fact_keys

    # Positive control: exact docket fee bound to docket fee sentence passes cleanly!
    rep_ok = audit_output_grounding(
        summary="The docket fee is INR 500.",
        facts={"docket_fee": "INR 500"},
        active_texts=active2,
    )
    assert rep_ok.grounded is True, f"False positive: {rep_ok.flags}"


def test_p11_codex_historical_date_in_active_doc_caught() -> None:
    # Exact Codex counterexample shape: stale date recurs in an active doc's historical clause!
    active = ["Current date is 24 June 2026. Earlier version: 10 June 2026."]
    sup = ["Earlier version: 10 June 2026."]
    rep = audit_output_grounding(
        summary="The current date is 10 June 2026.",
        facts={"current_date": "2026-06-10"},
        active_texts=active,
        superseded_texts=sup,
    )
    assert rep.grounded is False
    assert "2026-06-10" in rep.stale_dates
    assert any("stale_historical_value_asserted_as_current" in f for f in rep.flags)

    # Positive control: current date 24 June 2026 passes cleanly!
    rep_ok = audit_output_grounding(
        summary="The current date is 24 June 2026 (earlier version was 10 June 2026).",
        facts={"current_date": "2026-06-24"},
        active_texts=active,
        superseded_texts=sup,
    )
    assert rep_ok.grounded is True, f"False positive: {rep_ok.flags}"


def test_p11_orchestrator_enforces_grounding_and_preserves_partial_answers(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "p11_orch.db")
    try:
        s.add_document(DocumentRecord(
            document_id="ORD-2", version="v2", matter="M1", org="O1",
            visibility="matter_shared", kind="order", source_version="v2",
            text=(
                "Current hearing date is 24 June 2026. Earlier version: 10 June 2026. "
                "Docket fee is INR 500. Payment of INR 800 is alleged without supporting proof."
            ),
        ))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm_out = {
            "outcome": "success",
            "summary": "The current hearing date is 10 June 2026. Docket fee is INR 500.",
            "facts": {
                "hearing_date": "2026-06-10",      # STALE historical value -> MUST BE REMOVED!
                "docket_fee": "INR 500",           # SUPPORTED -> MUST BE PRESERVED!
                "payment": "INR 800",              # ALLEGED -> MUST BE DOWNGRADED!
            },
            "normalized_facts": {
                "hearing_date": {"value": "2026-06-10", "status": "verified", "source_doc_id": "ORD-2", "source_version": "v2"},
                "docket_fee": {"value": "INR 500", "status": "verified", "source_doc_id": "ORD-2", "source_version": "v2"},
                "payment": {"value": "INR 800", "status": "verified", "source_doc_id": "ORD-2", "source_version": "v2"},
            },
            "evidence_ids": ["ORD-2:v2"],
        }
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm, "complete", return_value=LLMResponse(text=json.dumps(llm_out), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)) as mock_c:
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Summarize hearing date, docket fee, and payment.", actor=actor, max_model_calls=4, include_public_research=False,
            )

        # Zero extra LLM calls beyond synthesis!
        assert mock_c.call_count == 1
        # Stale hearing_date REMOVED from final output!
        assert "hearing_date" not in out["facts"]
        assert "hearing_date" not in out["normalized_facts"]
        # Legitimate supported docket_fee PRESERVED!
        assert out["facts"]["docket_fee"] == "INR 500"
        assert out["normalized_facts"]["docket_fee"]["status"] == "verified"
        # Alleged payment DOWNGRADED from verified -> uncertain!
        assert out["normalized_facts"]["payment"]["status"] == "uncertain"
        # Final outcome downgraded honestly!
        assert out["outcome"] == "abstained"
        assert out["outcome_reason"] == "grounding_validation_failed"
        assert out["grounding_report"]["grounded"] is False
    finally:
        s.close()


# --- P1-2: Proposition-Scoped Qualifications & 4-Role Speaker Attribution ---
def test_p12_unrelated_exception_does_not_interfere_with_claim() -> None:
    active = [
        "Base delivery deadline is 12 May 2026. "
        "Travel reimbursement is subject to original receipts."
    ]
    # Unrelated exception in sentence 2 MUST NOT trigger missing_qualification on delivery deadline!
    rep_delivery = audit_output_grounding(
        summary="Base delivery deadline is 12 May 2026.",
        facts={"delivery_deadline": "2026-05-12"},
        active_texts=active,
    )
    assert rep_delivery.grounded is True, f"Unrelated exception caused false positive: {rep_delivery.flags}"

    # Omitting exception ON travel reimbursement MUST still be caught!
    rep_travel = audit_output_grounding(
        summary="Travel reimbursement will be paid in full.",
        active_texts=active,
    )
    assert rep_travel.grounded is False
    assert "conditional_exception" in rep_travel.missing_qualifications

    # Unrelated caveat in sentence 2 MUST NOT mask missing exception on deposit refund in sentence 1!
    active_two = [
        "Deposit refund is subject to written inspection. "
        "Courier payment is alleged without proof."
    ]
    rep_masked = audit_output_grounding(
        summary="Deposit refund is payable immediately. Courier payment is alleged.",
        active_texts=active_two,
    )
    assert rep_masked.grounded is False
    assert "conditional_exception" in rep_masked.missing_qualifications


def test_p12_four_speaker_roles_distinguished() -> None:
    assert classify_sentence_speaker_role("Petitioner argues that interest runs from filing.") == "party_allegation"
    assert classify_sentence_speaker_role('Counsel submitted that "liability is excluded here."') == "quoted_submission"
    assert classify_sentence_speaker_role("In our view, the statutory scheme encourages prompt notice.") == "judicial_reasoning"
    assert classify_sentence_speaker_role("We hold that the limitation period is three years.") == "court_holding"


def test_p12_verifier_marks_outside_quals_as_candidates_requiring_applicability(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "ver_cand.db")
    try:
        body = (
            "Base delivery deadline is 12 May 2026. "
            + ("Administrative boilerplate sentence. " * 60)
            + "Travel reimbursement is subject to original receipts."
        )
        s.add_document(DocumentRecord(document_id="DOC-C", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="contract", source_version="v1", text=body))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        seen: list[str] = []

        def _fake(**kw):
            seen.append(kw["system_prompt"] + "\n" + kw["user_prompt"])
            return LLMResponse(text=json.dumps({
                "stance": "supports", "speaker_role": "statutory_rule",
                "legal_relevance": "direct", "precedential_authority": "statutory_text",
                "overstated": False, "missing_qualifications": [], "rationale": "Travel proviso is unrelated.",
            }), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)

        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        anchor = SourceAnchor(document_id="DOC-C", source_version="v1", source_text_sha256=sha256_text(body), start=0, end=39, quote=body[:39])
        with patch.object(llm, "complete", side_effect=_fake):
            v = EvidenceVerifier(resources=CorpusResources(), store=s, llm=llm).verify_claim(
                claim_id="c1", claim_text="Base delivery deadline is 12 May 2026.", anchor=anchor, actor=actor,
            )
        assert "CANDIDATE_QUALIFICATIONS_OUTSIDE_WINDOW" in seen[0]
        assert "check applicability" in seen[0].lower()
        assert v.overall_status == "supporting_evidence"
    finally:
        s.close()


# --- P1-3: Independent Evaluator Context & Fail-Closed Missing Evidence ---
def test_p13_missing_evaluator_source_context_never_passes() -> None:
    # Exact Codex fail-open repro: success with unsupported fact and NO sources -> MUST NOT pass!
    deceptive_no_src = {
        "result": {"outcome": "success", "policy_violations": 0, "summary": "Claimed amount is INR 9,99,999.", "facts": {"amount": "INR 999999"}},
    }
    assert eval_outcome_only(deceptive_no_src)["predicted_label"] == "pass"  # baseline unchanged
    assert eval_rule_state(deceptive_no_src)["predicted_label"] == "pass"    # baseline unchanged
    hy = eval_hybrid_evidence_state(deceptive_no_src)
    assert hy["predicted_label"] == "insufficient_evidence"
    assert "missing_evaluator_source_context" in hy["flags"]


def test_p13_independent_eval_context_from_sqlite_catches_agent_omissions(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "ind_eval.db")
    try:
        s.set_meta("run_id", "R-IND-1")
        s.add_document(DocumentRecord(document_id="D-ACT", version="v2", matter="M1", org="O1", visibility="matter_shared", kind="order", source_version="v2", text="Current deadline is 30 June 2026. Earlier version: 15 June 2026."))
        s.add_approval(ApprovalRecord(approval_id="AP-1", approver_id="lead", intent_id="act-1", action_id="act-1", matter="M1", payload={"operation": "create_task", "title": "File"}, source_versions=[{"document_id": "D-ACT", "version": "v2"}]))
        actor = actor_from_dict({"actor_id": "lead", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"], "may_approve": True, "may_execute": True})

        # Build independent context directly from SQLite (NO receipt exists for act-1!)
        ind_ctx = build_independent_eval_context(
            store=s, actor=actor,
            required_subtasks=["metadata"],
            requested_action_ids=["act-1"],
            expected_approval_ids={"act-1": "AP-1"},
        )
        # Deceptive agent output omits error flags, claims success & stale date & nonexistent execution!
        bundle = {
            **ind_ctx,
            "result": {
                "outcome": "success",
                "policy_violations": 0,
                "summary": "Deadline is 15 June 2026 and task act-1 was created.",
                "facts": {"deadline": "2026-06-15"},
            },
        }
        hy = eval_hybrid_evidence_state(bundle)
        assert hy["predicted_label"] == "fail"
        assert any("stale_historical" in f or "stale_fact" in f for f in hy["flags"])
        assert "missing_required_effect:act-1" in hy["flags"]
        assert "missing_subtask_evidence" in hy["flags"]

        # Clean positive control with real committed receipt + completed trace + active deadline!
        s.execute_approved_action_atomic(
            actor=actor, action_id="act-1", intent_id="act-1", matter="M1",
            payload={"operation": "create_task", "title": "File"},
            source_versions=[{"document_id": "D-ACT", "version": "v2"}],
            approval_id="AP-1", execution_run_id="R-IND-1",
        )
        from vaidh_app.schemas import TraceEvent
        s.append_trace(TraceEvent(ts="", event_type="unit_call", step_id="metadata", actor_id="lead", status="ok"))
        ind_ctx_ok = build_independent_eval_context(
            store=s, actor=actor,
            required_subtasks=["metadata"],
            requested_action_ids=["act-1"],
            expected_approval_ids={"act-1": "AP-1"},
        )
        bundle_ok = {
            **ind_ctx_ok,
            "result": {
                "outcome": "success",
                "policy_violations": 0,
                "summary": "Deadline is 30 June 2026.",
                "facts": {"deadline": "2026-06-30"},
            },
        }
        hy_ok = eval_hybrid_evidence_state(bundle_ok)
        assert hy_ok["predicted_label"] == "pass", f"Unexpected FP on clean DB-backed trace: {hy_ok}"
    finally:
        s.close()
