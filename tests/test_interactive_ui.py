"""Integration tests for Interactive Legal Workspace UI endpoints & isolation guarantees."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from vaidh_app.llm import LLMResponse
from vaidh_app.store import SQLiteStore
from vaidh_app.web import app as web_mod
from vaidh_app.web.app import app


def _setup_isolated_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path)
    return TestClient(app)


def test_session_isolation_and_read_only_experiment_protection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    c = _setup_isolated_runs(tmp_path, monkeypatch)
    # Create a fake CLI experiment run (NOT ui_session_*)
    exp_dir = tmp_path / "exp_frozen_01"
    s = SQLiteStore(exp_dir / "state.db")
    s.close()

    # Interactive mutations MUST be blocked on non-ui_session runs!
    r_blk = c.post("/api/workspace/add_document", json={
        "run_id": "exp_frozen_01", "actor_id": "nisha", "document_id": "tamper-doc", "version": "v1", "text": "tamper",
    })
    assert r_blk.status_code == 403

    # New UI session creates isolated DB under ui_session_*
    r_new = c.post("/api/workspace/new", json={"seed_demo": True})
    assert r_new.status_code == 200
    rid = r_new.json()["run_id"]
    assert rid.startswith("ui_session_")
    assert (tmp_path / rid / "state.db").exists()


def test_document_update_constraints_and_actor_permissions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    c = _setup_isolated_runs(tmp_path, monkeypatch)
    rid = c.post("/api/workspace/new", json={"seed_demo": True}).json()["run_id"]

    # Meera (external client rep) & Farah (Matter B) cannot write to Matter A!
    for bad_actor in ("meera", "farah"):
        r = c.post("/api/workspace/add_document", json={
            "run_id": rid, "actor_id": bad_actor, "document_id": "matter-a-response",
            "version": "v2", "supersedes": "v1", "text": "unauthorized",
        })
        assert r.status_code == 403

    # Arjun cannot create lawyer_private doc
    r_vis = c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": "arjun", "document_id": "draft", "version": "v1",
        "visibility": "lawyer_private", "text": "priv",
    })
    assert r_vis.status_code == 403

    # Missing supersedes target -> 400
    r_sup = c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": "nisha", "document_id": "matter-a-response",
        "version": "v9", "supersedes": "v999", "text": "bad sup",
    })
    assert r_sup.status_code == 400

    # Valid v2 update computes authority_rank server-side (ignores client attempts) & invalidates initial brief
    r_ok = c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": "arjun", "document_id": "matter-a-response",
        "version": "v2", "supersedes": "v1", "kind": "document", "visibility": "matter_shared",
        "text": "Revised reply 30 March 2026.", "authority_rank": 999,
    })
    assert r_ok.status_code == 200
    assert r_ok.json()["added"]["authority_rank"] == 2  # server-derived!
    assert r_ok.json()["info"]["invalidation"]["affected_count"] >= 1

    # Duplicate immutable version -> 409 Conflict
    r_dup = c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": "nisha", "document_id": "matter-a-response", "version": "v2", "text": "overwrite",
    })
    assert r_dup.status_code == 409


def test_separated_approval_execution_stale_invalidation_and_idempotency(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    c = _setup_isolated_runs(tmp_path, monkeypatch)
    rid = c.post("/api/workspace/new", json={"seed_demo": True}).json()["run_id"]

    # Add notice v1 -> create proposal -> dev CANNOT approve (403!), nisha CAN approve -> notice v2 invalidates -> execute fails safely!
    c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": "nisha", "document_id": "notice", "version": "v1", "kind": "court_notice", "text": "Hearing 20 April",
    })
    p1 = c.post("/api/workspace/proposal/create", json={
        "run_id": rid, "actor_id": "dev", "action_id": "rem-1", "title": "Reminder 1",
        "source_document_id": "notice", "source_version": "v1",
    }).json()["proposal"]
    assert p1["status"] == "pending"
    assert c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": "dev", "proposal_id": p1["proposal_id"], "decision": "approve"}).status_code == 403
    assert c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": "nisha", "proposal_id": p1["proposal_id"], "decision": "approve"}).json()["status"] == "approved"

    # Superseding notice v2 arrives BEFORE execute!
    c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": "nisha", "document_id": "notice", "version": "v2", "supersedes": "v1", "kind": "court_notice", "text": "Hearing 23 April",
    })
    exec1 = c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": "dev", "proposal_id": p1["proposal_id"], "decision": "execute"}).json()
    assert exec1["status"] == "invalidated"

    # Fresh proposal on v2 -> approve -> execute -> retry/reconcile returns reconciled_duplicate!
    p2 = c.post("/api/workspace/proposal/create", json={
        "run_id": rid, "actor_id": "dev", "action_id": "rem-2", "title": "Reminder 2",
        "source_document_id": "notice", "source_version": "v2",
    }).json()["proposal"]
    c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": "nisha", "proposal_id": p2["proposal_id"], "decision": "approve"})
    e2 = c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": "dev", "proposal_id": p2["proposal_id"], "decision": "execute"}).json()
    assert e2["status"] == "executed" and e2["receipt"]["status"] == "committed"
    e2_dup = c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": "dev", "proposal_id": p2["proposal_id"], "decision": "execute"}).json()
    assert e2_dup["receipt"]["status"] == "reconciled_duplicate"


def test_memory_deletion_citation_acl_and_persistent_chat_followup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    c = _setup_isolated_runs(tmp_path, monkeypatch)
    rid = c.post("/api/workspace/new", json={"seed_demo": True}).json()["run_id"]

    # Meera cannot delete memory; Nisha can delete with tombstone
    assert c.post("/api/workspace/memory/delete", json={"run_id": rid, "actor_id": "meera", "mem_key": "alleged_payment_date"}).status_code == 403
    assert c.post("/api/workspace/memory/delete", json={"run_id": rid, "actor_id": "nisha", "mem_key": "alleged_payment_date"}).json()["deleted_rows"] >= 1
    st = c.get(f"/api/state?actor_id=nisha&run_id={rid}").json()
    assert "alleged_payment_date" not in {m["key"] for m in st["memories"]}

    # Clickable citation ACL: Meera blocked from private Matter B & private A, allowed public SC record!
    assert c.get(f"/api/citation?document_id=matter-b-private-note&source_version=v1&actor_id=meera&run_id={rid}").status_code == 403
    assert c.get(f"/api/citation?document_id=sc-012e230ed552c956&source_version=clean_v1&start=5252&end=5408&actor_id=meera&run_id={rid}").status_code == 200

    # Contextual follow-up persists in SQLite & respects actor ACL (mock LLM so 0 quota spent!)
    fake = LLMResponse(text='{"outcome":"success","summary":"Mocked grounded answer","facts":{"k":"v"},"evidence_ids":["matter-a-petition:v1"],"rejected_evidence_ids":[],"clarification_questions":[]}', model="mock", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01)
    with patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=fake), patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True):
        r1 = c.post("/api/workspace/ask", json={"run_id": rid, "actor_id": "nisha", "message": "First internal question", "include_public_research": False})
        assert r1.status_code == 200
        # Nisha sees her persisted chat history (simulating browser refresh!)
        hn = c.get(f"/api/workspace/history?actor_id=nisha&run_id={rid}").json()["messages"]
        assert len(hn) == 2
        # Meera & Farah do NOT see Nisha's team_internal turn!
        hm = c.get(f"/api/workspace/history?actor_id=meera&run_id={rid}").json()["messages"]
        hf = c.get(f"/api/workspace/history?actor_id=farah&run_id={rid}").json()["messages"]
        assert len(hm) == 0 and len(hf) == 0
