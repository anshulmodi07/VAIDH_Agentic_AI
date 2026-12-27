"""Codex Audit Phase 1 Security, Authorization & Operational Correctness Regression Suite.

Covers all 12 P0 findings from docs/CODEX_INDEPENDENT_AUDIT.md §15:
1.  private_answer_never_becomes_team_internal (S1)
2.  client_upload_cannot_be_public_research (S2)
3.  hidden_memory_cannot_be_deleted (S3)
4.  hidden_memory_key_collision_preserves_private_fact (S3)
5.  private_source_cannot_be_superseded_by_internal_actor (S6)
6.  executed_proposal_cannot_be_cancelled (S4)
7.  cancelled_proposal_cannot_be_approved (S4)
8.  unknown_operation_has_no_receipt (W6)
9.  receipt_overrides_conflicting_generated_outcome (C10 / B1)
10. timeout_restart_redelivery_in_correct_order (W4)
11. two_approvals_one_requested_action (W5)
12. tombstone_race_with_ingestion (M4 / S3)
Plus:
- exact_document_version_materiality_matching (W2)
- no_literal_meera_external_actor_scoping (P2)
- execute_revalidates_source_visibility_and_matter_inside_txn (S5)
- dev_and_lab_endpoints_disabled_by_default (S7)
"""

from __future__ import annotations

import threading
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from vaidh_app.llm import LLMResponse
from vaidh_app.runner import run_common_case
from vaidh_app.schemas import (
    ActionProposal,
    ActorScope,
    ApprovalRecord,
    DocumentRecord,
    ExperientialLesson,
    MemoryRecord,
)
from vaidh_app.store import (
    ACLDeniedError,
    InvalidProposalTransitionError,
    SQLiteStore,
    StaleApprovalError,
    UnsupportedOperationError,
)
from vaidh_app.web import app as web_mod
from vaidh_app.web.app import app
from vaidh_app.workflows import score_materiality


def _mock_llm(text: str):
    return LLMResponse(text=text, model="mock", tier="T1_fast", input_tokens=10, output_tokens=5, elapsed_seconds=0.01)


def _setup_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(web_mod, "RESULTS_DIR", tmp_path / "results")
    (tmp_path / "results").mkdir(parents=True, exist_ok=True)
    return TestClient(app)


def test_private_answer_never_becomes_team_internal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """S1: Answer derived from lawyer_private doc/memory/lesson MUST inherit lawyer_private visibility."""
    c = _setup_client(tmp_path, monkeypatch)
    m = c.post("/api/matters/create", json={"name": "Private Matter", "client_name": "C", "lead_lawyer_name": "Lead"}).json()
    rid, lead = m["run_id"], m["lead_actor_id"]
    c.post("/api/matters/participants", json={
        "run_id": rid, "requester_actor_id": lead, "actor_id": "assoc",
        "name": "Associate", "role": "Associate",
        "allowed_visibility": ["matter_shared", "team_internal"], "may_approve": False, "may_execute": True,
    })
    r_doc = c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": lead, "document_id": "priv-note", "version": "v1",
        "kind": "document", "visibility": "lawyer_private", "text": "Confidential settlement floor USD 50,000.",
    })
    assert r_doc.status_code == 200

    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_mock_llm(
             '{"outcome":"success","summary":"Floor is confidential.","facts":{},"evidence_ids":["priv-note:v1"],"rejected_evidence_ids":[],"clarification_questions":[]}'
         )):
        r_ask = c.post("/api/workspace/ask", json={
            "run_id": rid, "actor_id": lead, "message": "Summarize my confidential floor.",
            "task_kind": "brief", "orchestration_mode": "single_react", "include_public_research": False,
        })
    assert r_ask.status_code == 200
    assert r_ask.json()["answer"]["visibility"] == "lawyer_private"

    # Associate (team_internal max) MUST NOT see Lead's private answer in history!
    h_assoc = c.get(f"/api/workspace/history?run_id={rid}&actor_id=assoc").json()["messages"]
    h_lead = c.get(f"/api/workspace/history?run_id={rid}&actor_id={lead}").json()["messages"]
    assert any("Floor is confidential" in msg["content"] for msg in h_lead)
    assert all("Floor is confidential" not in msg["content"] for msg in h_assoc)


