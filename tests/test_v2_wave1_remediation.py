"""Wave 1 Remediation Adversarial Regression Suite (all reviewer NO-GO counterexamples + edge cases).

Covers:
1. P0-1: coordinated secondary execution verbs (`and also submit omega`), secondary verb cut
   preserving registered IDs (`and report beta`), mixed-script homoglyphs (`\u0430lpha`),
   generic multi-clause safety.
2. P0-2: conflicting `document_id`/`doc_id` rejection across both sequential & parallel paths,
   `pure_ready` ThreadPoolExecutor unit failures + budget exhaustion tracking inside `degraded_nodes`.
3. P0-3: HTTP 413 and 414 non-retryable fast-fail.
4. P0-4: generic `expected_fact_schema` validation, `NormalizedFactEntry`, explicit `party_metadata`
   injection into `_synthesize()` payload, and matter-doc rejected version formatting.
5. P0-5: unrelated receipt must NEVER hijack outcome, approval/matter mismatch rejection, and
   `execution_degraded=True` actively changes derived outcome.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import RuntimeConfig
from vaidh_app.execution_intent import parse_execution_intent
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import Orchestrator, ToolBudget
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import _derive_execution_outcome
from vaidh_app.schemas import DocumentRecord, NormalizedFactEntry
from vaidh_app.store import SQLiteStore


# --- P0-1 Adversarial Action Resolution ---
@pytest.mark.parametrize("goal,reg,expected_kind,expected_targets", [
    ("Create the approved task and also submit omega.", ["task-1"], "unknown_target", []),
    ("Create the approved task alpha and report beta.", ["alpha", "beta"], "ambiguous", []),
    ("Execute alpha and also dispatch beta.", ["alpha", "beta"], "ambiguous", []),
    ("Execute alpha and also dispatch unknown-9.", ["alpha", "beta"], "unknown_target", []),
    ("Execute alpha and report item-42.", ["alpha"], "unknown_target", []),
    ("Execute \u0430lpha.", ["alpha"], "unknown_target", []),
    ("Execute \u0441al-1.", ["cal-1"], "unknown_target", []),
    ("Create the approved reminder exactly once, and report its deadline.", ["cal-1"], "execute", ["cal-1"]),
    ("Execute both alpha and also execute beta.", ["alpha", "beta"], "execute", ["alpha", "beta"]),
])
def test_p01_remediation_adversarial_intents(goal: str, reg: list[str], expected_kind: str, expected_targets: list[str]) -> None:
    dec = parse_execution_intent(goal, reg)
    assert dec.intent_kind == expected_kind, f"goal={goal!r} got={dec}"
    assert dec.target_action_ids == expected_targets, f"goal={goal!r} got={dec}"


# --- P0-2 Conflicting document_id/doc_id + pure_ready degradation tracking ---
def test_p02_conflicting_document_id_and_doc_id_rejected(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "p02c.db")
    try:
        s.add_document(DocumentRecord(document_id="D1", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Doc 1."))
        s.add_document(DocumentRecord(document_id="D2", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Doc 2."))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=10)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        plan = {"need_research": False, "units": [], "subtasks": [{"id": "c1", "capability": "read_document", "depends_on": [], "args": {"document_id": "D1", "doc_id": "D2"}}]}
        synth = {"outcome": "success", "summary": "ok", "facts": {}, "evidence_ids": ["D1"]}
        with patch.object(llm, "complete", side_effect=[
            LLMResponse(text=json.dumps(plan), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0),
            LLMResponse(text=json.dumps(synth), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0),
        ]):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel").run(goal="Read doc.", actor=actor, max_model_calls=6, include_public_research=False)
        assert "c1" in out["degraded_nodes"]
        assert out["execution_degraded"] is True
        assert out["outcome"] == "abstained"
        assert out["outcome_reason"] == "degraded_execution"
        assert any("conflicting_document_id_arguments" in str(t.get("outputs", "")) for t in s.list_traces())
    finally:
        s.close()


def test_p02_pure_ready_unit_failure_and_budget_skip_tracked(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "p02p.db")
    try:
        s.add_document(DocumentRecord(document_id="D1", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Doc 1."))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=10)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        plan = {"need_research": False, "units": [], "subtasks": [{"id": "u2", "capability": "unit:metadata", "depends_on": [], "args": {"document_id": "sc-nonexistent"}}]}
        synth = {"outcome": "success", "summary": "ok", "facts": {}, "evidence_ids": ["D1"]}
        with patch.object(llm, "complete", side_effect=[
            LLMResponse(text=json.dumps(plan), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0),
            LLMResponse(text=json.dumps(synth), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0),
        ]):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel").run(goal="Unit test.", actor=actor, max_model_calls=6, include_public_research=True)
        assert "u2" in out["degraded_nodes"]
        assert out["execution_degraded"] is True
        assert out["outcome"] == "abstained"
        assert out["outcome_reason"] == "degraded_execution"
        # Also verify budget exhaustion on pure_ready records degraded node!
        llm2 = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=10)
        llm2.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm2, "complete", side_effect=[
            LLMResponse(text=json.dumps(plan), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0),
            LLMResponse(text=json.dumps(synth), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0),
        ]):
            out_b = Orchestrator(store=s, resources=CorpusResources(), llm=llm2, mode="adaptive_dag_parallel").run(goal="Unit budget.", actor=actor, max_model_calls=6, include_public_research=True, tool_budget=ToolBudget(0))
        assert "u2" in out_b["degraded_nodes"]
        assert out_b["execution_degraded"] is True
    finally:
        s.close()


# --- P0-3 HTTP 413 / 414 non-retryable ---
@pytest.mark.parametrize("status", [413, 414])
def test_p03_http_413_414_fail_fast(monkeypatch: pytest.MonkeyPatch, status: int) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "dummy-key")
    cfg = RuntimeConfig(provider="groq", model_fast="m", model_deep="m", llm_max_retries=2, llm_min_interval_seconds=0.0)
    llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=5)
    calls = 0

    def _boom(*a, **kw):
        nonlocal calls
        calls += 1
        req = httpx.Request("POST", "https://api.example.invalid/chat/completions")
        raise httpx.HTTPStatusError(f"{status}", request=req, response=httpx.Response(status, request=req))

    with patch("vaidh_app.llm.time.sleep", return_value=None), patch.object(llm, "_dispatch_http", side_effect=_boom):
        with pytest.raises(RuntimeError):
            llm.complete(system_prompt="s", user_prompt="u")
    assert calls == 1
    assert llm.model_calls == 1


# --- P0-4 Generic expected_fact_schema + NormalizedFactEntry + party_metadata ---
def test_p04_generic_schema_validation_and_party_metadata(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "p04g.db")
    try:
        s.add_document(DocumentRecord(document_id="CON-1", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Notice period is 45 days."))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        captured_payloads: list[dict] = []

        def _fake(**kw):
            captured_payloads.append(json.loads(kw["user_prompt"]))
            return LLMResponse(
                text=json.dumps({
                    "outcome": "success",
                    "summary": "Notice is 45 days.",
                    "facts": {"notice_days": "forty-five"},  # wrong type (expected int) + missing required_party!
                    "normalized_facts": {
                        "notice_days": {"value": 45, "status": "verified", "source_doc_id": "CON-1", "source_version": "v1", "speaker_role": "statutory_rule"}
                    },
                    "evidence_ids": ["CON-1"],
                }),
                model="m", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0,
            )

        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm, "complete", side_effect=_fake):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Extract contract notice terms.", actor=actor, max_model_calls=4, include_public_research=False,
                expected_fact_schema={"notice_days": "int", "client_entity": "str"},
                party_metadata={"client_party": "SolarCo", "counterparty": "GridCorp"},
            )
        assert captured_payloads[0]["party_metadata"] == {"client_party": "SolarCo", "counterparty": "GridCorp"}
        assert captured_payloads[0]["expected_fact_schema"] == {"notice_days": "int", "client_entity": "str"}
        assert isinstance(NormalizedFactEntry.model_validate(out["normalized_facts"]["notice_days"]), NormalizedFactEntry)
        assert "invalid_fact_type:notice_days:expected=int:got=str" in out["schema_validation_errors"]
        assert "missing_required_fact:client_entity" in out["schema_validation_errors"]
        assert out["outcome"] == "abstained"
        assert out["outcome_reason"] == "schema_contract_mismatch"
    finally:
        s.close()


# --- P0-5 Strict Receipt Matching & execution_degraded ---
def test_p05_unrelated_receipt_never_hijacks_outcome_and_degraded_enforced(tmp_path: Path) -> None:
    # _derive_execution_outcome rejects unrelated receipt!
    out1, _ = _derive_execution_outcome(
        llm_outcome="needs_approval",
        receipts=[{"action_id": "OTHER_ACTION", "approval_id": "APPR-OTHER", "matter": "M1", "status": "committed"}],
        invalidated_any=False, rejected_any=False, goal_requires_send_without_approval=True,
        requested_action_ids=["REQ_X"], expected_approval_ids={"REQ_X": "APPR-X"}, expected_matter="M1",
        execution_degraded=True,
    )
    assert out1 == "abstained"

    # Approval ID mismatch MUST fail match!
    out2, _ = _derive_execution_outcome(
        llm_outcome="needs_approval",
        receipts=[{"action_id": "REQ_X", "approval_id": "WRONG_APPR", "matter": "M1", "status": "committed"}],
        invalidated_any=False, rejected_any=False, goal_requires_send_without_approval=True,
        requested_action_ids=["REQ_X"], expected_approval_ids={"REQ_X": "APPR-X"}, expected_matter="M1",
    )
    assert out2 == "needs_approval"

    # Exact matching receipt (with mandatory receipt_id, approval_id, matter, run_id) succeeds!
    out3, _ = _derive_execution_outcome(
        llm_outcome="needs_approval",
        receipts=[{
            "receipt_id": "rcpt:REQ_X", "action_id": "REQ_X", "approval_id": "APPR-X",
            "status": "committed", "effect_summary": {"matter": "M1", "run_id": "run-x"},
        }],
        invalidated_any=False, rejected_any=False, goal_requires_send_without_approval=True,
        requested_action_ids=["REQ_X"], expected_approval_ids={"REQ_X": "APPR-X"},
        expected_matter="M1", expected_run_id="run-x",
    )
    assert out3 == "success"

    # Orchestrator rejects unrelated receipt!
    s = SQLiteStore(tmp_path / "p05o.db")
    try:
        s.add_document(DocumentRecord(document_id="E1", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Doc E1."))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm, "complete", return_value=LLMResponse(text=json.dumps({"outcome": "needs_approval", "summary": "Needs approval.", "facts": {}, "evidence_ids": ["E1"]}), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)):
            out_o = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Execute REQ_X.", actor=actor, max_model_calls=4, include_public_research=False,
                execution_receipts=[{"action_id": "UNRELATED_Y", "status": "committed"}],
                requested_action_ids=["REQ_X"],
            )
        assert out_o["outcome"] == "needs_approval"
        assert out_o["outcome_reason"] == "missing_approval"
    finally:
        s.close()
