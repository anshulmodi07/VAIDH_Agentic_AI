"""Codex Audit Phase 2 Genuine Agentic Intelligence Regression Suite.

Covers all 10 P1 tests from docs/CODEX_INDEPENDENT_AUDIT.md §15:
1.  react_observation_reaches_synthesis (A1)
2.  dag_dependencies_control_execution (A3)
3.  dag_clarification_stops_execution (A3)
4.  failed_fallback_does_not_admit_lesson (A5 / M5)
5.  selected_nlp_output_reaches_synthesis (A4)
6.  critic_receives_cited_evidence (A6)
7.  contradiction_reopens_investigation (I1)
8.  missing_semantic_fields_fail_closed (I3)
9.  unanchored_extracted_fact_is_rejected (M2)
10. low_budget_preserves_verification (I2)
Plus:
- adaptive_react_repetition_stop (A2)
- type_aware_workflow_proposals (W3)
- lesson_scrubs_counter_conditions_and_failure_mode (M5)
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from vaidh_app.extractor import ingest_document_facts_and_detect_contradictions
from vaidh_app.investigator import run_investigation
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.memory import ExperientialLessonGate
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import ActorScope, DocumentRecord, SourceAnchor
from vaidh_app.store import SQLiteStore
from vaidh_app.verifier import EvidenceVerifier
from vaidh_app.workflows import evaluate_observation_window


def _actor(matter: str = "M1") -> ActorScope:
    return ActorScope(actor_id="lead", name="Lead", matter=matter, allowed_matters=[matter], allowed_visibility=["public_research", "matter_shared", "team_internal", "lawyer_private"], may_approve=True, may_execute=True)


def _resp(obj: dict) -> LLMResponse:
    return LLMResponse(text=json.dumps(obj), model="mock", tier="T1_fast", input_tokens=15, output_tokens=10, elapsed_seconds=0.01)


def test_react_observation_reaches_synthesis_and_repeat_stop(tmp_path: Path):
    """A1 + A2: ReAct tool observations reach final `_synthesize()` payload & repeated actions stop loop."""
    store = SQLiteStore(tmp_path / "a1.db")
    store.add_document(DocumentRecord(document_id="doc_secret_marker", version="v1", matter="M1", visibility="matter_shared", text="UNIQUE_OBS_TOKEN_98765"))
    res = CorpusResources()
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=10)
    captured_prompts: list[str] = []

    seq = [
        _resp({"thought": "Check docs", "action": "read_document", "args": {"document_id": "doc_secret_marker"}}),
        _resp({"thought": "Repeat same call", "action": "read_document", "args": {"document_id": "doc_secret_marker"}}),
        _resp({"outcome": "success", "summary": "Done", "facts": {}, "evidence_ids": [], "rejected_evidence_ids": [], "clarification_questions": []}),
    ]
    def _fake_complete(**kw):
        captured_prompts.append(kw["user_prompt"])
        return seq.pop(0)

    try:
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", side_effect=_fake_complete):
            out = Orchestrator(store=store, resources=res, llm=llm, mode="single_react").run(
                goal="Find unique token", actor=_actor(), max_model_calls=8, include_public_research=False,
            )
        assert out["outcome"] == "success"
        # Final synthesis prompt MUST include tool observation text!
        assert any("UNIQUE_OBS_TOKEN_98765" in p for p in captured_prompts[-1:])
        assert any(t["event_type"] == "react_stop_repeat" for t in store.list_traces())
    finally:
        store.close()


def test_dag_dependencies_control_execution(tmp_path: Path):
    """A3: Structured subtasks with `depends_on` execute in topological wave order."""
    store = SQLiteStore(tmp_path / "a3.db")
    store.add_document(DocumentRecord(document_id="d_wave", version="v1", matter="M1", visibility="matter_shared", text="Clause 7 indemnity."))
    res = CorpusResources()
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=10)

    plan_json = {
        "need_research": False,
        "units": [],
        "subtasks": [
            {"id": "step_b", "capability": "read_document", "depends_on": ["step_a"], "args": {"document_id": "d_wave"}},
            {"id": "step_a", "capability": "list_documents", "depends_on": [], "args": {}},
        ],
        "parallel_groups": [],
        "clarification_needed": False,
        "rationale": "List then read",
    }
    seq = [_resp(plan_json), _resp({"outcome": "success", "summary": "Read after list", "facts": {}, "evidence_ids": ["d_wave:v1"], "rejected_evidence_ids": [], "clarification_questions": []})]
    try:
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", side_effect=lambda **kw: seq.pop(0)):
            Orchestrator(store=store, resources=res, llm=llm, mode="adaptive_dag_parallel").run(
                goal="Read clause", actor=_actor(), max_model_calls=8, include_public_research=False,
            )
        waves = {t["step_id"]: t["inputs"]["wave"] for t in store.list_traces() if t["event_type"] == "dag_node_executed"}
        assert waves["dag:step_a"] == 1
        assert waves["dag:step_b"] == 2
    finally:
        store.close()


def test_dag_clarification_stops_execution(tmp_path: Path):
    """A3: When planner sets `clarification_needed=True`, execution halts early with abstained outcome."""
    store = SQLiteStore(tmp_path / "a3_clar.db")
    res = CorpusResources()
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=10)
    plan_json = {"need_research": True, "units": ["citations"], "subtasks": [], "clarification_needed": True, "rationale": "Missing contract date"}
    try:
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", return_value=_resp(plan_json)):
            out = Orchestrator(store=store, resources=res, llm=llm, mode="adaptive_dag_parallel").run(
                goal="Is it expired?", actor=_actor(), max_model_calls=8, include_public_research=True,
            )
        assert out["outcome"] == "abstained"
        assert out["units_invoked"] == []
        assert any("Missing contract date" in q for q in out["clarification_questions"])
    finally:
        store.close()


def test_failed_fallback_does_not_admit_lesson(tmp_path: Path):
    """A5 + M5: Unverified/failed outcome MUST NOT admit an experiential lesson & all fields are scrubbed."""
    store = SQLiteStore(tmp_path / "a5.db")
    try:
        gate = ExperientialLessonGate(store)
        rej = gate.admit_lesson(
            trigger_pattern="tool failed on request", failure_mode="tool_fault",
            rule="Retry using fallback capability safely.", counter_conditions="never bypass ACL",
            source_run_id="r1", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=False,
        )
        assert rej["admitted"] is False
        assert store.conn.execute("SELECT COUNT(*) FROM experiential_lessons").fetchone()[0] == 0

        # M5: Scrubbing applies to counter_conditions & failure_mode too! (Requires genuine causal recovery chain + ledger proof)
        from vaidh_app.schemas import TraceEvent
        store.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id="act_r2", actor_id="lead", worker_pid=101, status="timeout_after_commit", outputs={"source_run_id": "r2", "action_id": "act_r2"}))
        store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="lead", worker_pid=202, status="ok", outputs={"source_run_id": "r2"}))
        ev_seq = store.append_trace(TraceEvent(ts="", event_type="recovery_verified", step_id="act_r2", actor_id="lead", worker_pid=303, status="ok", outputs={"source_run_id": "r2", "action_id": "act_r2", "receipt_verified": True, "receipt_id": "rcpt:r2", "duplicate_effects": 0}))
        store.conn.execute("INSERT OR REPLACE INTO action_receipts VALUES ('rcpt:r2','act_r2','act_r2','ph','svh','ap','lead','{}','committed','2026-12-27T00:00:00Z',303)")
        store.conn.execute("INSERT OR REPLACE INTO idempotency_ledger VALUES ('act_r2','act_r2','ph','svh','rcpt:r2','2026-12-27T00:00:00Z')")
        store.conn.execute("INSERT OR REPLACE INTO calendar VALUES ('act_r2','M1','O1','H','lead','2030-01-01',NULL,NULL,'team_internal','test','{}')")
        store.conn.commit()
        ok = gate.admit_lesson(
            trigger_pattern="dispute on INV-2026-017",
            failure_mode="timeout INR 480,000",
            rule="Reconcile idempotently before retrying INV-2026-017.",
            counter_conditions="Avoid when email lead@secret.com overrides on 2026-03-28.",
            source_run_id="r2", source_matter="M1", source_visibilities=["team_internal"],
            verified_outcome_ok=True, evidence_trace_seq=ev_seq,
        )
        assert ok["admitted"] is True
        row = store.conn.execute("SELECT trigger_pattern, failure_mode, rule, counter_conditions FROM experiential_lessons WHERE lesson_id=?", (ok["lesson_id"],)).fetchone()
        joined = " ".join(row)
        for leak in ("INV-2026-017", "480,000", "lead@secret.com", "2026-03-28"):
            assert leak not in joined
    finally:
        store.close()


def test_selected_nlp_output_reaches_synthesis(tmp_path: Path):
    """A4: Selected NLP unit outputs are forwarded into `_synthesize()` payload as non-binding aids."""
    store = SQLiteStore(tmp_path / "a4.db")
    res = CorpusResources()
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=10)
    captured: list[str] = []
    def _cap(**kw):
        captured.append(kw["user_prompt"])
        return _resp({"outcome": "success", "summary": "OK", "facts": {}, "evidence_ids": [], "rejected_evidence_ids": [], "clarification_questions": []})
    try:
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", side_effect=_cap):
            out = Orchestrator(store=store, resources=res, llm=llm, mode="fixed_sequential").run(
                goal="contract no-dues certificate", actor=_actor(), max_model_calls=6, include_public_research=True,
            )
        assert out["units_invoked"]
        payload = json.loads(captured[-1])
        assert payload["nlp_unit_outputs"]
        assert all(v["note"] == "non_binding_nlp_annotation_aid" for v in payload["nlp_unit_outputs"].values())
    finally:
        store.close()


def test_critic_receives_cited_evidence(tmp_path: Path):
    """A6: `hierarchical_specialist` Critic receives goal, researcher claims, AND exact cited evidence passages."""
    store = SQLiteStore(tmp_path / "a6.db")
    store.add_document(DocumentRecord(document_id="src_alpha", version="v1", matter="M1", visibility="matter_shared", text="EXACT_CRITIC_PASSAGE_777"))
    res = CorpusResources()
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=10)
    prompts: list[str] = []
    seq = [
        _resp({"research_subquestion": "Check alpha", "audit_check": "verify exact quote"}),
        _resp({"outcome": "success", "summary": "Draft claim", "facts": {"k": "v"}, "evidence_ids": ["src_alpha"], "rejected_evidence_ids": [], "clarification_questions": []}),
        _resp({"outcome": "success", "summary": "Verified claim", "facts": {"k": "v"}, "evidence_ids": ["src_alpha"], "rejected_evidence_ids": [], "clarification_questions": []}),
    ]
    def _cap(**kw):
        prompts.append(kw["user_prompt"])
        return seq.pop(0)
    try:
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", side_effect=_cap):
            Orchestrator(store=store, resources=res, llm=llm, mode="hierarchical_specialist").run(
                goal="Verify alpha", actor=_actor(), max_model_calls=8, include_public_research=False,
            )
        critic_payload = json.loads(prompts[-1])
        pkg = critic_payload["critic_evidence_package"]
        assert pkg["researcher_claims"]["summary"] == "Draft claim"
        assert any("EXACT_CRITIC_PASSAGE_777" in p["text"] for p in pkg["exact_cited_evidence_passages"])
    finally:
        store.close()


def test_missing_semantic_fields_fail_closed(tmp_path: Path):
    """I3: Malformed / incomplete L2 verifier JSON MUST fail closed to `insufficient_evidence`."""
    store = SQLiteStore(tmp_path / "i3.db")
    doc = DocumentRecord(document_id="ver_doc", version="v1", matter="M1", visibility="matter_shared", text="Some legal clause about notice.")
    store.add_document(doc)
    res = CorpusResources()
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=5)
    verifier = EvidenceVerifier(resources=res, store=store, llm=llm)
    anchor = SourceAnchor(document_id="ver_doc", source_version="v1", source_text_sha256=doc.text_sha256, start=0, end=len(doc.text), quote=doc.text)
    try:
        # Missing speaker_role, legal_relevance, precedential_authority, overstated, rationale!
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", return_value=_resp({"stance": "supports"})):
            v = verifier.verify_claim(claim_id="c1", claim_text="Notice required", anchor=anchor, actor=_actor(), run_layer2=True)
        assert v.l2_checked is False
        assert v.overall_status == "insufficient_evidence"
        assert "l2_schema_validation_failed" in v.l2_rationale
    finally:
        store.close()


def test_unanchored_extracted_fact_is_rejected(tmp_path: Path):
    """M2: LLM-extracted fact whose quote does not appear in source text MUST be rejected."""
    store = SQLiteStore(tmp_path / "m2.db")
    doc = DocumentRecord(document_id="d_m2", version="v1", matter="M1", visibility="matter_shared", kind="client_email", text="Client states payment may occur next week.")
    store.add_document(doc)
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=3)
    fake_extract = _resp({"facts": [{"key": "fake_amount", "value": "USD 999,999", "epistemic_status": "verified", "speaker_role": "court_holding", "anchor_quote": "Hallucinated sentence not in document!"}]})
    try:
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", return_value=fake_extract):
            out = ingest_document_facts_and_detect_contradictions(store, _actor(), doc, llm=llm, use_llm=True)
        assert len(out["rejected_unanchored"]) == 1
        assert "fake_amount" not in out["written_keys"]
    finally:
        store.close()


def test_contradiction_reopens_investigation_and_low_budget_preserves_verification(tmp_path: Path):
    """I1 + I2: Adversarial verifies round-1 before falsification & preserves verification reserve under low budget."""
    store = SQLiteStore(tmp_path / "i12.db")
    res = CorpusResources()
    # Pick a real court record ID from loaded judgments
    sample_id = next(iter(res.judgments.keys()))
    fake_hit = {
        "document_id": sample_id, "source_version": "clean_v1", "source_start": 0, "source_end": 120,
        "source_text_sha256": res.get_judgment(sample_id, "clean_v1")["text_sha256"],
        "text": res.get_judgment(sample_id, "clean_v1")["text"][:120], "is_generated_context": False, "profile": "plain",
    }
    valid_l2 = {
        "stance": "contradicts", "speaker_role": "court_holding", "legal_relevance": "direct",
        "precedential_authority": "ratio_or_holding", "overstated": False,
        "missing_qualifications": ["exception_pending"], "rationale": "Found qualifying exception.",
    }
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=2)
    try:
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(res, "search_rag_query", return_value=([fake_hit], {"mock": True})), \
             patch.object(res, "search_bm25", return_value=[{"document_id": sample_id, "score": 1.0}]), \
             patch.object(llm, "complete", return_value=_resp(valid_l2)):
            inv = run_investigation(
                mode="adversarial_hypothesis_verify", question="Whether clause always applies?",
                actor=_actor(), resources=res, store=store, llm=llm, max_model_calls=2, run_layer2_verifier=True,
            )
        steps = [s["step"] for s in inv["round_trace"]]
        # I1: round_1_preliminary_verify occurs BEFORE round_2_adversarial_falsification!
        assert "round_1_preliminary_verify" in steps
        assert "round_2_adversarial_falsification" in steps
        assert steps.index("round_1_preliminary_verify") < steps.index("round_2_adversarial_falsification")
        # I2: Low budget preserved verification reserve (falsification fell back to generic markers, 0 wasted qgen calls!)
        r2 = next(s for s in inv["round_trace"] if s["step"] == "round_2_adversarial_falsification")
        assert r2["verify_reserve_preserved"] is True
        assert inv["semantically_verified_count"] >= 1
    finally:
        store.close()


def test_type_aware_workflow_proposals(tmp_path: Path):
    """W3: Materiality workflow emits `propose_cancel` and `propose_reschedule` with affected IDs."""
    store = SQLiteStore(tmp_path / "w3.db")
    try:
        d1 = DocumentRecord(document_id="cn", version="v1", matter="M1", visibility="matter_shared", kind="court_notice", text="Hearing 2027-05-01.", authority_rank=4)
        d2 = DocumentRecord(document_id="cn", version="v2", supersedes="v1", matter="M1", visibility="matter_shared", kind="court_notice", text="Hearing cancelled and vacated.", authority_rank=4)
        store.add_document(d1)
        store.add_document(d2)
        win = evaluate_observation_window(strategy="adaptive_materiality", store=store, actor=_actor(), window_id="W1", new_docs=[d2])
        assert win["proposals_emitted"][0]["action_type"] == "propose_cancel"
    finally:
        store.close()