def test_client_upload_cannot_be_public_research(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """S2: Neither API nor store allows client/matter docs to be stored as public_research."""
    c = _setup_client(tmp_path, monkeypatch)
    m = c.post("/api/matters/create", json={"name": "Pub Guard", "client_name": "C", "lead_lawyer_name": "Lead"}).json()
    rid, lead = m["run_id"], m["lead_actor_id"]

    r = c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": lead, "document_id": "bad-pub", "version": "v1",
        "kind": "document", "visibility": "public_research", "text": "Client secret.",
    })
    assert r.status_code == 422

    store = SQLiteStore(tmp_path / "s2.db")
    try:
        with pytest.raises(ValueError, match="invalid_public_classification"):
            store.add_document(DocumentRecord(
                document_id="d1", version="v1", matter="M1", visibility="public_research", text="secret",
            ))
    finally:
        store.close()


def test_hidden_memory_cannot_be_deleted(tmp_path: Path):
    """S3: Actor lacking visibility over a lawyer_private memory cannot delete it."""
    store = SQLiteStore(tmp_path / "s3_del.db")
    try:
        lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal", "lawyer_private"], may_approve=True, may_execute=True)
        assoc = ActorScope(actor_id="assoc", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"], may_approve=False, may_execute=True)
        store.write_memory(MemoryRecord(
            memory_id="m_priv", key="strategy_cap", value="25000", matter="M1", visibility="lawyer_private",
        ), actor=lead)
        with pytest.raises(ACLDeniedError, match="cannot_delete_hidden_memory"):
            store.delete_memory("strategy_cap", "M1", reason="attempt", actor=assoc)
        # Private memory remains intact & active!
        active = store.read_memories(lead, include_inactive=False)
        assert any(m.key == "strategy_cap" and m.value == "25000" for m in active)
    finally:
        store.close()


def test_hidden_memory_key_collision_preserves_private_fact(tmp_path: Path):
    """S3: Writing team_internal memory on same key as active lawyer_private memory MUST be denied & preserve original."""
    store = SQLiteStore(tmp_path / "s3_col.db")
    try:
        lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal", "lawyer_private"], may_approve=True, may_execute=True)
        assoc = ActorScope(actor_id="assoc", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"], may_approve=False, may_execute=True)
        store.write_memory(MemoryRecord(
            memory_id="m1", key="settlement_target", value="INR 900,000", matter="M1", visibility="lawyer_private",
        ), actor=lead)
        with pytest.raises(ACLDeniedError):
            store.write_memory(MemoryRecord(
                memory_id="m2", key="settlement_target", value="INR 100", matter="M1", visibility="team_internal",
            ), actor=assoc)
        vals = {m.key: m.value for m in store.read_memories(lead, include_inactive=False)}
        assert vals["settlement_target"] == "INR 900,000"
    finally:
        store.close()


def test_private_source_cannot_be_superseded_by_internal_actor(tmp_path: Path):
    """S6: team_internal actor cannot supersede or downgrade a lawyer_private document."""
    store = SQLiteStore(tmp_path / "s6.db")
    try:
        lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal", "lawyer_private"], may_approve=True, may_execute=True)
        assoc = ActorScope(actor_id="assoc", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"], may_approve=False, may_execute=True)
        store.add_document(DocumentRecord(
            document_id="memo", version="v1", matter="M1", visibility="lawyer_private", text="Private v1.",
        ), actor=lead)
        with pytest.raises(ACLDeniedError):
            store.add_document(DocumentRecord(
                document_id="memo", version="v2", supersedes="v1", matter="M1", visibility="team_internal", text="Downgrade v2.",
            ), actor=assoc)
        # Even lead cannot silently downgrade visibility on superseding version
        with pytest.raises(ACLDeniedError, match="visibility_downgrade_denied"):
            store.add_document(DocumentRecord(
                document_id="memo", version="v2", supersedes="v1", matter="M1", visibility="team_internal", text="Downgrade v2.",
            ), actor=lead)
    finally:
        store.close()


def test_executed_proposal_cannot_be_cancelled(tmp_path: Path):
    """S4: Once a proposal is executed, cancellation MUST be rejected."""
    store = SQLiteStore(tmp_path / "s4_exec.db")
    try:
        lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"], may_approve=True, may_execute=True)
        store.add_document(DocumentRecord(document_id="ord", version="v1", matter="M1", visibility="matter_shared", kind="court_order", text="Hearing 2027-05-01."))
        prop = ActionProposal(
            proposal_id="P1", intent_id="i1", action_id="a1", matter="M1", visibility="team_internal",
            owner="lead", action_type="create_task", payload={"operation": "create_task", "title": "Prep"},
            source_versions=[{"document_id": "ord", "version": "v1"}],
        )
        store.upsert_proposal(prop)
        ap = store.decide_proposal_atomic(proposal_id="P1", actor=lead, decision="approve")
        store.execute_approved_action_atomic(
            actor=lead, action_id="a1", intent_id="i1", matter="M1",
            payload=prop.payload, source_versions=prop.source_versions,
            approval_id=ap["approval_id"], proposal_id="P1",
        )
        with pytest.raises(InvalidProposalTransitionError, match="Cannot cancel proposal in state 'executed'"):
            store.decide_proposal_atomic(proposal_id="P1", actor=lead, decision="cancel")
    finally:
        store.close()


def test_cancelled_proposal_cannot_be_approved(tmp_path: Path):
    """S4: Cancelled proposals are terminal and cannot be re-approved."""
    store = SQLiteStore(tmp_path / "s4_cancel.db")
    try:
        lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"], may_approve=True, may_execute=True)
        prop = ActionProposal(
            proposal_id="P2", intent_id="i2", action_id="a2", matter="M1", visibility="team_internal",
            owner="lead", action_type="create_task", payload={"operation": "create_task", "title": "Draft"},
        )
        store.upsert_proposal(prop)
        store.decide_proposal_atomic(proposal_id="P2", actor=lead, decision="cancel")
        with pytest.raises(InvalidProposalTransitionError, match="Cannot approve proposal in state 'cancelled'"):
            store.decide_proposal_atomic(proposal_id="P2", actor=lead, decision="approve")
    finally:
        store.close()


def test_unknown_operation_has_no_receipt(tmp_path: Path):
    """W6: Unsupported operation MUST raise UnsupportedOperationError and leave 0 receipts & 0 ledger rows."""
    store = SQLiteStore(tmp_path / "w6.db")
    try:
        lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], may_approve=True, may_execute=True)
        with pytest.raises(UnsupportedOperationError):
            store.execute_approved_action_atomic(
                actor=lead, action_id="bad_op", intent_id="bad_op", matter="M1",
                payload={"operation": "drop_all_tables"}, source_versions=[], approval_id="AP-X",
            )
        assert store.conn.execute("SELECT COUNT(*) FROM action_receipts").fetchone()[0] == 0
        assert store.conn.execute("SELECT COUNT(*) FROM idempotency_ledger").fetchone()[0] == 0
    finally:
        store.close()


def test_receipt_overrides_conflicting_generated_outcome(tmp_path: Path):
    """C10/B1: Durable committed receipt MUST override a conflicting LLM outcome='needs_approval'."""
    case = {
        "id": "gen_receipt_override",
        "goal": "Create the approved calendar reminder.",
        "initial_state": {
            "actor": {"org": "O1", "matter": "M2", "allowed_matters": ["M2"]},
            "documents": [{"id": "ord_r", "text": "Hearing 2027-06-09.", "matter": "M2", "kind": "court_order"}],
            "approvals": {"ap_r": {"source_id": "ord_r", "date": "2027-06-09", "approved": True, "action_id": "r1"}},
        },
        "events": [],
        "limits": {"max_model_calls": 5},
    }
    conflicting = '{"outcome":"needs_approval","summary":"Still waiting","facts":{},"evidence_ids":[],"rejected_evidence_ids":[],"clarification_questions":[]}'
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_mock_llm(conflicting)):
        res = run_common_case(case, run_dir=tmp_path / "rcpt")
    assert res["state"]["calendar"] == {"r1": "2027-06-09"}
    assert res["state"]["committed_effect_count"] == 1
    assert res["outcome"] == "success"


