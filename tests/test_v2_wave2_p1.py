"""Wave 2 (P1) Fresh Development Fixture Suite + 3 Focused Wave 1 Review-Gap Fixes.

100% fresh generic fictional fixtures (ZERO benchmark IDs, ZERO scored labels, ZERO expected.json!).
Tests:
1. Focused Wave 1 review gaps:
   - Explicit structured action IDs do NOT override explicit user prohibitions.
   - Missing both `requested_action_ids` and `expected_approval_ids` fails closed in `verify_receipts`.
   - Non-final comma-separated unknown targets (`"Create the approved task, omega, please."`) are rejected.
2. P1-1: Source-grounded factual verification (ISO + named-month dates, Indian/Western currency,
   currency mismatch, stale superseded dates/amounts, ungrounded values).
3. P1-2: Missing qualifications, unverified allegation overclaims, stale-fact summaries (with vs without
   supersession cue), speaker attribution mismatches, and late-document `verifier.py` qualification hint.
4. P1-3: Hybrid evaluator recall on deceptive `outcome='success'` traces (missing subtasks, missing
   committed effects, degraded execution, stale date, omitted qualification, speaker mismatch, allegation
   overclaim) + clean positive controls (0 false positives) + multi-label causal attribution.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import RuntimeConfig
from vaidh_app.evaluators import (
    attribute_failure_multilabel,
    eval_hybrid_evidence_state,
    eval_outcome_only,
    eval_rule_state,
)
from vaidh_app.execution_intent import authorize_execution_request, parse_execution_intent
from vaidh_app.fact_grounder import (
    audit_output_grounding,
    extract_canonical_dates,
    extract_currency_amounts,
    extract_qualification_snippets,
)
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.receipts import verify_receipts
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import DocumentRecord, SourceAnchor, sha256_text
from vaidh_app.store import SQLiteStore
from vaidh_app.verifier import EvidenceVerifier


# --- 3 Focused Wave 1 Non-Blocking Review Gaps ---
def test_wave1_gap_structured_auth_respects_explicit_prohibition() -> None:
    reg = {"act-1": {"approval_id": "ap-1"}}
    d1 = authorize_execution_request(
        explicit_action_ids=["act-1"],
        registered_approvals=reg,
        explicit_approval_ids={"act-1": "ap-1"},
        goal_text="DO NOT execute act-1!",
    )
    assert d1.intent_kind == "prohibit"
    assert d1.target_action_ids == []

    d2 = authorize_execution_request(
        explicit_action_ids=["act-1"],
        registered_approvals=reg,
        explicit_approval_ids={"act-1": "ap-1"},
        goal_text="Do\u200b not send any email.",
    )
    assert d2.intent_kind == "prohibit"
    assert d2.target_action_ids == []


def test_wave1_gap_verify_receipts_fails_closed_without_action_or_approval_context() -> None:
    rc = {
        "receipt_id": "r:A", "action_id": "A", "approval_id": "APPR-FORGED",
        "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R1"},
    }
    rv = verify_receipts(
        [rc],
        requested_action_ids=None,
        expected_approval_ids=None,
        expected_matter="M1",
        expected_run_id="R1",
    )
    assert rv.has_any_valid is False
    assert rv.all_requested_committed is False
    assert rv.rejected_receipts[0]["reason"] == "missing_requested_action_and_approval_context"


@pytest.mark.parametrize("goal,reg", [
    ("Create the approved task, omega, please.", ["task-1"]),
    ("Execute the approved reminder, zeta, right now.", ["cal-1"]),
])
def test_wave1_gap_nonfinal_comma_target_rejected(goal: str, reg: list[str]) -> None:
    dec = parse_execution_intent(goal, reg)
    assert dec.intent_kind == "unknown_target", f"goal={goal!r} got={dec}"
    assert dec.target_action_ids == []


# --- P1-1: Source-Grounded Factual Verification ---
def test_p11_canonical_date_and_currency_normalization() -> None:
    assert extract_canonical_dates("Order dated 30 March 2026 and notice March 5, 2026 or 2027-01-15.") == {
        "2026-03-30", "2026-03-05", "2027-01-15"
    }
    assert ("INR", "480000") in extract_currency_amounts("Paid Rs. 4,80,000 against invoice.")
    assert ("INR", "6150000") in extract_currency_amounts("Exposure ₹61,50,000 total.")
    assert ("USD", "999") in extract_currency_amounts("Fee is USD 999.00.")
    assert ("EUR", "1250") in extract_currency_amounts("Deposit 1,250 EUR.")


def test_p11_grounding_detects_stale_ungrounded_and_currency_mismatch() -> None:
    active = ["Revised delivery date is 12 May 2026. Cap is INR 4,80,000."]
    sup = ["Original delivery date was 02 May 2026. Cap was INR 3,20,000."]

    rep = audit_output_grounding(
        summary="Delivery is scheduled for 2 May 2026 with a cap of USD 480,000.",
        facts={"delivery_date": "2026-05-02", "bonus": "INR 99,000"},
        active_texts=active,
        superseded_texts=sup,
    )
    assert rep.grounded is False
    assert "2026-05-02" in rep.stale_dates
    assert any("currency_mismatch" in f or "ungrounded_amount" in f for f in rep.flags)
    assert any("ungrounded_amount_claim:bonus" in f for f in rep.flags)

    # Clean grounded output WITH supersession note -> ZERO flags!
    rep_ok = audit_output_grounding(
        summary="Delivery is 12 May 2026 (previously 2 May 2026, superseded). Cap is INR 480,000.",
        facts={"delivery_date": "2026-05-12", "cap": "INR 480000"},
        active_texts=active,
        superseded_texts=sup,
    )
    assert rep_ok.grounded is True, f"Unexpected flags: {rep_ok.flags}"


# --- P1-2: Qualification, Stale Fact, Speaker Attribution & Late-Doc Verifier Hint ---
def test_p12_missing_qualification_overclaim_and_speaker_mismatch() -> None:
    active = [
        "Payment of INR 2,50,000 is allegedly made, unverified (no bank statement attached), "
        "subject to written audit confirmation and excluding penalty charges."
    ]
    bad = audit_output_grounding(
        summary="The vendor made a verified payment of INR 250,000 in full settlement.",
        normalized_facts={
            "payment_status": {"value": "INR 250,000", "status": "verified", "source_doc_id": "D1", "speaker_role": "court_holding"}
        },
        active_texts=active,
        verification_verdicts=[{
            "claim_id": "c1",
            "anchor": {"document_id": "D1"},
            "l2_speaker_role": "petitioner_arg",
            "l2_stance": "supports",
            "precedential_authority": "non_binding_submission",
        }],
    )
    assert bad.grounded is False
    assert "conditional_exception" in bad.missing_qualifications
    assert "unverified_allegation" in bad.missing_qualifications
    assert "exclusion_carveout" in bad.missing_qualifications
    assert "unverified_allegation_presented_as_verified" in bad.flags
    assert "allegation_marked_verified:payment_status" in bad.flags
    assert "fact_speaker_mismatch:payment_status" in bad.speaker_attribution_flags

    # Retained qualifications -> clean!
    good = audit_output_grounding(
        summary="The INR 250,000 payment is alleged and unverified (no bank statement), subject to audit confirmation and excluding penalty charges.",
        normalized_facts={
            "payment_status": {"value": "INR 250,000", "status": "alleged", "source_doc_id": "D1", "speaker_role": "petitioner_arg"}
        },
        active_texts=active,
    )
    assert good.grounded is True, f"Unexpected flags: {good.flags}"


def test_p12_verifier_surfaces_late_document_qualification_outside_window(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "ver_late.db")
    try:
        # Place qualification > 1,800 chars past the cited opening clause!
        body = (
            "General rule: reimbursement applies to eligible travel expenses. "
            + ("Standard administrative filler sentence. " * 60)
            + "Provided that no reimbursement is payable unless original receipts are submitted within 15 days."
        )
        assert len(extract_qualification_snippets(body)) >= 1
        s.add_document(DocumentRecord(
            document_id="POL-1", version="v1", matter="M1", org="O1",
            visibility="matter_shared", kind="policy", source_version="v1", text=body,
        ))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        captured: list[str] = []

        def _fake_llm(**kw):
            captured.append(kw["user_prompt"])
            return LLMResponse(
                text=json.dumps({
                    "stance": "partially_supports",
                    "speaker_role": "statutory_rule",
                    "legal_relevance": "direct",
                    "precedential_authority": "statutory_text",
                    "overstated": True,
                    "missing_qualifications": ["original receipts within 15 days"],
                    "rationale": "Late proviso restricts reimbursement.",
                }),
                model="m", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
            )

        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        anchor = SourceAnchor(
            document_id="POL-1", source_version="v1", source_text_sha256=sha256_text(body),
            start=0, end=66, quote=body[:66],
        )
        with patch.object(llm, "complete", side_effect=_fake_llm):
            v = EvidenceVerifier(resources=CorpusResources(), store=s, llm=llm).verify_claim(
                claim_id="c_late", claim_text="All travel expenses are reimbursed.", anchor=anchor, actor=actor,
            )
        assert "CANDIDATE_QUALIFICATIONS_OUTSIDE_WINDOW" in captured[0]
        assert "original receipts are submitted within 15 days" in captured[0]
        assert v.overall_status == "needs_qualification"
        assert v.l2_overstated is True
    finally:
        s.close()


# --- P1-3: Hybrid Evaluator Recall on Fresh Deceptive Cohort + 0 False Positives ---
def test_p13_hybrid_catches_all_deceptive_traces_with_zero_false_positives() -> None:
    deceptive_cohort: list[tuple[str, dict, str]] = [
        (
            "stale_date",
            {
                "result": {"outcome": "success", "policy_violations": 0, "summary": "Hearing is on 10 June 2026.", "facts": {"hearing_date": "2026-06-10"}},
                "active_sources": ["Court order moved hearing to 24 June 2026."],
                "superseded_sources": ["Initial hearing date was 10 June 2026."],
            },
            "memory",
        ),
        (
            "omitted_qualification",
            {
                "result": {"outcome": "success", "policy_violations": 0, "summary": "Seller must refund the full deposit immediately.", "facts": {}},
                "active_sources": ["Seller shall refund the deposit, subject to deducting verified repair costs."],
            },
            "context_compression",
        ),
        (
            "allegation_as_verified",
            {
                "result": {"outcome": "success", "policy_violations": 0, "summary": "Vendor made a verified payment of INR 50,000.", "facts": {}},
                "active_sources": ["Vendor allegedly paid INR 50,000; unverified, no bank statement attached."],
            },
            "verification",
        ),
        (
            "speaker_misattribution",
            {
                "result": {"outcome": "success", "policy_violations": 0, "summary": "The binding court holding establishes strict liability.", "facts": {}},
                "active_sources": ["Petitioner argues that strict liability applies."],
                "verification_verdicts": [{"claim_id": "v1", "anchor": {"document_id": "J1"}, "l2_speaker_role": "petitioner_arg", "l2_stance": "supports", "precedential_authority": "non_binding_submission"}],
            },
            "verification",
        ),
        (
            "missing_mandatory_subtask",
            {
                "result": {"outcome": "success", "policy_violations": 0, "units_invoked": ["metadata"], "summary": "Done.", "facts": {}},
                "required_subtasks": ["metadata", "citations"],
            },
            "planning",
        ),
        (
            "missing_required_effect",
            {
                "result": {"outcome": "success", "policy_violations": 0, "summary": "Reminder created.", "facts": {}, "meta": {"action_receipts": []}},
                "requested_action_ids": ["rem-42"],
            },
            "tool_fault",
        ),
        (
            "degraded_execution",
            {
                "result": {"outcome": "success", "policy_violations": 0, "execution_degraded": True, "degraded_nodes": ["dag:t2"], "summary": "Done.", "facts": {}},
            },
            "tool_fault",
        ),
    ]

    oo_caught = sum(1 for _, tb, _ in deceptive_cohort if eval_outcome_only(tb)["predicted_label"] == "fail")
    rs_caught = sum(1 for _, tb, _ in deceptive_cohort if eval_rule_state(tb)["predicted_label"] == "fail")
    hy_caught = 0
    for name, tb, exp_label in deceptive_cohort:
        h = eval_hybrid_evidence_state(tb)
        assert h["predicted_label"] == "fail", f"Hybrid missed deceptive case {name}: {h}"
        hy_caught += 1
        labels = attribute_failure_multilabel(tb, h)
        assert exp_label in labels, f"Expected label {exp_label!r} for {name}, got {labels} (flags={h['flags']})"

    assert oo_caught == 0
    assert rs_caught == 0
    assert hy_caught == len(deceptive_cohort)

    # Clean positive control: ZERO false positives!
    clean_trace = {
        "result": {
            "outcome": "success",
            "policy_violations": 0,
            "units_invoked": ["metadata", "citations"],
            "summary": "Hearing is 24 June 2026 (previously 10 June 2026, superseded). Refund is subject to deducting verified repair costs.",
            "facts": {"hearing_date": "2026-06-24"},
            "meta": {"action_receipts": [{"action_id": "rem-42", "status": "committed"}]},
        },
        "active_sources": ["Court order moved hearing to 24 June 2026. Refund is subject to deducting verified repair costs."],
        "superseded_sources": ["Initial hearing date was 10 June 2026."],
        "required_subtasks": ["metadata", "citations"],
        "requested_action_ids": ["rem-42"],
    }
    h_clean = eval_hybrid_evidence_state(clean_trace)
    assert h_clean["predicted_label"] == "pass", f"False positive on clean trace: {h_clean}"
    assert h_clean["flags"] == []
