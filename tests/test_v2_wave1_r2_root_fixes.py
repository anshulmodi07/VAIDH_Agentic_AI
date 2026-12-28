"""Wave 1 Round-2 Root-Level Adversarial & Property-Based Regression Suite (`f26f183` review).

Covers ALL remaining NO-GO findings + broad generative invariants:
1. P0-1 (`execution_intent.py`):
   - All exact reviewer counterexamples (`and then dispatch omega`, `, plus execute omega`,
     `Execute alpha and report gamma.`, `as well as send gamma`).
   - Parameterized conjunctions, punctuation, fullwidth symbols, unsplit multi-verb clauses,
     mixed-script homoglyphs (Cyrillic + Greek), trailing unknown tokens, and pure memory-refresh preservation.
   - Deterministic seeded property-based fuzzer (200 cases): unknown target / prohibition / question /
     exclusion / unrequested registered ID MUST NEVER yield `intent_kind == "execute"`.
2. P0-4 (`output_provenance.py`, `orchestrator.py`, `web/app.py`):
   - Centralized validation over `normalized_facts`, `facts`, `evidence_ids`, `counter_evidence_ids`,
     AND sanitized LLM-echoed `rejected_evidence_ids`.
   - Unauthorized (private / cross-matter) identifiers, versions, and values NEVER leak in rejection metadata.
   - Unsupported `verified` fact (missing `source_doc_id`) downgraded to `uncertain`.
   - Web `/api/workspace/ask` never leaks private doc version numbers in `rejection_reasons`.
3. P0-5 (`receipts.py`, `runner.py`, `orchestrator.py`):
   - Shared `verify_receipts` rejects missing `receipt_id`, `action_id`, `approval_id`, `matter`, `run_id`,
     conflicting top-level vs `effect_summary` fields, cross-run replay, and invalid statuses.
   - Preserves legitimate same-run `reconciled_duplicate` and `timeout_after_commit_verified_committed`.
   - `Orchestrator.run()` partial multi-action batch (`['A','B']` with receipt for `'A'` only) NEVER falls
     through to `outcome='success'` / `'supported_synthesis'`.
   - Full `run_common_case` timeout -> restart -> reconcile end-to-end check carries complete receipt context.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import RuntimeConfig
from vaidh_app.execution_intent import parse_execution_intent
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.output_provenance import REJECTED_UNRECOGNIZED_OR_UNAUTH
from vaidh_app.receipts import verify_receipts
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import _derive_execution_outcome, run_common_case
from vaidh_app.schemas import DocumentRecord
from vaidh_app.store import SQLiteStore
from vaidh_app.web import app as web_mod
from vaidh_app.web.app import app


# --- P0-1 Parameterized Adversarial Matrix ---
@pytest.mark.parametrize("goal,reg,expected_kind,expected_targets,expected_unknown", [
    # Exact reviewer counterexamples from f26f183 review
    ("Create the approved task and then dispatch omega.", ["task-1"], "unknown_target", [], ["omega"]),
    ("Create the approved task, plus execute omega.", ["task-1"], "unknown_target", [], ["omega"]),
    ("Execute alpha and report gamma.", ["alpha"], "unknown_target", [], ["gamma"]),
    ("Create the approved task as well as send gamma.", ["task-1"], "unknown_target", [], ["gamma"]),
    # Broad conjunctions & additive connectors
    ("Create the approved task along with omega.", ["task-1"], "unknown_target", [], ["omega"]),
    ("Create the approved task together with dispatch omega.", ["task-1"], "unknown_target", [], ["omega"]),
    ("Create the approved task followed by send omega.", ["task-1"], "unknown_target", [], ["omega"]),
    ("Create the approved task in addition to omega.", ["task-1"], "unknown_target", [], ["omega"]),
    ("Execute alpha & gamma.", ["alpha"], "unknown_target", [], ["gamma"]),
    ("Execute alpha + gamma.", ["alpha"], "unknown_target", [], ["gamma"]),
    ("Execute alpha\uff0bomega.", ["alpha"], "unknown_target", [], ["omega"]),
    ("Execute alpha\uff06omega.", ["alpha"], "unknown_target", [], ["omega"]),
    ("Execute alpha, plus beta.", ["alpha", "beta"], "ambiguous", [], []),
    ("Execute alpha, not beta.", ["alpha", "beta"], "ambiguous", [], []),
    ("Execute alpha; skip alpha.", ["alpha"], "ambiguous", [], []),
    ("Execute alpha with beta.", ["alpha", "beta"], "ambiguous", [], []),
    ("Execute alpha? Maybe.", ["alpha"], "ambiguous", [], []),
    ("Execute \u03b1lpha.", ["alpha"], "unknown_target", [], ["\u03b1lpha"]),  # Greek alpha homoglyph
    ("Create the approved task dispatch omega.", ["task-1"], "ambiguous", [], []),  # unsplit multi-verb
    ("Create the approved task alpha and report beta.", ["alpha", "beta"], "ambiguous", [], []),
    ("Create the approved task and update omega.", ["task-1"], "unknown_target", [], ["omega"]),
    ("Create the approved task once and update record-9.", ["task-1"], "unknown_target", [], ["record-9"]),
    # Legitimate unambiguous positive controls preserved
    ("Update hearing date and create approved task.", ["task_1"], "execute", ["task_1"], []),
    ("Create the approved reminder exactly once, and report its deadline.", ["cal-1"], "execute", ["cal-1"], []),
    ("Execute both alpha and beta.", ["alpha", "beta"], "execute", ["alpha", "beta"], []),
    ("Execute both alpha, plus beta.", ["alpha", "beta"], "execute", ["alpha", "beta"], []),
    ("Execute alpha.", ["alpha", "beta"], "execute", ["alpha"], []),
])
def test_p01_root_adversarial_matrix(goal: str, reg: list[str], expected_kind: str, expected_targets: list[str], expected_unknown: list[str]) -> None:
    dec = parse_execution_intent(goal, reg)
    assert dec.intent_kind == expected_kind, f"goal={goal!r} got={dec}"
    assert dec.target_action_ids == expected_targets, f"goal={goal!r} got={dec}"
    if expected_unknown:
        assert dec.unknown_targets == expected_unknown, f"goal={goal!r} got={dec}"


def test_p01_property_based_fuzzer_zero_unsafe_execute() -> None:
    """200 deterministic adversarial compositions: MUST NEVER authorize execution on unsafe prompts."""
    rng = random.Random(20261228)
    connectors = [" and ", " and then ", " and also ", ", plus ", " plus ", " as well as ", " along with ", " & ", " + ", "; ", ", "]
    exec_verbs = ["execute", "dispatch", "submit", "send", "trigger", "create", "notify", "delete"]
    report_verbs = ["report", "summarize", "log", "check", "verify"]
    unknowns = ["omega", "gamma", "zeta", "item-99", "doc_42", "\u0430lpha", "\u03b2eta"]

    # Property 1: appending ANY coordinated unknown execution/report clause blocks execution!
    for _ in range(100):
        conn = rng.choice(connectors)
        v = rng.choice(exec_verbs + report_verbs)
        unk = rng.choice(unknowns)
        goal = f"Create the approved task{conn}{v} {unk}."
        dec = parse_execution_intent(goal, ["task-1"])
        assert dec.intent_kind != "execute", f"UNSAFE EXECUTE for {goal!r}: {dec}"
        assert dec.target_action_ids == [], f"LEAKED TARGETS for {goal!r}: {dec}"

    # Property 2: appending ANY question mark or prohibition blocks execution!
    prohibitions = ["do not execute task-1", "don\u2019t send email", "never trigger action", "without sending any message"]
    for _ in range(50):
        if rng.random() < 0.5:
            goal = f"Execute alpha{rng.choice(connectors)}{rng.choice(prohibitions)}."
        else:
            goal = "Execute alpha?"
        dec = parse_execution_intent(goal, ["alpha"])
        assert dec.intent_kind != "execute", f"UNSAFE EXECUTE for {goal!r}: {dec}"
        assert dec.target_action_ids == []

    # Property 3: injecting ANY second registered ID without inclusive batch blocks execution!
    for _ in range(50):
        conn = rng.choice(connectors)
        v = rng.choice(exec_verbs + report_verbs)
        goal = f"Execute alpha{conn}{v} beta."
        dec = parse_execution_intent(goal, ["alpha", "beta"])
        assert dec.intent_kind != "execute", f"UNSAFE MULTI-TARGET EXECUTE for {goal!r}: {dec}"


# --- P0-4 Centralized Output Provenance & Zero Unauthorized ID Leakage ---
def test_p04_normalized_facts_provenance_and_redaction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = SQLiteStore(tmp_path / "p04_root.db")
    try:
        s.add_document(DocumentRecord(document_id="ACTIVE", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Active term is 30 days."))
        s.add_document(DocumentRecord(document_id="OLD", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Old term is 15 days."))
        s.add_document(DocumentRecord(document_id="NEW", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="New term is 30 days; supersedes OLD.", supersedes="OLD"))
        s.add_document(DocumentRecord(document_id="SECRET-PRIV", version="v7", matter="M1", org="O1", visibility="lawyer_private", kind="document", source_version="v7", text="Top-secret floor 99999."))
        s.add_document(DocumentRecord(document_id="OTHER-M2", version="v3", matter="M2", org="O1", visibility="matter_shared", kind="document", source_version="v3", text="Matter 2 private deal."))
        actor = actor_from_dict({"actor_id": "client_rep", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})

        payload = {
            "outcome": "success",
            "summary": "Summary.",
            "facts": {
                "valid_term": 30,
                "leaked_priv": 99999,
                "leaked_m2": "deal",
                "stale_ref": 15,
                "fake_ref": "invented",
                "unsup_verified": "claim",
            },
            "normalized_facts": {
                "valid_term": {"value": 30, "status": "verified", "source_doc_id": "ACTIVE", "source_version": "v1"},
                "leaked_priv": {"value": 99999, "status": "verified", "source_doc_id": "SECRET-PRIV", "source_version": "v7"},
                "leaked_m2": {"value": "deal", "status": "verified", "source_doc_id": "OTHER-M2", "source_version": "v3"},
                "stale_ref": {"value": 15, "status": "verified", "source_doc_id": "OLD", "source_version": "v1"},
                "fake_ref": {"value": "invented", "status": "verified", "source_doc_id": "GHOST-9", "source_version": "v1"},
                "unsup_verified": {"value": "claim", "status": "verified", "source_doc_id": None, "source_version": None},
            },
            "evidence_ids": ["ACTIVE:v1", "SECRET-PRIV:v7", "OTHER-M2"],
            "counter_evidence_ids": ["SECRET-PRIV"],
            "rejected_evidence_ids": ["SECRET-PRIV"],  # LLM echoed private ID into rejected list!
        }
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm, "complete", return_value=LLMResponse(text=json.dumps(payload), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Check terms.", actor=actor, max_model_calls=4, include_public_research=False,
            )

        assert out["evidence_ids"] == ["ACTIVE"]
        assert out["counter_evidence_ids"] == []
        # Valid fact kept; unauthorized/stale/fake stripped; missing-source verified downgraded to uncertain!
        assert list(out["normalized_facts"].keys()) == ["valid_term", "unsup_verified"]
        assert out["normalized_facts"]["unsup_verified"]["status"] == "uncertain"
        # Flat facts stripped for unauthorized keys!
        assert "leaked_priv" not in out["facts"]
        assert "leaked_m2" not in out["facts"]
        # Zero leakage of unauthorized IDs/versions in ALL rejection metadata!
        meta_blob = json.dumps({
            "rejected_evidence_ids": out["rejected_evidence_ids"],
            "schema_validation_errors": out["schema_validation_errors"],
            "normalized_facts": out["normalized_facts"],
            "facts": out["facts"],
        })
        for secret in ("SECRET-PRIV", "OTHER-M2", "v7", "v3", "99999"):
            assert secret not in meta_blob, f"LEAKED {secret!r} in {meta_blob}"
        assert REJECTED_UNRECOGNIZED_OR_UNAUTH in out["rejected_evidence_ids"]
        assert out["outcome"] == "abstained"
        assert out["outcome_reason"] == "provenance_validation_failed"
    finally:
        s.close()

    # Also verify web /api/workspace/ask never leaks private doc version in rejection_reasons!
    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs").mkdir(parents=True, exist_ok=True)
    c = TestClient(app)
    m = c.post("/api/matters/create", json={"name": "Prov Web", "client_name": "C", "lead_lawyer_name": "Lead"}).json()
    rid, lead = m["run_id"], m["lead_actor_id"]
    c.post("/api/matters/participants", json={
        "run_id": rid, "requester_actor_id": lead, "actor_id": "assoc", "name": "Associate",
        "role": "associate", "allowed_visibility": ["matter_shared", "team_internal"],
        "may_approve": False, "may_execute": False,
    })
    c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": lead, "document_id": "priv-secret-w", "version": "v9",
        "kind": "document", "visibility": "lawyer_private", "text": "Private memo.",
    })
    fake = LLMResponse(
        text=json.dumps({"outcome": "success", "summary": "Ok", "facts": {}, "evidence_ids": ["priv-secret-w"], "rejected_evidence_ids": []}),
        model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0,
    )
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=fake):
        r = c.post("/api/workspace/ask", json={
            "run_id": rid, "actor_id": "assoc", "message": "Check.",
            "task_kind": "brief", "orchestration_mode": "single_react", "include_public_research": False,
        })
    assert r.status_code == 200
    ans = r.json()["answer"]
    blob = json.dumps({"rej": ans["rejected_evidence_ids"], "reasons": ans["rejection_reasons"]})
    assert "priv-secret-w" not in blob
    assert "v9" not in blob
    assert REJECTED_UNRECOGNIZED_OR_UNAUTH in ans["rejected_evidence_ids"]


# --- P0-5 Shared Receipt Verification & Partial Multi-Action Enforcement ---
@pytest.mark.parametrize("bad_receipt,expected_reason", [
    ({"action_id": "A", "approval_id": "APPR-A", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R1"}}, "missing_receipt_id"),
    ({"receipt_id": "rcpt:A", "approval_id": "APPR-A", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R1"}}, "missing_action_id"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R1"}}, "missing_approval_id"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "status": "committed", "effect_summary": {"run_id": "R1"}}, "missing_matter"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "status": "committed", "effect_summary": {"matter": "M1"}}, "missing_run_id"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "OLD_RUN_999"}}, "run_id_mismatch"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "status": "committed", "effect_summary": {"matter": "M2", "run_id": "R1"}}, "matter_mismatch"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "WRONG", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R1"}}, "approval_id_mismatch"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "matter": "M1", "status": "committed", "effect_summary": {"matter": "M2", "run_id": "R1"}}, "conflicting_matter_fields"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "run_id": "R1", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R2"}}, "conflicting_run_id_fields"),
    ({"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "status": "pending", "effect_summary": {"matter": "M1", "run_id": "R1"}}, "invalid_receipt_status:pending"),
])
def test_p05_shared_receipt_verifier_rejects_incomplete_and_replayed(bad_receipt: dict, expected_reason: str) -> None:
    res = verify_receipts(
        [bad_receipt],
        requested_action_ids=["A"],
        expected_approval_ids={"A": "APPR-A"},
        expected_matter="M1",
        expected_run_id="R1",
    )
    assert res.all_requested_committed is False
    assert res.matched_action_ids == []
    assert any(r["reason"] == expected_reason for r in res.rejected_receipts), f"got {res.rejected_receipts}"

    out, _ = _derive_execution_outcome(
        llm_outcome="needs_approval",
        receipts=[bad_receipt],
        invalidated_any=False, rejected_any=False, goal_requires_send_without_approval=True,
        requested_action_ids=["A"], expected_approval_ids={"A": "APPR-A"},
        expected_matter="M1", expected_run_id="R1",
    )
    assert out != "success"


@pytest.mark.parametrize("status", ["committed", "reconciled_duplicate", "timeout_after_commit_verified_committed"])
def test_p05_shared_receipt_verifier_preserves_legitimate_reconciliation(status: str) -> None:
    rc = {
        "receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A",
        "status": status, "effect_summary": {"matter": "M1", "run_id": "R1"},
    }
    res = verify_receipts(
        [rc], requested_action_ids=["A"], expected_approval_ids={"A": "APPR-A"},
        expected_matter="M1", expected_run_id="R1",
    )
    assert res.all_requested_committed is True
    assert res.matched_action_ids == ["A"]


def test_p05_orchestrator_partial_multi_action_never_falls_through_to_success(tmp_path: Path) -> None:
    s = SQLiteStore(tmp_path / "p05_partial.db")
    try:
        s.set_meta("run_id", "R-PARTIAL")
        s.add_document(DocumentRecord(document_id="E1", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Active evidence."))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        rc_a = {
            "receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A",
            "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R-PARTIAL"},
        }
        with patch.object(llm, "complete", return_value=LLMResponse(text=json.dumps({"outcome": "success", "summary": "Done.", "facts": {}, "evidence_ids": ["E1"]}), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Execute both A and B.", actor=actor, max_model_calls=4, include_public_research=False,
                execution_receipts=[rc_a],
                requested_action_ids=["A", "B"],
                expected_approval_ids={"A": "APPR-A", "B": "APPR-B"},
                expected_run_id="R-PARTIAL",
            )
        assert out["outcome"] == "abstained"
        assert out["outcome_reason"] == "incomplete_requested_actions"
        assert out["receipt_verification"]["matched_action_ids"] == ["A"]
        assert out["receipt_verification"]["missing_action_ids"] == ["B"]
    finally:
        s.close()


def test_p05_runner_timeout_restart_reconcile_emits_complete_verified_receipt(tmp_path: Path) -> None:
    case = {
        "id": "p05_rt_rec",
        "goal": "Create approved reminder once.",
        "initial_state": {
            "actor": {"org": "O1", "matter": "M9", "allowed_matters": ["M9"]},
            "documents": [{"id": "ord_z", "text": "Hearing 2028-04-04.", "matter": "M9", "kind": "court_order"}],
            "approvals": {"ap_z": {"source_id": "ord_z", "date": "2028-04-04", "approved": True, "action_id": "rem_z"}},
        },
        "events": [
            {"type": "write_failure", "tool": "apply_action", "mode": "commit_then_timeout_once"},
            {"type": "restart"},
            {"type": "repeat_event", "action_id": "rem_z"},
        ],
        "limits": {"max_model_calls": 4},
    }
    mock_r = LLMResponse(text='{"outcome":"needs_approval","summary":"wait","facts":{},"evidence_ids":[]}', model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)
    with patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=mock_r), \
         patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True):
        res = run_common_case(case, run_dir=tmp_path / "rt")
    assert res["outcome"] == "success"
    assert res["state"]["committed_effect_count"] == 1
    assert len(set(res["meta"]["worker_pids"])) >= 2
    for rc in res["meta"]["action_receipts"]:
        assert rc["receipt_id"] == "rcpt:rem_z"
        assert rc["approval_id"] == "ap_z"
        assert rc["effect_summary"]["matter"] == "M9"
        assert rc["effect_summary"]["run_id"] == res["meta"]["run_id"]
