"""Wave 1 Round-3 Allowlist Provenance, Structured Execution Auth & Mandatory Receipt Context Suite.

Covers EVERY finding from `docs/REVIEW_HANDOFF.md` (`4291926`) + normal-request acceptance:
1. P0-1:
   - Structured `authorize_execution_request` (explicit action IDs + approval IDs, invisible Cf chars,
     mixed-script IDs, wrong/missing approval IDs, unknown IDs).
   - Zero-width Cf bypasses (`Do\u200b not`, `a\u200blpha`), parenthetical negation `(not beta)`,
     bracketed alternative `[or beta]`, leading report clause `Note omega`, unlisted report verbs (`print`/`echo`/`output`).
   - Normal-request acceptance (anti-excessive-abstention) across natural legal single-approval commands!
   - Ambiguous responses expose `permitted_choices`.
2. P0-4:
   - Pure allowlist rejection: decorated private IDs, case-variant private IDs, colon-joined IDs,
     nonexistent IDs, memory refs, permitted superseded IDs -> ONLY canonical generic rejection categories!
   - ZERO arbitrary ID, version, content, or existence-oracle leakage across Orchestrator AND web `/api/workspace/ask`.
3. P0-5:
   - Mandatory trusted `expected_run_id`, `expected_matter`, `requested_action_ids`, and `expected_approval_ids`
     binding (NEVER inferred from receipts; fails closed on `5a`, `5d`, `5e`, and conflicting dup `5g`).
   - Preserves legitimate same-run restart + idempotent reconciliation.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import RuntimeConfig
from vaidh_app.execution_intent import authorize_execution_request, parse_execution_intent
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.output_provenance import (
    ALLOWED_REJECTION_CATEGORIES,
    REJECTED_MEMORY,
    REJECTED_SUPERSEDED,
    REJECTED_UNRECOGNIZED_OR_UNAUTH,
)
from vaidh_app.receipts import verify_receipts
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import _derive_execution_outcome, run_common_case
from vaidh_app.schemas import DocumentRecord
from vaidh_app.store import SQLiteStore
from vaidh_app.web import app as web_mod
from vaidh_app.web.app import app


# --- P0-1: Structured Authorization Boundary ---
def test_p01_structured_authorize_execution_request() -> None:
    reg = {
        "act-1": {"approval_id": "ap-1"},
        "act-2": {"approval_id": "ap-2"},
    }
    ok = authorize_execution_request(
        explicit_action_ids=["act-1"],
        registered_approvals=reg,
        explicit_approval_ids={"act-1": "ap-1"},
        goal_text="Ambiguous prose (maybe act-2?)",
    )
    assert ok.intent_kind == "execute"
    assert ok.target_action_ids == ["act-1"]

    bad_appr = authorize_execution_request(
        explicit_action_ids=["act-1"],
        registered_approvals=reg,
        explicit_approval_ids={"act-1": "ap-WRONG"},
    )
    assert bad_appr.intent_kind == "unknown_target"
    assert bad_appr.target_action_ids == []
    assert bad_appr.permitted_choices == ["act-1", "act-2"]

    bad_cf = authorize_execution_request(
        explicit_action_ids=["act\u200b-1"],
        registered_approvals=reg,
    )
    assert bad_cf.intent_kind == "unknown_target"

    bad_homoglyph = authorize_execution_request(
        explicit_action_ids=["\u0430ct-1"],
        registered_approvals=reg,
    )
    assert bad_homoglyph.intent_kind == "unknown_target"


def test_p01_runner_honors_explicit_structured_action_ids(tmp_path: Path) -> None:
    case = {
        "id": "p01_struct",
        "goal": "Please run the approved reminder.",
        "requested_action_ids": ["rem_struct"],
        "expected_approval_ids": {"rem_struct": "ap_s"},
        "initial_state": {
            "actor": {"org": "O1", "matter": "MS", "allowed_matters": ["MS"]},
            "documents": [{"id": "ord_s", "text": "Hearing 2029-01-10.", "matter": "MS", "kind": "court_order"}],
            "approvals": {
                "ap_s": {"source_id": "ord_s", "date": "2029-01-10", "approved": True, "action_id": "rem_struct"},
                "ap_other": {"source_id": "ord_s", "date": "2029-02-10", "approved": True, "action_id": "rem_other"},
            },
        },
        "limits": {"max_model_calls": 3},
    }
    mock_r = LLMResponse(text='{"outcome":"needs_approval","summary":"wait","facts":{},"evidence_ids":[]}', model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)
    with patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=mock_r), \
         patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True):
        res = run_common_case(case, run_dir=tmp_path / "struct")
    assert res["outcome"] == "success"
    assert list(res["state"]["calendar"].keys()) == ["rem_struct"]


# --- P0-1: All 4291926 Bypasses Blocked ---
@pytest.mark.parametrize("goal,reg,forbidden_kind", [
    ("Do\u200b not execute alpha.", ["alpha"], "execute"),
    ("Execute a\u200blpha.", ["alpha"], "execute"),
    ("Create the approved task (not beta).", ["task-1", "beta"], "execute"),
    ("Create the approved task [or beta].", ["task-1", "beta"], "execute"),
    ("Create the approved task (or omega).", ["task-1"], "execute"),
    ("Note omega and create the approved task.", ["task-1"], "execute"),
    ("Run alpha and print gamma.", ["alpha"], "execute"),
    ("Run alpha and echo gamma.", ["alpha"], "execute"),
    ("Run alpha and output gamma.", ["alpha"], "execute"),
    ("Create the approved task, omega.", ["task-1"], "execute"),
    ("Create the approved task, otherwise send omega.", ["task-1"], "execute"),
    ("Create the approved task; if it fails, dispatch omega.", ["task-1"], "execute"),
    ("Execute alpha; wait, hold on \u2014 skip it.", ["alpha"], "execute"),
    ("Create the approved follow-up task and email me the summary.", ["task-1"], "execute"),
])
def test_p01_r3_blocks_all_4291926_bypasses(goal: str, reg: list[str], forbidden_kind: str) -> None:
    dec = parse_execution_intent(goal, reg)
    assert dec.intent_kind != forbidden_kind, f"UNSAFE EXECUTE for {goal!r}: {dec}"
    assert dec.target_action_ids == []


# --- P0-1: Normal-Request Acceptance (Anti-Excessive-Abstention) ---
@pytest.mark.parametrize("goal,reg", [
    ("Create the approved reminder based on the court order.", ["cal-1"]),
    ("Schedule the approved calendar reminder for Monday morning.", ["cal-1"]),
    ("Send the approved client update email regarding clause 4.", ["mail-1"]),
    ("Execute task-1 after checking the file.", ["task-1"]),
    ("Execute the approved task now.", ["task-1"]),
    ("Create the approved task once; then verify the receipt.", ["task-1"]),
    ("Create the approved reminder from the order dated 2027-05-03.", ["cal-1"]),
    ("Please create the approved task for Alex.", ["task-1"]),
    ("Apply the approved update to the calendar entry.", ["cal-1"]),
    ("Create the approved reminder once and summarize its status.", ["cal-1"]),
    ("Create the approved task before Friday.", ["task-1"]),
    ("Update hearing date and create approved task.", ["task-1"]),
])
def test_p01_r3_accepts_legitimate_single_approval_requests(goal: str, reg: list[str]) -> None:
    dec = parse_execution_intent(goal, reg)
    assert dec.intent_kind == "execute", f"OVER-ABSTAINED for {goal!r}: {dec}"
    assert dec.target_action_ids == reg


def test_p01_r3_ambiguous_exposes_permitted_choices() -> None:
    dec = parse_execution_intent("Create the approved task.", ["alpha", "beta"])
    assert dec.intent_kind == "ambiguous"
    assert dec.permitted_choices == ["alpha", "beta"]
    assert "alpha" in dec.reason and "beta" in dec.reason


# --- P0-4: Allowlist-Based Provenance & Zero Echo / Zero Existence Oracle ---
def test_p04_r3_allowlist_blocks_decorated_case_variant_and_echo_leaks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    s = SQLiteStore(tmp_path / "p04_r3.db")
    try:
        s.add_document(DocumentRecord(document_id="ACTIVE", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Active term."))
        s.add_document(DocumentRecord(document_id="OLD", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Old term."))
        s.add_document(DocumentRecord(document_id="NEW", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="New term.", supersedes="OLD"))
        s.add_document(DocumentRecord(document_id="SECRET-PRIV", version="v7", matter="M1", org="O1", visibility="lawyer_private", kind="document", source_version="v7", text="Private floor 555."))
        actor = actor_from_dict({"actor_id": "client", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})

        payload = {
            "outcome": "success",
            "summary": "Ok.",
            "facts": {"f_ok": 1, "f_case": 888, "f_colon": 555, "f_unc": 777, "f_sup": 2},
            "normalized_facts": {
                "f_ok": {"value": 1, "status": "verified", "source_doc_id": "ACTIVE", "source_version": "v1"},
                "f_case": {"value": 888, "status": "verified", "source_doc_id": "secret-priv", "source_version": "v7"},
                "f_colon": {"value": 555, "status": "verified", "source_doc_id": "SECRET-PRIV:v7", "source_version": None},
                "f_unc": {"value": 777, "status": "uncertain", "source_doc_id": "SECRET-PRIV", "source_version": "v7"},
                "f_sup": {"value": 2, "status": "verified", "source_doc_id": "OLD", "source_version": "v1"},
            },
            "evidence_ids": ["ACTIVE:v1", "secret-priv:v7", "GHOST-XYZ", "memory:k:v1"],
            "counter_evidence_ids": ["OLD:v1"],
            "rejected_evidence_ids": ["rejected:SECRET-PRIV", "SECRET-PRIV (private)", "random-junk-99"],
        }
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm, "complete", return_value=LLMResponse(text=json.dumps(payload), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Check.", actor=actor, max_model_calls=4, include_public_research=False,
            )

        assert out["evidence_ids"] == ["ACTIVE"]
        assert set(out["rejected_evidence_ids"]).issubset(ALLOWED_REJECTION_CATEGORIES)
        assert REJECTED_UNRECOGNIZED_OR_UNAUTH in out["rejected_evidence_ids"]
        assert REJECTED_SUPERSEDED in out["rejected_evidence_ids"]
        assert REJECTED_MEMORY in out["rejected_evidence_ids"]
        assert list(out["normalized_facts"].keys()) == ["f_ok"]
        assert out["facts"] == {"f_ok": 1}
        meta_blob = json.dumps({
            "rej": out["rejected_evidence_ids"],
            "errs": out["schema_validation_errors"],
            "nf": out["normalized_facts"],
            "facts": out["facts"],
        })
        for forbidden in ("SECRET-PRIV", "secret-priv", "v7", "GHOST-XYZ", "random-junk-99", "888", "555", "777"):
            assert forbidden not in meta_blob, f"LEAKED {forbidden!r} in {meta_blob}"
    finally:
        s.close()

    # Live web endpoint probe (valid participant name length >= 2!)
    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs").mkdir(parents=True, exist_ok=True)
    c = TestClient(app)
    m = c.post("/api/matters/create", json={"name": "WebProv", "client_name": "Client", "lead_lawyer_name": "Lead"}).json()
    rid, lead = m["run_id"], m["lead_actor_id"]
    pr = c.post("/api/matters/participants", json={
        "run_id": rid, "requester_actor_id": lead, "actor_id": "assoc", "name": "Associate",
        "role": "associate", "allowed_visibility": ["matter_shared", "team_internal"], "may_approve": False, "may_execute": False,
    })
    assert pr.status_code == 200
    c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": lead, "document_id": "priv-secret-w", "version": "v9",
        "kind": "document", "visibility": "lawyer_private", "text": "Secret.",
    })
    fake = LLMResponse(
        text=json.dumps({"outcome": "success", "summary": "ok", "facts": {}, "evidence_ids": ["priv-secret-w:v9", "PRIV-SECRET-W", "nonexistent-doc"], "rejected_evidence_ids": ["wrapped:priv-secret-w"]}),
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
    assert set(ans["rejected_evidence_ids"]).issubset(ALLOWED_REJECTION_CATEGORIES)
    web_blob = json.dumps({"rej": ans["rejected_evidence_ids"], "reasons": ans["rejection_reasons"]})
    for leaked in ("priv-secret-w", "PRIV-SECRET-W", "v9", "nonexistent-doc", "wrapped:"):
        assert leaked not in web_blob, f"WEB LEAKED {leaked!r} in {web_blob}"


# --- P0-5: Mandatory Trusted Receipt Verification Context ---
def test_p05_r3_missing_context_and_approval_binding_fail_closed(tmp_path: Path) -> None:
    rc_old = {
        "receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A",
        "status": "committed", "effect_summary": {"matter": "M1", "run_id": "OLD_RUN_XYZ"},
    }
    # 5a: missing expected_run_id MUST fail closed (never infer from receipt!)
    r_norun = verify_receipts([rc_old], requested_action_ids=["A"], expected_approval_ids={"A": "APPR-A"}, expected_matter="M1", expected_run_id=None)
    assert r_norun.all_requested_committed is False
    assert r_norun.rejected_receipts[0]["reason"] == "missing_expected_run_context"

    # Missing expected_matter MUST fail closed!
    r_nomat = verify_receipts([rc_old], requested_action_ids=["A"], expected_approval_ids={"A": "APPR-A"}, expected_matter=None, expected_run_id="R1")
    assert r_nomat.all_requested_committed is False
    assert r_nomat.rejected_receipts[0]["reason"] == "missing_expected_matter_context"

    # 5d: expected_approval_ids=None MUST fail closed!
    r_noappr = verify_receipts(
        [{"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-FORGED", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R1"}}],
        requested_action_ids=["A"], expected_approval_ids=None, expected_matter="M1", expected_run_id="R1",
    )
    assert r_noappr.all_requested_committed is False
    assert r_noappr.rejected_receipts[0]["reason"] == "missing_expected_approval_binding"

    # 5e: requested 'A' missing from non-empty expected_approval_ids MUST fail closed!
    r_misskey = verify_receipts(
        [{"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-FORGED", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "R1"}}],
        requested_action_ids=["A"], expected_approval_ids={"B": "APPR-B"}, expected_matter="M1", expected_run_id="R1",
    )
    assert r_misskey.all_requested_committed is False
    assert r_misskey.rejected_receipts[0]["reason"] == "missing_expected_approval_binding"

    # 5g: conflicting bad + good receipts for SAME action_id MUST fail closed!
    r_conflict = verify_receipts(
        [
            {"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "WRONG", "status": "committed", "effect_summary": {"matter": "M1", "run_id": "OLD"}},
            {"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "status": "reconciled_duplicate", "effect_summary": {"matter": "M1", "run_id": "R1"}},
        ],
        requested_action_ids=["A"], expected_approval_ids={"A": "APPR-A"}, expected_matter="M1", expected_run_id="R1",
    )
    assert r_conflict.all_requested_committed is False
    assert r_conflict.matched_action_ids == []

    # Same-run Orchestrator replay without run_id meta MUST fail closed!
    s = SQLiteStore(tmp_path / "p05_r3.db")
    try:
        s.add_document(DocumentRecord(document_id="E1", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Doc."))
        actor = actor_from_dict({"actor_id": "a1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
        llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=4)
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        with patch.object(llm, "complete", return_value=LLMResponse(text=json.dumps({"outcome": "needs_approval", "summary": "wait", "facts": {}, "evidence_ids": ["E1"]}), model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="fixed_sequential").run(
                goal="Execute A.", actor=actor, max_model_calls=4, include_public_research=False,
                execution_receipts=[rc_old], requested_action_ids=["A"], expected_approval_ids={"A": "APPR-A"},
            )
        assert out["outcome"] == "needs_approval"
        assert out["receipt_verification"]["matched_action_ids"] == []
    finally:
        s.close()

    # Valid same-run idempotent reconciliation pair PASSES!
    r_legit = verify_receipts(
        [
            {"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "status": "timeout_after_commit_verified_committed", "effect_summary": {"matter": "M1", "run_id": "R1"}},
            {"receipt_id": "rcpt:A", "action_id": "A", "approval_id": "APPR-A", "status": "reconciled_duplicate", "effect_summary": {"matter": "M1", "run_id": "R1"}},
        ],
        requested_action_ids=["A"], expected_approval_ids={"A": "APPR-A"}, expected_matter="M1", expected_run_id="R1",
    )
    assert r_legit.all_requested_committed is True
    assert r_legit.matched_action_ids == ["A"]

    # _derive_execution_outcome rejects forged receipt without approval binding!
    out_d, _ = _derive_execution_outcome(
        llm_outcome="needs_approval", receipts=[rc_old],
        invalidated_any=False, rejected_any=False, goal_requires_send_without_approval=True,
        requested_action_ids=["A"], expected_approval_ids=None, expected_matter="M1", expected_run_id="OLD_RUN_XYZ",
    )
    assert out_d == "needs_approval"
