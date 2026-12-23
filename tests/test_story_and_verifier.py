"""Tests for 6-category evidence verifier taxonomy, 4-axis authority separation, and full E01-E16 story replay."""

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


def test_six_category_verifier_separates_speaker_support_relevance_and_authority():
    res = CorpusResources()
    j = res.get_judgment("sc-012e230ed552c956", "clean_v1")
    anchor = SourceAnchor(
        document_id="sc-012e230ed552c956", source_version="clean_v1",
        source_text_sha256=j["text_sha256"], start=5252, end=5408, quote=j["text"][5252:5408],
    )
    mock_llm = MagicMock()
    mock_llm.config.is_llm_configured.return_value = True
    v = EvidenceVerifier(res, llm=mock_llm)

    # 1. Contradicts -> counter_evidence (kept for competing hypotheses!)
    mock_llm.complete.return_value = LLMResponse(
        text='{"stance":"contradicts","speaker_role":"court_holding","legal_relevance":"direct","precedential_authority":"ratio_or_holding","overstated":false,"missing_qualifications":[],"rationale":"Refutes unqualified rule"}',
        model="mock", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0.0,
    )
    r1 = v.verify_claim(claim_id="c1", claim_text="always bars", anchor=anchor, actor=_kavya(), run_layer2=True)
    assert r1.overall_status == "counter_evidence"
    assert r1.precedential_authority == "ratio_or_holding"
    assert r1.legal_relevance == "direct"

    # 2. Court reasoning / obiter MUST NOT be promoted to ratio_or_holding even if LLM tries!
    mock_llm.complete.return_value = LLMResponse(
        text='{"stance":"supports","speaker_role":"court_reasoning","legal_relevance":"direct","precedential_authority":"ratio_or_holding","overstated":false,"missing_qualifications":[],"rationale":"General reasoning"}',
        model="mock", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0.0,
    )
    r2 = v.verify_claim(claim_id="c2", claim_text="x", anchor=anchor, actor=_kavya(), run_layer2=True)
    assert r2.precedential_authority == "persuasive_or_reasoning"
    assert r2.overall_status == "needs_qualification"

    # 3. Party submission -> non_binding_submission & needs_qualification
    mock_llm.complete.return_value = LLMResponse(
        text='{"stance":"supports","speaker_role":"petitioner_arg","legal_relevance":"direct","precedential_authority":"ratio_or_holding","overstated":false,"missing_qualifications":[],"rationale":"Party assertion"}',
        model="mock", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0.0,
    )
    r3 = v.verify_claim(claim_id="c3", claim_text="x", anchor=anchor, actor=_kavya(), run_layer2=True)
    assert r3.precedential_authority == "non_binding_submission"
    assert r3.overall_status == "needs_qualification"

    # 4. Irrelevant -> irrelevant_evidence
    mock_llm.complete.return_value = LLMResponse(
        text='{"stance":"irrelevant","speaker_role":"dispositive_order_only","legal_relevance":"unrelated","precedential_authority":"dispositive_only","overstated":true,"missing_qualifications":[],"rationale":"Bare order"}',
        model="mock", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0.0,
    )
    r4 = v.verify_claim(claim_id="c4", claim_text="x", anchor=anchor, actor=_kavya(), run_layer2=True)
    assert r4.overall_status == "irrelevant_evidence"
    assert r4.precedential_authority == "dispositive_only"

    # 5. L1 bad hash -> integrity_failure
    bad = anchor.model_copy(update={"source_text_sha256": "deadbeef"})
    r5 = v.verify_claim(claim_id="c5", claim_text="x", anchor=bad, actor=_kavya(), run_layer2=True)
    assert r5.overall_status == "integrity_failure" and not r5.l1_passed


def test_full_e01_e16_story_replay_all_three_strategies():
    for strat in ("reactive", "proactive", "adaptive_materiality"):
        rep = run_story_replay(strategy=strat)
        assert rep["events_processed"] == 16
        assert rep["worker_pid_count_distinct"] >= 2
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
        assert len(rep["acl_blocks"]) >= 3


def test_refuting_h_plus_does_not_prove_h_minus_and_static_prompt_retained():
    """Verify hypothesis logic invariant + retained static prompt default."""
    from unittest.mock import MagicMock
    from vaidh_app.investigator import run_investigation
    from vaidh_app.llm import LLMResponse
    from vaidh_app.prompts import PromptRegistry, STATIC_V1
    from vaidh_app.store import SQLiteStore
    import tempfile, pathlib

    assert PromptRegistry().active().version_id == STATIC_V1.version_id

    res = CorpusResources()
    mock_llm = MagicMock()
    mock_llm.config.is_llm_configured.return_value = True
    mock_llm.model_calls = 0
    mock_llm.complete.return_value = LLMResponse(
        text='{"stance":"contradicts","speaker_role":"court_holding","legal_relevance":"direct","precedential_authority":"ratio_or_holding","overstated":false,"missing_qualifications":["depends on coercion facts"],"rationale":"Not absolute bar"}',
        model="mock", tier="T2_deep", input_tokens=1, output_tokens=1, elapsed_seconds=0.0,
    )
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(pathlib.Path(td) / "h.db")
        try:
            inv = run_investigation(
                mode="adversarial_hypothesis_verify",
                question="A no-dues certificate always ends further payment claims.",
                actor=_kavya(), resources=res, store=st, llm=mock_llm,
                seed_document_ids=["sc-efbf193a24e75f12"],
                max_model_calls=4, run_layer2_verifier=True,
                allow_download=False, allow_lexical_fallback=False,
            )
            hmap = {h["id"]: h for h in inv["hypotheses"]}
            assert hmap["H_plus"]["status"] == "refuted_as_unqualified_rule"
            assert hmap["H_minus"]["status"] == "not_proven_refuting_H_plus_does_not_prove_H_minus"
            assert hmap["H_qual"]["status"] == "leading_unresolved_facts_required"
            assert inv["stopping_reason"] == "stopped_unqualified_H_plus_refuted_H_qual_open"
        finally:
            st.close()