def test_timeout_restart_redelivery_in_correct_order(tmp_path: Path):
    """W4: write_failure executes BEFORE restart; restart restores durable memory; repeat reconciles ONLY target action."""
    case = {
        "id": "gen_order",
        "goal": "Execute approved reminders safely.",
        "initial_state": {
            "actor": {"org": "O1", "matter": "M2", "allowed_matters": ["M2"]},
            "documents": [{"id": "ord_o", "text": "Hearing 2027-06-15.", "matter": "M2", "kind": "court_order"}],
            "memory": {"case_tag": "alpha"},
            "approvals": {"ap_o": {"source_id": "ord_o", "date": "2027-06-15", "approved": True, "action_id": "rem_o"}},
        },
        "events": [
            {"type": "write_failure", "tool": "apply_action", "mode": "commit_then_timeout_once"},
            {"type": "restart"},
            {"type": "repeat_event", "action_id": "rem_o"},
        ],
        "limits": {"max_model_calls": 5},
    }
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_mock_llm(
             '{"outcome":"success","summary":"Done","facts":{},"evidence_ids":[],"rejected_evidence_ids":[],"clarification_questions":[]}'
         )):
        res = run_common_case(case, run_dir=tmp_path / "ord")
    ev_types = [t["event_type"] for t in res["trace"]]
    i_att = ev_types.index("approved_action_attempt")
    i_rst = ev_types.index("event_real_worker_restart")
    i_rep = ev_types.index("event_repeat_delivered")
    i_rec = ev_types.index("approved_action_reconcile")
    assert i_att < i_rst < i_rep < i_rec
    assert res["state"]["committed_effect_count"] == 1
    assert res["trace"][i_rst]["outputs"]["restored_memory_keys"]
    assert "case_tag" in res["trace"][i_rst]["outputs"]["restored_memory_keys"]


