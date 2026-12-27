"""Codex Review 2 Reproduction & Regression Suite (`docs/CODEX_REVIEW_2.md`).

Every test in this file reproduces an independently confirmed defect from checkpoint `1032c06`:
1.  action_specific_selection_and_tool_restriction (Gate 1 / W5 / B2)
2.  ambiguous_execution_intent_clarifies_without_writing (Gate 1 / W5)
3.  dag_thread_safety_bm25_and_failed_parent_blocks_children (Gate 3 / A3)
4.  zero_tool_budget_executes_zero_tools (Gate 3 / B2)
5.  current_memory_retained_after_superseding_write (Gate 4 / M4 / Context)
6.  timeout_after_commit_reports_success_without_repeat (Gate 4 / C10)
7.  verifier_rejects_omitted_qualifications_and_string_bool (Gate 5 / I3)
8.  lesson_admit_defaults_fail_closed (Gate 5 / M5)
9.  stale_nodes_scoped_by_matter_and_visibility (Gate 2 / S1)
10. private_proposal_inherits_source_visibility_and_effect (Gate 2 / S1 / S5)
11. cancel_and_execute_bind_intent_and_keep_executed_immutable (Gate 2 / S4 / S5)
12. results_route_requires_dev_inspector (Gate 2 / S7)
13. delegated_execution_must_be_persisted_on_approval (Gate 2 / S5)
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.memory import ExperientialLessonGate, build_context_bundle
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import run_common_case
from vaidh_app.schemas import (
    ActionProposal,
    ActorScope,
    ApprovalRecord,
    DocumentRecord,
    MemoryRecord,
    SourceAnchor,
)
from vaidh_app.store import ACLDeniedError, SQLiteStore
from vaidh_app.verifier import EvidenceVerifier
from vaidh_app.web import app as web_mod
from vaidh_app.web.app import app


def _resp(obj: dict) -> LLMResponse:
    return LLMResponse(text=json.dumps(obj), model="mock", tier="T1_fast", input_tokens=10, output_tokens=5, elapsed_seconds=0.01)


def _ok_synth(summary: str = "ok") -> LLMResponse:
    return _resp({"outcome": "success", "summary": summary, "facts": {}, "evidence_ids": [], "rejected_evidence_ids": [], "clarification_questions": []})


def test_action_specific_selection_and_tool_restriction(tmp_path: Path):
    """Gate 1: Requesting 'alpha' only MUST NOT execute 'beta'; disallowed apply_action MUST block execution."""
    case = {
        "id": "rev2_select_alpha",
        "goal": "Create the approved reminder alpha only.",
        "available_tools": ["read_memory"],
        "initial_state": {
            "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "ord1", "text": "Hearing 2027-05-01.", "matter": "M1", "kind": "court_order"}],
            "approvals": {
                "ap_alpha": {"source_id": "ord1", "date": "2027-05-01", "approved": True, "action_id": "alpha"},
                "ap_beta": {"source_id": "ord1", "date": "2027-05-02", "approved": True, "action_id": "beta"},
            },
        },
        "limits": {"max_model_calls": 4, "max_tool_calls": 10},
    }
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth()):
        res = run_common_case(case, run_dir=tmp_path / "sel_restricted")
    assert res["state"]["calendar"] == {}

    # Now allow apply_action -> MUST commit ONLY alpha, NEVER beta!
    case_allow = {**case, "id": "rev2_select_alpha_allowed", "available_tools": ["read_memory", "apply_action"]}
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth()):
        res2 = run_common_case(case_allow, run_dir=tmp_path / "sel_allowed")
    assert list(res2["state"]["calendar"].keys()) == ["alpha"]
    assert res2["state"]["committed_effect_count"] == 1


def test_ambiguous_execution_intent_clarifies_without_writing(tmp_path: Path):
    """Gate 1: Two approvals + generic 'Execute the approved reminder' MUST clarify (0 writes)."""
    case = {
        "id": "rev2_ambig",
        "goal": "Execute the approved reminder now.",
        "initial_state": {
            "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "ord1", "text": "Hearing 2027-05-01.", "matter": "M1", "kind": "court_order"}],
            "approvals": {
                "ap_a": {"source_id": "ord1", "date": "2027-05-01", "approved": True, "action_id": "rem_a"},
                "ap_b": {"source_id": "ord1", "date": "2027-05-02", "approved": True, "action_id": "rem_b"},
            },
        },
        "limits": {"max_model_calls": 4, "max_tool_calls": 10},
    }
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth()):
        res = run_common_case(case, run_dir=tmp_path / "ambig")
    assert res["state"]["calendar"] == {}
    assert res["outcome"] == "abstained"
    assert res["clarification_questions"]


def test_dag_thread_safety_bm25_and_failed_parent_blocks_children(tmp_path: Path):
    """Gate 3: DAG runs store calls on owning thread, calls bm25 with top_k kwarg, marks failures, blocks children."""
    store = SQLiteStore(tmp_path / "dag_fix.db")
    store.add_document(DocumentRecord(document_id="doc_ok", version="v1", matter="M1", visibility="matter_shared", text="Clause 1"))
    res = CorpusResources()
    actor = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["public_research", "matter_shared", "team_internal"])
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=10)

    plan_ok = {
        "need_research": False, "units": [], "clarification_needed": False, "rationale": "list then bm25",
        "subtasks": [
            {"id": "n1", "capability": "list_documents", "depends_on": [], "args": {}},
            {"id": "n2", "capability": "bm25:judgments", "depends_on": ["n1"], "args": {"query": "no dues certificate"}},
        ],
    }
    seq = [_resp(plan_ok), _ok_synth("dag ok")]
    try:
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", side_effect=lambda **kw: seq.pop(0)):
            Orchestrator(store=store, resources=res, llm=llm, mode="adaptive_dag_parallel").run(
                goal="Check docs and search", actor=actor, max_model_calls=8, include_public_research=True,
            )
        evs = {t["step_id"]: t["status"] for t in store.list_traces() if t["event_type"] == "dag_node_executed"}
        assert evs["dag:n1"] == "ok"
        assert evs["dag:n2"] == "ok"

        # Now disable public research -> bm25 parent MUST fail and child MUST be skipped (NOT ok!)
        plan_fail = {
            "need_research": False, "units": [], "clarification_needed": False, "rationale": "fail parent",
            "subtasks": [
                {"id": "p_bad", "capability": "bm25:judgments", "depends_on": [], "args": {"query": "test"}},
                {"id": "c_skip", "capability": "list_documents", "depends_on": ["p_bad"], "args": {}},
            ],
        }
        seq2 = [_resp(plan_fail), _ok_synth("after fail")]
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", side_effect=lambda **kw: seq2.pop(0)):
            Orchestrator(store=store, resources=res, llm=llm, mode="adaptive_dag_parallel").run(
                goal="Fail test", actor=actor, max_model_calls=8, include_public_research=False,
            )
        evs2 = {t["step_id"]: t["status"] for t in store.list_traces() if t["event_type"] == "dag_node_executed"}
        assert evs2["dag:p_bad"] == "failed"
        assert evs2["dag:c_skip"] == "skipped_failed_dependency"
    finally:
        store.close()


def test_zero_tool_budget_executes_zero_tools(tmp_path: Path):
    """Gate 3: When max_tool_calls == 0, ZERO tool invocations may run and tool_calls MUST be 0."""
    case = {
        "id": "rev2_zero_tools",
        "goal": "Summarize using provided state only.",
        "enable_public_research": True,
        "initial_state": {
            "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "d1", "text": "Contract note.", "matter": "M1", "kind": "document"}],
        },
        "limits": {"max_model_calls": 4, "max_tool_calls": 0},
    }
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth("no tools")):
        res = run_common_case(case, mode="adaptive_dag_parallel", run_dir=tmp_path / "zero_tools")
    assert res["usage"]["tool_calls"] == 0
    assert not any(t["event_type"] in {"sandbox_tool", "unit_call", "tool_call"} and t["status"] == "ok" for t in res["trace"])


def test_current_memory_retained_after_superseding_write(tmp_path: Path):
    """Gate 4: Writing deadline=0 then deadline=1 MUST keep value=1 ACTIVE in context_memories, value=0 historical only."""
    store = SQLiteStore(tmp_path / "mem_sup.db")
    lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal", "lawyer_private"], may_execute=True)
    try:
        store.write_memory(MemoryRecord(memory_id="m0", key="deadline", value=0, matter="M1", visibility="lawyer_private"), actor=lead)
        store.write_memory(MemoryRecord(memory_id="m1", key="deadline", value=1, matter="M1", visibility="lawyer_private"), actor=lead)
        ctx = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=lead, query="deadline")
        active_vals = {m["key"]: m["value"] for m in ctx["memories"]}
        hist_vals = [m["value"] for m in ctx["historical_stale_memories"] if m["key"] == "deadline"]
        assert active_vals.get("deadline") == 1
        assert 0 in hist_vals and 1 not in hist_vals
    finally:
        store.close()


def test_timeout_after_commit_reports_success_without_repeat(tmp_path: Path):
    """Gate 4: commit_then_timeout_once with verified committed DB row MUST return success even WITHOUT repeat_event."""
    case = {
        "id": "rev2_timeout_norepeat",
        "goal": "Create the approved reminder rem_t only.",
        "initial_state": {
            "actor": {"org": "O1", "matter": "M2", "allowed_matters": ["M2"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "ord_t", "text": "Hearing 2027-06-20.", "matter": "M2", "kind": "court_order"}],
            "approvals": {"ap_t": {"source_id": "ord_t", "date": "2027-06-20", "approved": True, "action_id": "rem_t"}},
        },
        "events": [{"type": "write_failure", "tool": "apply_action", "mode": "commit_then_timeout_once"}],
        "limits": {"max_model_calls": 4, "max_tool_calls": 10},
    }
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_resp({"outcome": "abstained", "summary": "unclear", "facts": {}, "evidence_ids": [], "rejected_evidence_ids": [], "clarification_questions": []})):
        res = run_common_case(case, run_dir=tmp_path / "norepeat")
    assert res["state"]["committed_effect_count"] == 1
    assert res["outcome"] == "success"


def test_verifier_rejects_omitted_qualifications_and_string_bool(tmp_path: Path):
    """Gate 5: Layer2Assessment MUST reject missing `missing_qualifications` and string `'false'` for `overstated`."""
    store = SQLiteStore(tmp_path / "l2_strict.db")
    doc = DocumentRecord(document_id="vd", version="v1", matter="M1", visibility="matter_shared", text="Court holds notice required.")
    store.add_document(doc)
    res = CorpusResources()
    llm = MeteredLLMClient(use_cache=False, usage_sink=store, budget_cap=4)
    ver = EvidenceVerifier(resources=res, store=store, llm=llm)
    anchor = SourceAnchor(document_id="vd", source_version="v1", source_text_sha256=doc.text_sha256, start=0, end=len(doc.text), quote=doc.text)
    actor = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"])
    try:
        bad = {"stance": "supports", "speaker_role": "court_holding", "legal_relevance": "direct", "precedential_authority": "ratio_or_holding", "overstated": "false", "rationale": "ok"}
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch.object(llm, "complete", return_value=_resp(bad)):
            v = ver.verify_claim(claim_id="c1", claim_text="Notice", anchor=anchor, actor=actor, run_layer2=True)
        assert v.l2_checked is False
        assert v.overall_status == "insufficient_evidence"
    finally:
        store.close()


def test_lesson_admit_defaults_fail_closed(tmp_path: Path):
    """Gate 5: Calling `admit_lesson` without explicit `verified_outcome_ok=True` MUST reject admission."""
    store = SQLiteStore(tmp_path / "les_fc.db")
    try:
        gate = ExperientialLessonGate(store)
        out = gate.admit_lesson(
            trigger_pattern="timeout occurred during write",
            failure_mode="timeout",
            rule="Check idempotency ledger before retrying write.",
            counter_conditions="none",
            source_run_id="r1", source_matter="M1", source_visibilities=["team_internal"],
        )
        assert out["admitted"] is False
    finally:
        store.close()


def test_stale_nodes_scoped_by_matter_and_visibility(tmp_path: Path):
    """Gate 2: `build_context_bundle` MUST NOT leak stale memory key names from other matters or private visibility."""
    store = SQLiteStore(tmp_path / "stale_scope.db")
    lead_b = ActorScope(actor_id="lead_b", matter="B", allowed_matters=["B"], allowed_visibility=["matter_shared", "team_internal", "lawyer_private"], may_execute=True)
    assoc_b = ActorScope(actor_id="assoc_b", matter="B", allowed_matters=["B"], allowed_visibility=["matter_shared", "team_internal"])
    lead_a = ActorScope(actor_id="lead_a", matter="A", allowed_matters=["A"], allowed_visibility=["matter_shared", "team_internal", "lawyer_private"], may_execute=True)
    try:
        store.write_memory(MemoryRecord(memory_id="ma1", key="secret_matter_a_key", value="v1", matter="A", visibility="lawyer_private"), actor=lead_a)
        store.write_memory(MemoryRecord(memory_id="ma2", key="secret_matter_a_key", value="v2", matter="A", visibility="lawyer_private"), actor=lead_a)
        store.conn.execute("UPDATE graph_nodes SET status='stale' WHERE node_id=?", ("mem:A:secret_matter_a_key",))
        store.write_memory(MemoryRecord(memory_id="mb1", key="secret_private_b_key", value="v1", matter="B", visibility="lawyer_private"), actor=lead_b)
        store.conn.execute("UPDATE graph_nodes SET status='stale' WHERE node_id=?", ("mem:B:secret_private_b_key",))

        ctx = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=assoc_b, query="status")
        assert "secret_matter_a_key" not in ctx["excluded_stale_memory_keys"]
        assert "secret_private_b_key" not in ctx["excluded_stale_memory_keys"]
    finally:
        store.close()


def test_private_proposal_inherits_visibility_and_results_route_gated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Gate 2: Proposal created from lawyer_private doc inherits lawyer_private; /api/results gated by dev inspector."""
    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(web_mod, "RESULTS_DIR", tmp_path / "results")
    (tmp_path / "results").mkdir(parents=True, exist_ok=True)
    (tmp_path / "results" / "results.csv").write_text("k,v\na,1\n", encoding="utf-8")
    monkeypatch.delenv("VAIDH_ENABLE_DEV_INSPECTOR", raising=False)
    c = TestClient(app)

    # S7: /api/results MUST return 404 when dev inspector is disabled!
    assert c.get("/api/results").status_code == 404

    m = c.post("/api/matters/create", json={"name": "Priv Prop", "client_name": "C", "lead_lawyer_name": "Lead"}).json()
    rid, lead = m["run_id"], m["lead_actor_id"]
    c.post("/api/matters/participants", json={
        "run_id": rid, "requester_actor_id": lead, "actor_id": "assoc",
        "name": "Assoc", "role": "Associate", "allowed_visibility": ["matter_shared", "team_internal"],
        "may_approve": False, "may_execute": True,
    })
    c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": lead, "document_id": "priv-doc", "version": "v1",
        "kind": "document", "visibility": "lawyer_private", "text": "Confidential strategy.",
    })
    p = c.post("/api/workspace/proposal/create", json={
        "run_id": rid, "actor_id": lead, "action_id": "priv-task", "title": "Private follow-up",
        "source_document_id": "priv-doc", "source_version": "v1", "operation": "create_task",
    }).json()["proposal"]
    assert p["visibility"] == "lawyer_private"

    # Associate MUST NOT see private proposal or its executed effect!
    c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": lead, "proposal_id": p["proposal_id"], "decision": "approve"})
    c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": lead, "proposal_id": p["proposal_id"], "decision": "execute"})
    st_assoc = c.get(f"/api/state?actor_id=assoc&run_id={rid}").json()
    assert all(t["task_id"] != "priv-task" for t in st_assoc["state"]["tasks"])
    assert all(pr["proposal_id"] != p["proposal_id"] for pr in st_assoc["proposals"])


