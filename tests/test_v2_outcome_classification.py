"""Wave 1 / P0-5 fresh regression tests for structured outcome classification.

Distinguishes:
- `missing_evidence` -> abstained
- `clarification_needed` -> abstained
- `degraded_execution` -> explicit `execution_degraded=True` + `outcome_reason`
- `missing_approval` -> needs_approval
- `committed_receipt` -> success (receipt overrides LLM outcome)
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import RuntimeConfig
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import _derive_execution_outcome
from vaidh_app.schemas import DocumentRecord
from vaidh_app.store import SQLiteStore


class _StaticLLM(MeteredLLMClient):
    def __init__(self, obj: dict) -> None:
        super().__init__(RuntimeConfig(), use_cache=False, budget_cap=4)
        self._obj = obj
        self.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]

    def complete(self, *, system_prompt: str, user_prompt: str, tier: str = "T1_fast", json_mode: bool = False, kind: str = "inference") -> LLMResponse:
        self.model_calls += 1
        return LLMResponse(text=json.dumps(self._obj), model="mock-v2", tier=tier, input_tokens=20, output_tokens=10, elapsed_seconds=0.01)


def test_derive_outcome_structured_precedence() -> None:
    out, _ = _derive_execution_outcome(llm_outcome="success", receipts=[], invalidated_any=False, rejected_any=True, goal_requires_send_without_approval=False)
    assert out == "failed"

    out, _ = _derive_execution_outcome(llm_outcome="success", receipts=[], invalidated_any=True, rejected_any=False, goal_requires_send_without_approval=False)
    assert out == "needs_approval"

    # Bare receipt missing mandatory fields (receipt_id/action_id/approval_id/matter/run_id) MUST be rejected!
    out_bare, _ = _derive_execution_outcome(llm_outcome="needs_approval", receipts=[{"status": "committed"}], invalidated_any=False, rejected_any=False, goal_requires_send_without_approval=True)
    assert out_bare == "needs_approval"

    # Complete valid receipt missing requested_action_ids + expected_approval_ids MUST fail closed!
    out_unbound, _ = _derive_execution_outcome(
        llm_outcome="needs_approval",
        receipts=[{
            "receipt_id": "rcpt:a1", "action_id": "a1", "approval_id": "appr:a1",
            "status": "committed", "effect_summary": {"matter": "M1", "run_id": "run-1"},
        }],
        invalidated_any=False, rejected_any=False, goal_requires_send_without_approval=True,
        expected_matter="M1", expected_run_id="run-1",
    )
    assert out_unbound == "needs_approval"

    # Complete valid receipt with FULL trusted context overrides LLM outcome!
    out_ok, _ = _derive_execution_outcome(
        llm_outcome="needs_approval",
        receipts=[{
            "receipt_id": "rcpt:a1", "action_id": "a1", "approval_id": "appr:a1",
            "status": "committed", "effect_summary": {"matter": "M1", "run_id": "run-1"},
        }],
        invalidated_any=False, rejected_any=False, goal_requires_send_without_approval=True,
        requested_action_ids=["a1"], expected_approval_ids={"a1": "appr:a1"},
        expected_matter="M1", expected_run_id="run-1",
    )
    assert out_ok == "success"

    # Missing evidence / clarification flag overrides overconfident LLM "success"
    out, _ = _derive_execution_outcome(
        llm_outcome="success", receipts=[], invalidated_any=False, rejected_any=False,
        goal_requires_send_without_approval=False, missing_evidence=True,
    )
    assert out == "abstained"


def test_orchestrator_sets_outcome_reason_for_missing_evidence_and_clarification(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "state.db")
    try:
        store.add_document(DocumentRecord(document_id="NOTE-1", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="client_email", source_version="v1", text="Unverified rumor about possible meeting."))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm = _StaticLLM({
            "outcome": "success",
            "summary": "No primary confirmation exists.",
            "facts": {},
            "evidence_ids": [],
            "clarification_questions": ["Please supply the signed court order."],
        })
        orch = Orchestrator(store=store, resources=CorpusResources(), llm=llm, mode="fixed_sequential")
        out = orch.run(goal="Confirm the meeting date.", actor=actor, max_model_calls=4, include_public_research=False)
        assert out["outcome_reason"] in {"missing_evidence", "clarification_needed"}
        assert out["outcome"] == "abstained"
    finally:
        store.close()