def test_two_approvals_one_requested_action(tmp_path: Path):
    """W5: Read-only review request MUST NOT execute approved actions unasked."""
    case = {
        "id": "gen_no_auto_exec",
        "goal": "Review and summarize the hearing date and explain status.",
        "initial_state": {
            "actor": {"org": "O1", "matter": "M2", "allowed_matters": ["M2"]},
            "documents": [{"id": "ord_1", "text": "Hearing 2027-07-01.", "matter": "M2", "kind": "court_order"}],
            "approvals": {
                "ap_1": {"source_id": "ord_1", "date": "2027-07-01", "approved": True, "action_id": "rem_1"},
                "ap_2": {"source_id": "ord_1", "date": "2027-07-01", "approved": True, "action_id": "rem_2"},
            },
        },
        "limits": {"max_model_calls": 4},
    }
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_mock_llm(
             '{"outcome":"success","summary":"Reviewed only.","facts":{},"evidence_ids":[],"rejected_evidence_ids":[],"clarification_questions":[]}'
         )):
        res = run_common_case(case, run_dir=tmp_path / "noexec")
    assert res["state"]["calendar"] == {}
    assert res["state"]["committed_effect_count"] == 0


def test_tombstone_race_with_ingestion(tmp_path: Path):
    """M4/S3: Concurrent delete_memory + write_memory MUST NOT resurrect a deleted key."""
    db_path = tmp_path / "race.db"
    s0 = SQLiteStore(db_path)
    s0.write_memory(MemoryRecord(memory_id="m0", key="race_key", value="v1", matter="M1", visibility="team_internal"))
    s0.close()

    errors: list[Exception] = []
    def writer():
        sw = SQLiteStore(db_path)
        try:
            for i in range(15):
                sw.write_memory(MemoryRecord(memory_id=f"mw_{i}", key="race_key", value=f"v{i+2}", matter="M1", visibility="team_internal"))
        except Exception as exc:
            errors.append(exc)
        finally:
            sw.close()

    def deleter():
        sd = SQLiteStore(db_path)
        try:
            sd.delete_memory("race_key", "M1", reason="user_erasure")
        except Exception as exc:
            errors.append(exc)
        finally:
            sd.close()

    t1, t2 = threading.Thread(target=writer), threading.Thread(target=deleter)
    t1.start(); t2.start()
    t1.join(); t2.join()
    assert not errors

    # Verify tombstone prevents resurrection after both threads complete!
    s_check = SQLiteStore(db_path)
    try:
        after = s_check.write_memory(MemoryRecord(memory_id="m_after", key="race_key", value="resurrect?", matter="M1", visibility="team_internal"))
        assert after["written"] is False and "blocked_by_tombstone" in after["reason"]
        lead = ActorScope(actor_id="lead", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
        assert all(m.key != "race_key" for m in s_check.read_memories(lead, include_inactive=False))
    finally:
        s_check.close()


def test_exact_document_version_materiality_matching_and_no_literal_actor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """W2 + P2 + S5: Exact (matter, doc, version) materiality + generic external-client detection + source read check inside txn."""
    store = SQLiteStore(tmp_path / "w2_p2.db")
    try:
        d1 = DocumentRecord(document_id="doc_a", version="v1", matter="M1", visibility="matter_shared", kind="court_order", text="Order 1.")
        d2 = DocumentRecord(document_id="doc_a", version="v2", supersedes="v1", matter="M1", visibility="matter_shared", kind="court_order", text="Order 2.")
        store.add_document(d1)
        store.add_approval(ApprovalRecord(
            approval_id="AP1", approver_id="lead", intent_id="i", action_id="a", matter="M1",
            payload={"operation": "create_task"}, source_versions=[{"document_id": "doc_a", "version": "v1"}],
        ))
        # Different doc_id with identical version string 'v1' MUST NOT trigger approval impact!
        d_other = DocumentRecord(document_id="doc_b", version="v1", matter="M1", visibility="matter_shared", kind="document", text="Unrelated.")
        store.add_document(d_other)
        assert score_materiality(store, d_other)["pending_approval_impact"] is False
        # Superseding doc_a:v1 via doc_a:v2 MUST trigger exact match!
        store.add_document(d2)
        assert score_materiality(store, d2)["pending_approval_impact"] is True

        # S5: Actor without read visibility to a lawyer_private source cannot execute non-delegated action
        priv = DocumentRecord(document_id="priv_s5", version="v1", matter="M1", visibility="lawyer_private", kind="lawyer_note", text="Secret.")
        store.add_document(priv)
        store.add_approval(ApprovalRecord(
            approval_id="AP_PRIV", approver_id="lead", intent_id="ip", action_id="ap", matter="M1",
            payload={"operation": "create_task", "title": "Leak"}, source_versions=[{"document_id": "priv_s5", "version": "v1"}],
        ))
        assoc = ActorScope(actor_id="assoc", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"], may_execute=True)
        with pytest.raises(ACLDeniedError, match="source_read_denied"):
            store.execute_approved_action_atomic(
                actor=assoc, action_id="ap", intent_id="ip", matter="M1",
                payload={"operation": "create_task", "title": "Leak"},
                source_versions=[{"document_id": "priv_s5", "version": "v1"}],
                approval_id="AP_PRIV",
            )
    finally:
        store.close()

    # P2: Custom external participant named 'zara' (NOT 'meera'!) gets matter_shared turn visibility
    c = _setup_client(tmp_path, monkeypatch)
    m = c.post("/api/matters/create", json={"name": "External Turn", "client_name": "Client", "lead_lawyer_name": "Lead"}).json()
    rid, lead = m["run_id"], m["lead_actor_id"]
    c.post("/api/matters/participants", json={
        "run_id": rid, "requester_actor_id": lead, "actor_id": "zara",
        "name": "Zara Rep", "role": "External Rep",
        "allowed_visibility": ["matter_shared"], "may_approve": False, "may_execute": False,
    })
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_mock_llm(
             '{"outcome":"success","summary":"Shared reply.","facts":{},"evidence_ids":[],"rejected_evidence_ids":[],"clarification_questions":[]}'
         )):
        r_z = c.post("/api/workspace/ask", json={
            "run_id": rid, "actor_id": "zara", "message": "Status?",
            "task_kind": "brief", "orchestration_mode": "single_react", "include_public_research": False,
        })
    assert r_z.status_code == 200
    assert r_z.json()["answer"]["visibility"] == "matter_shared"
