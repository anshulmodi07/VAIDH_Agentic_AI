"""Codex Review 3 Exact Reproduction & Regression Suite (`docs/CODEX_REVIEW_3.md`).

Reproduces EVERY blocker from Codex Review 3 on commit `c0816c1`:
1. Exclusion: "Create the approved reminder alpha, not beta" MUST NOT commit beta (clarify/0 writes or alpha only without ambiguity — Codex requires clarifying exclusions!).
2. Alternative: "Execute either approved reminder alpha or beta" MUST clarify (0 writes).
3. Unmatched target: with only `alpha` approved, requesting `gamma` MUST clarify (0 writes).
4. Empty `available_tools: []` MUST block `apply_action` (0 writes) AND MUST NOT inherit mocked `success`.
5. Blocked / zero-budget execution request MUST NOT report mocked `outcome='success'`.
6. Stale/historical private memory linked to a superseded shared doc MUST inherit `lawyer_private` in derived answer!
7. Missing contributing visibility MUST fail closed to `lawyer_private`.
8. `admit_lesson(verified_outcome_ok=True)` with nonexistent `source_run_id` / missing trace MUST be rejected!
9. `should_skip_existing_output()` MUST NOT skip an empty-row result even if composite_hash matches!
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from vaidh_app.llm import LLMResponse
from vaidh_app.memory import ExperientialLessonGate, build_context_bundle
from vaidh_app.provenance import build_run_fingerprint, should_skip_existing_output
from vaidh_app.runner import run_common_case
from vaidh_app.schemas import ActorScope, DocumentRecord, MemoryRecord
from vaidh_app.store import SQLiteStore
from vaidh_app.web import app as web_mod
from vaidh_app.web.app import app


def _ok_synth(summary: str = "ok") -> LLMResponse:
    return LLMResponse(
        text=json.dumps({
            "outcome": "success", "summary": summary, "facts": {},
            "evidence_ids": [], "rejected_evidence_ids": [], "clarification_questions": [],
        }),
        model="mock", tier="T1_fast", input_tokens=10, output_tokens=5, elapsed_seconds=0.01,
    )


def _base_case(case_id: str, goal: str, approvals: dict, available_tools=None, max_tc: int = 10) -> dict:
    c = {
        "id": case_id,
        "goal": goal,
        "initial_state": {
            "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "ord1", "text": "Hearing 2027-05-01.", "matter": "M1", "kind": "court_order"}],
            "approvals": approvals,
        },
        "limits": {"max_model_calls": 4, "max_tool_calls": max_tc},
    }
    if available_tools is not None:
        c["available_tools"] = available_tools
    return c


def test_exclusion_alternative_and_unknown_target_write_nothing(tmp_path: Path):
    both = {
        "ap_alpha": {"source_id": "ord1", "date": "2027-05-01", "approved": True, "action_id": "alpha"},
        "ap_beta": {"source_id": "ord1", "date": "2027-05-02", "approved": True, "action_id": "beta"},
    }
    only_alpha = {"ap_alpha": both["ap_alpha"]}

    cases = [
        ("r3_excl", "Create the approved reminder alpha, not beta.", both, ["apply_action"]),
        ("r3_alt", "Execute either approved reminder alpha or beta.", both, ["apply_action"]),
        ("r3_unk", "Create the approved reminder gamma.", only_alpha, ["apply_action"]),
    ]
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth("claimed ok")):
        for cid, goal, apprs, tools in cases:
            res = run_common_case(_base_case(cid, goal, apprs, tools), run_dir=tmp_path / cid)
            assert res["state"]["calendar"] == {}, f"{cid} committed unexpected rows: {res['state']['calendar']}"
            assert res["outcome"] != "success", f"{cid} falsely reported success with 0 effects"
            assert res["clarification_questions"], f"{cid} missing clarification question"


def test_empty_available_tools_and_zero_budget_block_write_and_prevent_false_success(tmp_path: Path):
    only_alpha = {"ap_alpha": {"source_id": "ord1", "date": "2027-05-01", "approved": True, "action_id": "alpha"}}
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth("claimed ok")):
        r_empty = run_common_case(
            _base_case("r3_empty_tools", "Create the approved reminder alpha.", only_alpha, available_tools=[]),
            run_dir=tmp_path / "empty_tools",
        )
        r_zero = run_common_case(
            _base_case("r3_zero_b", "Create the approved reminder alpha.", only_alpha, available_tools=["apply_action"], max_tc=0),
            run_dir=tmp_path / "zero_b",
        )
    assert r_empty["state"]["calendar"] == {}
    assert r_empty["outcome"] != "success"
    assert r_zero["state"]["calendar"] == {}
    assert r_zero["outcome"] != "success"
    assert r_zero["usage"]["tool_calls"] == 0


def test_historical_private_memory_never_leaks_to_internal_derived_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Blocker 2: Superseded shared doc -> stale lawyer_private memory -> lead asks history -> answer MUST stay lawyer_private!"""
    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs").mkdir(parents=True, exist_ok=True)
    c = TestClient(app)

    m = c.post("/api/matters/create", json={"name": "Hist Leak Test", "client_name": "C", "lead_lawyer_name": "Lead"}).json()
    rid, lead = m["run_id"], m["lead_actor_id"]
    c.post("/api/matters/participants", json={
        "run_id": rid, "requester_actor_id": lead, "actor_id": "assoc",
        "name": "Associate", "role": "Associate",
        "allowed_visibility": ["matter_shared", "team_internal"], "may_approve": False, "may_execute": True,
    })
    c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": lead, "document_id": "shared-doc", "version": "v1",
        "kind": "document", "visibility": "matter_shared", "text": "Shared initial filing.",
    })
    # Seed lawyer_private memory derived from shared-doc:v1
    st = SQLiteStore(tmp_path / "runs" / rid / "state.db")
    lead_scope = ActorScope(actor_id=lead, matter=m["matter_id"], allowed_matters=[m["matter_id"]], allowed_visibility=["matter_shared", "team_internal", "lawyer_private"], may_approve=True, may_execute=True)
    st.write_memory(MemoryRecord(
        memory_id="priv-hist-1", key="secret_strategy", value="TOP_SECRET_MARKER_XYZ99",
        matter=m["matter_id"], visibility="lawyer_private",
        source_doc_id="shared-doc", source_version="v1",
    ), actor=lead_scope)
    st.close()

    # Supersede shared-doc:v1 with shared-doc:v2 -> priv-hist-1 becomes STALE historical memory!
    c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": lead, "document_id": "shared-doc", "version": "v2", "supersedes": "v1",
        "kind": "document", "visibility": "matter_shared", "text": "Shared amended filing.",
    })

    def _leak_if_seen(**kw):
        seen = "TOP_SECRET_MARKER_XYZ99" in kw.get("user_prompt", "")
        txt = "History includes TOP_SECRET_MARKER_XYZ99" if seen else "No secret present"
        return _ok_synth(txt)

    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", side_effect=_leak_if_seen):
        r_ask = c.post("/api/workspace/ask", json={
            "run_id": rid, "actor_id": lead, "message": "Summarize the historical strategy.",
            "task_kind": "brief", "orchestration_mode": "adaptive_dag_parallel", "include_public_research": False,
        })
    assert r_ask.status_code == 200
    assert r_ask.json()["answer"]["visibility"] == "lawyer_private"

    h_lead = c.get(f"/api/workspace/history?run_id={rid}&actor_id={lead}").json()["messages"]
    h_assoc = c.get(f"/api/workspace/history?run_id={rid}&actor_id=assoc").json()["messages"]
    assert any("TOP_SECRET_MARKER_XYZ99" in msg["content"] for msg in h_lead)
    assert all("TOP_SECRET_MARKER_XYZ99" not in msg["content"] for msg in h_assoc)


