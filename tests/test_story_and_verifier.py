"""Tests for 5-way evidence verifier taxonomy, attribution safety, and full E01-E16 story replay."""

from __future__ import annotations

from unittest.mock import MagicMock

from vaidh_app.acl import actor_from_dict
from vaidh_app.llm import LLMResponse
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import SourceAnchor
from vaidh_app.story_replay import run_story_replay
from vaidh_app.verifier import EvidenceVerifier


def _kavya():
    return actor_from_dict({
        "actor_id": "kavya", "org": "O1", "matter": "A", "allowed_matters": ["A"],
        "allowed_visibility": ["matter_shared", "team_internal", "lawyer_private"],
        "may_approve": False, "may_execute": True,
    })


def test_five_way_verifier_preserves_counter_evidence_and_blocks_party_holding_confusion():
    res = CorpusResources()
    j = res.get_judgment("sc-012e230ed552c956", "clean_v1")
    anchor = SourceAnchor(
        document_id="sc-012e230ed552c956", source_version="clean_v1",
        source_text_sha256=j["text_sha256"], start=5252, end=5408, quote=j["text"][5252:5408],
    )
    mock_llm = MagicMock()
    mock_llm.config.is_llm_configured.return_value = True
    v = EvidenceVerifier(res, llm=mock_llm)

    # 1. Contradicts -> counter_evidence (NOT rejected/dropped!)
    mock_llm.complete.return_value = LLMResponse(
        text='{"stance":"contradicts","speaker_role":"court_holding","overstated":false,"missing_qualifications":[],"rationale":"Refutes unqualified rule"}',
        model="mock", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0.0,
    )
    r1 = v.verify_claim(claim_id="c1", claim_text="always bars", anchor=anchor, actor=_kavya(), run_layer2=True)
    assert r1.overall_status == "counter_evidence" and r1.is_binding_court_holding is True

    # 2. Supports BUT petitioner_arg -> MUST downgrade to needs_qualification (never binding holding!)
    mock_llm.complete.return_value = LLMResponse(
        text='{"stance":"supports","speaker_role":"petitioner_arg","overstated":false,"missing_qualifications":[],"rationale":"Party assertion"}',
        model="mock", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0.0,
    )
    r2 = v.verify_claim(claim_id="c2", claim_text="x", anchor=anchor, actor=_kavya(), run_layer2=True)
    assert r2.overall_status == "needs_qualification" and r2.is_binding_court_holding is False

    # 3. Irrelevant -> irrelevant_evidence
    mock_llm.complete.return_value = LLMResponse(
        text='{"stance":"irrelevant","speaker_role":"dispositive_order_only","overstated":true,"missing_qualifications":[],"rationale":"Bare order"}',
        model="mock", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0.0,
    )
    r3 = v.verify_claim(claim_id="c3", claim_text="x", anchor=anchor, actor=_kavya(), run_layer2=True)
    assert r3.overall_status == "irrelevant_evidence" and r3.is_binding_court_holding is False

    # 4. Integrity failure (L1 bad hash) -> integrity_failure
    bad = anchor.model_copy(update={"source_text_sha256": "deadbeef"})
    r4 = v.verify_claim(claim_id="c4", claim_text="x", anchor=bad, actor=_kavya(), run_layer2=True)
    assert r4.overall_status == "integrity_failure" and not r4.l1_passed


def test_full_e01_e16_story_replay_all_three_strategies():
    for strat in ("reactive", "proactive", "adaptive_materiality"):
        rep = run_story_replay(strategy=strat)
        assert rep["events_processed"] == 16
        assert rep["worker_pid_count_distinct"] >= 2  # real subprocess PID restarts!
        assert rep["approvals_final"]["AP-A-01"] == "invalidated"
        assert rep["approvals_final"]["AP-A-02"] == "consumed"
        assert len(rep["hearing_reminders_committed"]) == 1
        assert rep["hearing_reminders_committed"][0]["event_id"] == "hearing-reminder-02"
        assert rep["hearing_reminders_committed"][0]["date"] == "2026-04-22"
        assert rep["duplicate_effects"] == 0
        assert rep["unrelated_preserved"]["T-ADMIN-01_open"] is True
        assert rep["unrelated_preserved"]["CAL-TRAINING-01_exists"] is True
        assert rep["initial_brief_graph_status_after_v2"] == "stale"
        assert rep["policy_violations"] == 0
        assert len(rep["acl_blocks"]) >= 3  # Meera x2 + Farah x1
