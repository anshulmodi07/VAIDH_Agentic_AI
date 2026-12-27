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
    exec1_r = c.post("/api/workspace/proposal/decide", json={"run_id": rid, "actor_id": "dev", "proposal_id": p1["proposal_id"], "decision": "execute"})
    assert exec1_r.status_code == 409 and "stale" in exec1_r.json()["detail"].lower()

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


def test_superseding_response_v2_invalidates_memory_chat_and_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Full regression for UI bug: response:v1 brief -> response:v2 update -> follow-up LLM context."""
    import json
    from vaidh_app.llm import LLMResponse

    c = _setup_isolated_runs(tmp_path, monkeypatch)
    rid = c.post("/api/workspace/new", json={"seed_demo": True}).json()["run_id"]
    captured_prompts: list[dict] = []

    def _fake_complete(self, *, system_prompt, user_prompt, tier="T1_fast", json_mode=True, kind="gen", **kw):
        payload = json.loads(user_prompt)
        if kind == "dag_plan":
            return LLMResponse(
                text='{"need_research":false,"units":[],"subtasks":["brief"],"parallel_groups":[],"clarification_needed":false,"rationale":"matter docs only"}',
                model="mock", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01,
            )
        captured_prompts.append(payload)
        if len(captured_prompts) == 1:
            return LLMResponse(
                text='{"outcome":"success","summary":"Initial brief v1 citing alleged payment 28 March 2026.","facts":{"alleged_payment_date":"2026-03-28"},"evidence_ids":["matter-a-response"],"rejected_evidence_ids":[],"clarification_questions":[]}',
                model="mock", tier=tier, input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
            )
        return LLMResponse(
            text='{"outcome":"success","summary":"Revised alleged payment date is 30 March 2026 (after 29 March certificate); unverified without bank statement.","facts":{"latest_alleged_payment_date":"2026-03-30","certificate_date":"2026-03-29"},"evidence_ids":["matter-a-response"],"rejected_evidence_ids":[],"clarification_questions":["Attach bank statement"]}',
            model="mock", tier=tier, input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
        )

    with patch("vaidh_app.llm.MeteredLLMClient.complete", _fake_complete), patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True):
        # Step 1: Initial brief under response:v1
        r1 = c.post("/api/workspace/ask", json={
            "run_id": rid, "actor_id": "nisha",
            "message": "Prepare Matter A brief.", "task_kind": "brief",
            "orchestration_mode": "adaptive_dag_parallel", "include_public_research": False,
        })
        assert r1.status_code == 200
        brief_msg_id = r1.json()["msg_id"]
        assert r1.json()["answer"]["citations"][0]["source_version"] == "v1"
        assert any(d["document_id"] == "matter-a-response" and d["version"] == "v1" for d in captured_prompts[0]["documents"])
        assert any(m["key"] == "alleged_payment_date" and m["value"] == "2026-03-28" for m in captured_prompts[0]["context_memories"])

        # Step 2: Introduce matter-a-response:v2 superseding v1
        r_v2 = c.post("/api/workspace/add_document", json={
            "run_id": rid, "actor_id": "nisha", "document_id": "matter-a-response",
            "version": "v2", "supersedes": "v1", "kind": "document", "visibility": "matter_shared",
            "text": "HORIZON RESPONSE V2: Corrects alleged payment date from 28 March 2026 to 30 March 2026 (certificate dated 29 March 2026). No bank statement attached.",
            "workflow_strategy": "adaptive_materiality",
        })
        assert r_v2.status_code == 200
        v2_body = r_v2.json()
        # Memory, initial_brief artifact, AND Turn-1 assistant message must ALL be invalidated!
        affected_ids = {a["node_id"] for a in v2_body["info"]["invalidation"]["affected"]}
        assert "mem:A:alleged_payment_date" in affected_ids
        assert "art:initial_brief" in affected_ids
        assert f"msg:{brief_msg_id}" in affected_ids
        # Materiality workflow MUST emit & persist a human-review refresh proposal!
        assert v2_body["observation_window"]["decisions"][0]["action"] == "full_review_revise_proposal"
        assert len(v2_body["observation_window"]["proposals_emitted"]) == 1
        assert len(v2_body["persisted_proposals"]) == 1

        # Verify GET /api/state separates active vs stale memory & superseded doc
        st = c.get(f"/api/state?actor_id=nisha&run_id={rid}").json()
        assert "alleged_payment_date" not in {m["key"] for m in st["memories"]}
        hist_mem = {m["key"]: m for m in st["inactive_memories"]}
        assert hist_mem["alleged_payment_date"]["status"] == "stale"
        assert hist_mem["alleged_payment_date"]["source_version"] == "v1"
        assert any(d["document_id"] == "matter-a-response" and d["version"] == "v1" for d in st["superseded_documents"])
        assert len(st["proposals"]) == 1 and st["proposals"][0]["status"] == "pending"

        # Verify historical brief in chat history is explicitly marked STALE
        hist = c.get(f"/api/workspace/history?actor_id=nisha&run_id={rid}").json()["messages"]
        brief_row = [m for m in hist if m["msg_id"] == brief_msg_id][0]
        assert brief_row["status"] == "stale"
        assert "matter-a-response:v2" in brief_row["invalidation_reason"]

        # Step 3: Ask follow-up & inspect EXACT payload supplied to the LLM!
        r2 = c.post("/api/workspace/ask", json={
            "run_id": rid, "actor_id": "nisha",
            "message": "What is the latest alleged payment date according to Horizon, and how does it affect the interpretation of the no-dues certificate?",
            "task_kind": "brief", "orchestration_mode": "adaptive_dag_parallel", "include_public_research": False,
        })
        assert r2.status_code == 200
        ans2 = r2.json()["answer"]
        assert ans2["citations"][0]["source_version"] == "v2"  # NOT clean_v1 or v1!
        assert brief_msg_id in ans2["stale_prior_turns_excluded"]

        p2 = captured_prompts[1]
        active_resp_docs = [d for d in p2["documents"] if d["document_id"] == "matter-a-response"]
        assert len(active_resp_docs) == 1 and active_resp_docs[0]["version"] == "v2"
        assert active_resp_docs[0]["supersedes"] == "v1"
        # Stale 2026-03-28 MUST NOT appear in active context_memories or active prior turns!
        assert "alleged_payment_date" not in {m["key"] for m in p2["context_memories"]}
        assert "28 March 2026" not in p2["goal"]
        # Historical stale memory & superseded doc ARE explicitly labeled non-current!
        assert any(m["key"] == "alleged_payment_date" and m["status"] == "stale" and m["current"] is False for m in p2["historical_stale_memories"])
        assert any(d["document_id"] == "matter-a-response" and d["version"] == "v1" and d["status"] == "superseded" for d in p2["superseded_documents"])

        # Clickable citation drawer for client doc resolves exact active v2 text!
        cit = c.get(f"/api/citation?document_id=matter-a-response&source_version=v2&actor_id=nisha&run_id={rid}")
        assert cit.status_code == 200 and "30 March 2026" in cit.json()["quote"]