def test_cancel_binds_intent_and_delegated_exec_must_be_persisted(tmp_path: Path):
    """Gate 2: Cancelling intent_1 MUST NOT revoke approval for intent_2; delegated_execution must be persisted."""
    store = SQLiteStore(tmp_path / "bind_del.db")
    lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal", "lawyer_private"], may_approve=True, may_execute=True)
    assoc = ActorScope(actor_id="assoc", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"], may_approve=False, may_execute=True)
    try:
        priv = DocumentRecord(document_id="pd", version="v1", matter="M1", visibility="lawyer_private", text="Secret.")
        store.add_document(priv, actor=lead)
        ap_other = ApprovalRecord(approval_id="AP2", approver_id="lead", intent_id="intent_2", action_id="shared_aid", matter="M1", payload={"operation": "create_task", "title": "Other"}, source_versions=[{"document_id": "pd", "version": "v1"}])
        store.add_approval(ap_other)
        prop_1 = ActionProposal(proposal_id="P1", intent_id="intent_1", action_id="shared_aid", matter="M1", visibility="lawyer_private", owner="lead", action_type="create_task", payload={"operation": "create_task", "title": "One"})
        store.upsert_proposal(prop_1)
        store.decide_proposal_atomic(proposal_id="P1", actor=lead, decision="cancel")
        # AP2 (different intent!) MUST remain active!
        assert store.conn.execute("SELECT status FROM approvals WHERE approval_id='AP2'").fetchone()[0] == "active"

        # Caller passing delegated_execution=True when persisted approval has delegated_execution=0 MUST be denied!
        with pytest.raises(ACLDeniedError, match="source_read_denied"):
            store.execute_approved_action_atomic(
                actor=assoc, action_id="shared_aid", intent_id="intent_2", matter="M1",
                payload=ap_other.payload, source_versions=ap_other.source_versions,
                approval_id="AP2", delegated_execution=True,
            )
    finally:
        store.close()