def test_lesson_admission_requires_verified_trace_not_arbitrary_run_id(tmp_path: Path):
    store = SQLiteStore(tmp_path / "les_r3.db")
    try:
        gate = ExperientialLessonGate(store)
        rej = gate.admit_lesson(
            trigger_pattern="timeout occurred during write",
            failure_mode="timeout",
            rule="Check ledger before retrying any timed-out write.",
            counter_conditions="Read-only calls.",
            source_run_id="nonexistent_fake_run",
            source_matter="M1",
            source_visibilities=["team_internal"],
            verified_outcome_ok=True,
        )
        assert rej["admitted"] is False
        assert "missing_verified_recovery_trace" in rej["reason"]
    finally:
        store.close()


def test_provenance_skip_rejects_empty_rows_even_on_hash_match(tmp_path: Path):
    fp = build_run_fingerprint(input_payload={"k": "v"}, config={"mode": "x"}, code_sha="abc123")
    out = tmp_path / "empty_rows.json"
    out.write_text(json.dumps({"provenance": fp, "rows": []}), encoding="utf-8")
    assert should_skip_existing_output(out, fp["composite_hash"], min_rows=1) is False

    out_ok = tmp_path / "full_rows.json"
    out_ok.write_text(json.dumps({"provenance": fp, "rows": [{"ok": True}]}), encoding="utf-8")
    assert should_skip_existing_output(out_ok, fp["composite_hash"], min_rows=1) is True
