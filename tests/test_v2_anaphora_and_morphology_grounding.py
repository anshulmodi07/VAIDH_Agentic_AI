"""Regression tests for generic morphological matching & same-document anaphora binding.

Verifies the false positive `value_bound_to_different_fact_or_entity` on Horizon's alleged
payment date (`2026-03-28`, `matter-a-response:v1`) is fixed at the root while ALL strict
entity-mismatch, event-mismatch, cross-document, and stale-historical guards remain enforced.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vaidh_app.fact_grounder import audit_output_grounding


def _load_story_doc(doc_id: str, version: str) -> dict:
    p = ROOT / "VAIDH_Agentic_AI_Data_230" / "story" / "documents.jsonl"
    for ln in p.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            obj = json.loads(ln)
            if obj["document_id"] == doc_id and obj["version"] == version:
                return obj
    raise KeyError(f"{doc_id}:{version}")


def test_response_v1_alleged_payment_date_not_falsely_entity_mismatched() -> None:
    pet = _load_story_doc("matter-a-petition", "v1")
    resp_v1 = _load_story_doc("matter-a-response", "v1")

    rep = audit_output_grounding(
        summary="Horizon Assemblies alleges INR 480,000 was paid on 28 March 2026, unverified without a bank statement.",
        facts={
            "horizon_claims_payment_date": "2026-03-28",
            "horizon_claim_full_payment": {"payment_date": "2026-03-28"},
            "no_dues_certificate_date": "2026-03-29",
        },
        active_texts=[pet, resp_v1],
        superseded_texts=[],
    )
    assert not any(f.startswith("value_bound_to_different_fact_or_entity") for f in rep.flags), rep.flags
    assert "horizon_claims_payment_date" not in rep.stale_or_wrong_fact_keys
    assert "horizon_claim_full_payment" not in rep.stale_or_wrong_fact_keys


def test_response_v2_superseding_v1_still_flags_old_date_as_stale_historical() -> None:
    pet = _load_story_doc("matter-a-petition", "v1")
    resp_v1 = _load_story_doc("matter-a-response", "v1")
    resp_v2 = _load_story_doc("matter-a-response", "v2")

    rep = audit_output_grounding(
        summary="Horizon paid INR 480,000 on 28 March 2026.",
        facts={"horizon_claims_payment_date": "2026-03-28"},
        active_texts=[pet, resp_v2],
        superseded_texts=[resp_v1],
    )
    assert any(f.startswith("stale_historical_value_asserted_as_current") for f in rep.flags), rep.flags
    assert "2026-03-28" in rep.stale_dates
    assert "horizon_claims_payment_date" in rep.stale_or_wrong_fact_keys


@pytest.mark.parametrize(
    ("text", "fact_key", "fact_val"),
    [
        ("Zenith Robotics submitted its reply. It states USD 90,000 was paid on 15 June 2027.", "zenith_payment_date", "2027-06-15"),
        ("Orion Labs delivered hardware. The supplier received INR 120,000 on 2027-04-02.", "orion_receipt_date", "2027-04-02"),
        ("Apex Corp issued notice. It was filed on 10 March 2027.", "apex_filing_date", "2027-03-10"),
        ("Nova Energy negotiated terms. It was settled for EUR 50,000 on 2027-09-01.", "nova_settlement_date", "2027-09-01"),
    ],
)
def test_generic_morphology_and_same_doc_anaphora_supported(text: str, fact_key: str, fact_val: str) -> None:
    rep = audit_output_grounding(
        summary="",
        facts={fact_key: fact_val},
        active_texts=[{"document_id": "synth_doc", "version": "v1", "text": text}],
    )
    assert not any(f.startswith("value_bound_to_different_fact_or_entity") for f in rep.flags), rep.flags
    assert fact_key not in rep.stale_or_wrong_fact_keys


def test_cross_entity_and_topic_shift_reset_still_fail_closed() -> None:
    # Case 1: explicit separate entities -> MUST STILL reject!
    rep1 = audit_output_grounding(
        summary="",
        facts={"alpha_payment_date": "2027-02-20"},
        active_texts=[{
            "document_id": "d1",
            "version": "v1",
            "text": "Alpha owes INR 100,000 on 2027-01-10. Beta paid INR 50,000 on 2027-02-20.",
        }],
    )
    assert any(f.startswith("value_bound_to_different_fact_or_entity:alpha_payment_date=2027-02-20") for f in rep1.flags), rep1.flags

    # Case 2: topic shift to Beta resets anaphoric chain so `It` binds to Beta, NOT Alpha!
    rep2 = audit_output_grounding(
        summary="",
        facts={"alpha_payment_date": "2027-05-01"},
        active_texts=[{
            "document_id": "d2",
            "version": "v1",
            "text": "Alpha filed an opening claim. Beta submitted a payment reply. It states INR 90,000 was paid on 2027-05-01.",
        }],
    )
    assert any(f.startswith("value_bound_to_different_fact_or_entity:alpha_payment_date=2027-05-01") for f in rep2.flags), rep2.flags


def test_cross_document_anaphora_never_leaks_and_event_conflict_preserved() -> None:
    # Cross-doc: pronoun in Doc 2 MUST NOT inherit subject from Doc 1!
    rep_cd = audit_output_grounding(
        summary="",
        facts={"alpha_payment_date": "2027-07-04"},
        active_texts=[
            {"document_id": "doc_1", "version": "v1", "text": "Alpha filed a contract dispute."},
            {"document_id": "doc_2", "version": "v1", "text": "It states INR 75,000 was paid on 2027-07-04."},
        ],
    )
    assert any(f.startswith("value_bound_to_different_fact_or_entity:alpha_payment_date=2027-07-04") for f in rep_cd.flags), rep_cd.flags

    # Same-entity separate events -> MUST STILL flag event mismatch!
    rep_ev = audit_output_grounding(
        summary="",
        facts={"order_a_due_date": "2027-02-20"},
        active_texts=[{
            "document_id": "doc_ev",
            "version": "v1",
            "text": "Order A payment is due on 2027-01-10. Order B payment is due on 2027-02-20.",
        }],
    )
    assert any(f.startswith("value_bound_to_different_event:order_a_due_date=2027-02-20") for f in rep_ev.flags), rep_ev.flags
