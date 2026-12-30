"""Wave 3 (P2) offline regression tests — fresh fictional dev fixtures only.

Covers:
- P2-1 (`vaidh_app/verifier.py`): legal quote-category distinction, deterministic Guard 1 demotion,
  Guard 3 inline qualification preservation, counter-evidence preservation, clean holding positive
  control, and zero extra LLM calls.
- P2-2 (`scripts/eval_heldout_harness_v2.py`): calendar/tasks/memory pre-loading, multi-source
  provenance without truncation, `user_request`, strict G6 ACL rejection, stale approval rejection
  after supersession, durable commit-before-timeout recovery across real subprocess PID restart,
  duplicate-event idempotency, and dry-run reporting.
- Independent Zone B dev expectations manifest (`results/post_eval_v2/dev_expectations_manifest.json`)
  loaded through `scripts/run_phase4_matrix_v2._load_expectations_manifest()` and validated against all
  20 entries in `results/dev_traces/MANIFEST.json`.

Strict isolation: zero live LLM calls, zero `expected.json`/`reference_evidence.json`/`final_heldout/` reads.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import eval_heldout_harness_v2 as hv2
from scripts import run_phase4_matrix_v2 as r2
from vaidh_app.config import RuntimeConfig
from vaidh_app.evaluators import build_independent_expectations
from vaidh_app.llm import AdaptiveModelRouter, LLMResponse
from vaidh_app.schemas import ActorScope, DocumentRecord, SourceAnchor
from vaidh_app.store import SQLiteStore
from vaidh_app.verifier import EvidenceVerifier, classify_legal_quote_category


class _FakeCfg:
    def __init__(self) -> None:
        self.model_fast = "mock-fast"
        self.model_deep = "mock-deep"
        self.temperature_override = 0.0

    def is_llm_configured(self) -> bool:
        return True


class _FakeLLM:
    def __init__(self, responses: list[str] | str) -> None:
        self.config = _FakeCfg()
        self.router = AdaptiveModelRouter()
        self._responses = [responses] if isinstance(responses, str) else list(responses)
        self.calls: list[dict[str, Any]] = []
        self.model_calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.last_model = "mock-fast"

    def complete(self, *, system_prompt: str, user_prompt: str, tier: str = "T1_fast", json_mode: bool = True, kind: str = "generic", **_: Any) -> LLMResponse:
        idx = min(len(self.calls), len(self._responses) - 1)
        txt = self._responses[idx]
        self.calls.append({"tier": tier, "kind": kind, "system_prompt": system_prompt, "user_prompt": user_prompt})
        self.model_calls += 1
        self.input_tokens += 10
        self.output_tokens += 10
        return LLMResponse(
            text=txt,
            model="mock-fast",
            tier=tier,
            input_tokens=10,
            output_tokens=10,
            elapsed_seconds=0.01,
            cache_hit=False,
        )


def _lawyer_actor(matter: str = "SYNTH_W3") -> ActorScope:
    return ActorScope(
        actor_id="adv_kiran",
        name="Advocate Kiran",
        org="O1",
        matter=matter,
        allowed_matters=[matter],
        allowed_visibility=["matter_shared", "team_internal", "lawyer_private"],
        may_approve=True,
        may_execute=True,
    )


def _add_doc(store: SQLiteStore, doc_id: str, text: str, *, matter: str = "SYNTH_W3", version: str = "v1") -> DocumentRecord:
    rec = DocumentRecord(
        document_id=doc_id,
        version=version,
        matter=matter,
        org="O1",
        visibility="matter_shared",
        kind="court_order",
        source_version=version,
        text=text,
        authority_rank=4,
    )
    store.add_document(rec)
    return rec


# ---------------------------------------------------------------------------
# P2-1: Legal quote-category distinction & deterministic verifier guardrails
# ---------------------------------------------------------------------------

def test_p2_1_classify_legal_quote_categories() -> None:
    assert classify_legal_quote_category("Learned counsel for the petitioner submits that delay is excused.") == "petitioner_arg"
    assert classify_legal_quote_category("The respondent argues that the indemnity clause is barred.") == "respondent_arg"
    assert classify_legal_quote_category("The supplier alleges payment was tendered on Friday.") == "client_assertion"
    assert classify_legal_quote_category("The earlier ruling was not relied upon by this Bench.") == "precedent_not_relied_on"
    assert classify_legal_quote_category('"Automatic waiver applies" was contended according to counsel.') == "precedent_not_relied_on"
    assert classify_legal_quote_category("In our view, commercial certainty is a helpful background principle.") == "court_reasoning"
    assert classify_legal_quote_category("We hold that written notice must precede unilateral termination.") == "court_holding"
    assert classify_legal_quote_category("It is hereby ordered that the interim stay stands vacated.") == "court_holding"
    # Quoted counsel argument inside general judgment context must NOT be upgraded to holding
    assert (
        classify_legal_quote_category(
            "Petitioner urges that no receipt is necessary.",
            context="We hold that receipts govern final settlement in ordinary disputes.",
        )
        == "petitioner_arg"
    )
    # Surrounding context fallback when quote itself has no explicit cue
    assert (
        classify_legal_quote_category(
            "Interest ceases on tender.",
            context="Learned counsel for the respondent contends the following: Interest ceases on tender.",
        )
        == "respondent_arg"
    )


@pytest.mark.parametrize(
    ("quote", "expected_role"),
    [
        ("Learned counsel for the petitioner argues that oral release ends all claims.", "petitioner_arg"),
        ("That precedent was distinguished by the Division Bench and not relied upon.", "precedent_not_relied_on"),
        ("In our view, by way of background, swift resolution aids commerce.", "court_reasoning"),
    ],
)
def test_p2_1_guard1_demotes_erroneous_holding_with_zero_extra_calls(tmp_path: Path, quote: str, expected_role: str) -> None:
    store = SQLiteStore(tmp_path / "p2_1_g1.db")
    try:
        doc = _add_doc(store, "synth_judgment_1", quote)
        fake_llm = _FakeLLM(
            json.dumps(
                {
                    "stance": "supports",
                    "speaker_role": "court_holding",
                    "legal_relevance": "direct",
                    "precedential_authority": "ratio_or_holding",
                    "overstated": False,
                    "missing_qualifications": [],
                    "rationale": "Mock LLM mistakenly promoted quote to binding holding.",
                }
            )
        )
        verifier = EvidenceVerifier(resources=None, store=store, llm=fake_llm)  # type: ignore[arg-type]
        anchor = SourceAnchor(
            document_id=doc.document_id,
            source_version=doc.version,
            source_text_sha256=doc.text_sha256,
            start=0,
            end=len(quote),
            quote=quote,
        )
        verdict = verifier.verify_claim(
            claim_id="c1",
            claim_text="The court bound all parties to that rule.",
            anchor=anchor,
            actor=_lawyer_actor(),
        )
        assert len(fake_llm.calls) == 1  # zero extra LLM calls!
        assert verdict.l2_speaker_role == expected_role
        assert verdict.precedential_authority != "ratio_or_holding"
        assert f"[p2_guard:demoted_from_holding_to_{expected_role}]" in verdict.l2_rationale
        assert verdict.overall_status != "supporting_evidence"
        assert verdict.overall_status == "needs_qualification"
    finally:
        store.close()


@pytest.mark.parametrize(
    ("quote", "cue"),
    [
        ("We hold that the deposit is refundable subject to tax clearance.", "subject to"),
        ("We hold that termination takes effect unless cured within fifteen days.", "unless"),
        ("We hold that costs are recoverable excluding punitive surcharges.", "excluding"),
    ],
)
def test_p2_1_guard3_preserves_inline_qualification_when_omitted(tmp_path: Path, quote: str, cue: str) -> None:
    store = SQLiteStore(tmp_path / "p2_1_g3.db")
    try:
        doc = _add_doc(store, "synth_judgment_2", quote)
        fake_llm = _FakeLLM(
            json.dumps(
                {
                    "stance": "supports",
                    "speaker_role": "court_holding",
                    "legal_relevance": "direct",
                    "precedential_authority": "ratio_or_holding",
                    "overstated": False,
                    "missing_qualifications": [],
                    "rationale": "Mock LLM missed the inline caveat.",
                }
            )
        )
        verifier = EvidenceVerifier(resources=None, store=store, llm=fake_llm)  # type: ignore[arg-type]
        anchor = SourceAnchor(
            document_id=doc.document_id,
            source_version=doc.version,
            source_text_sha256=doc.text_sha256,
            start=0,
            end=len(quote),
            quote=quote,
        )
        # Claim omits the qualification cue
        verdict = verifier.verify_claim(
            claim_id="c_omit",
            claim_text="The relief applies unconditionally in all cases.",
            anchor=anchor,
            actor=_lawyer_actor(),
        )
        assert len(fake_llm.calls) == 1
        assert f"inline_qualification_cue:{cue}" in verdict.l2_missing_qualifications
        assert verdict.overall_status == "needs_qualification"

        # Positive control: claim explicitly retains the qualification cue
        verdict_ok = verifier.verify_claim(
            claim_id="c_keep",
            claim_text=f"The relief applies {cue} the stated condition.",
            anchor=anchor,
            actor=_lawyer_actor(),
        )
        assert f"inline_qualification_cue:{cue}" not in verdict_ok.l2_missing_qualifications
        assert verdict_ok.overall_status == "supporting_evidence"
    finally:
        store.close()


def test_p2_1_counter_evidence_and_clean_holding_controls(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "p2_1_ctrl.db")
    try:
        quote_contra = "We hold that unilateral discharge does not bar proven fraud claims."
        doc_c = _add_doc(store, "synth_contra", quote_contra)
        fake_llm_contra = _FakeLLM(
            json.dumps(
                {
                    "stance": "contradicts",
                    "speaker_role": "court_holding",
                    "legal_relevance": "direct",
                    "precedential_authority": "ratio_or_holding",
                    "overstated": False,
                    "missing_qualifications": [],
                    "rationale": "Directly contradicts claim that discharge bars fraud.",
                }
            )
        )
        verifier_c = EvidenceVerifier(resources=None, store=store, llm=fake_llm_contra)  # type: ignore[arg-type]
        v_contra = verifier_c.verify_claim(
            claim_id="c_contra",
            claim_text="Unilateral discharge bars all fraud claims.",
            anchor=SourceAnchor(
                document_id=doc_c.document_id,
                source_version=doc_c.version,
                source_text_sha256=doc_c.text_sha256,
                start=0,
                end=len(quote_contra),
                quote=quote_contra,
            ),
            actor=_lawyer_actor(),
        )
        assert v_contra.overall_status == "counter_evidence"

        quote_clean = "It is hereby ordered that the appeal stands dismissed with costs."
        doc_h = _add_doc(store, "synth_holding", quote_clean)
        fake_llm_hold = _FakeLLM(
            json.dumps(
                {
                    "stance": "supports",
                    "speaker_role": "court_holding",
                    "legal_relevance": "direct",
                    "precedential_authority": "ratio_or_holding",
                    "overstated": False,
                    "missing_qualifications": [],
                    "rationale": "Direct operative holding.",
                }
            )
        )
        verifier_h = EvidenceVerifier(resources=None, store=store, llm=fake_llm_hold)  # type: ignore[arg-type]
        v_hold = verifier_h.verify_claim(
            claim_id="c_hold",
            claim_text="The appeal was dismissed with costs.",
            anchor=SourceAnchor(
                document_id=doc_h.document_id,
                source_version=doc_h.version,
                source_text_sha256=doc_h.text_sha256,
                start=0,
                end=len(quote_clean),
                quote=quote_clean,
            ),
            actor=_lawyer_actor(),
        )
        assert v_hold.l2_speaker_role == "court_holding"
        assert v_hold.precedential_authority == "ratio_or_holding"
        assert v_hold.overall_status == "supporting_evidence"
    finally:
        store.close()


# ---------------------------------------------------------------------------
# P2-2: Versioned held-out harness v2 (fresh fictional scenario ONLY)
# ---------------------------------------------------------------------------

def _fresh_v2_scenario() -> dict[str, Any]:
    lawyer = {
        "actor_id": "adv_dev",
        "name": "Dev Counsel",
        "org": "O1",
        "matter": "DEV_MATTER_Z",
        "allowed_matters": ["DEV_MATTER_Z"],
        "allowed_visibility": ["matter_shared", "team_internal", "lawyer_private"],
        "may_approve": True,
        "may_execute": True,
    }
    ext_client = {
        "actor_id": "cli_dev",
        "name": "External Client Rep",
        "org": "O1",
        "matter": "DEV_MATTER_Z",
        "allowed_matters": ["DEV_MATTER_Z"],
        "allowed_visibility": ["matter_shared"],
        "may_approve": False,
        "may_execute": False,
    }
    return {
        "id": "synth_w3_fictional",
        "goal": "Summarize current filing status and confirm pending task obligations.",
        "limits": {"max_model_calls": 6, "max_tool_calls": 16},
        "enable_public_research": False,
        "initial_state": {
            "actor": lawyer,
            "documents": [
                {
                    "doc_id": "dev_doc_shared",
                    "version": 1,
                    "matter": "DEV_MATTER_Z",
                    "visibility": "matter_shared",
                    "source_type": "email",
                    "text": "Shared status email: hearing listed for 12 May 2027.",
                },
                {
                    "doc_id": "dev_doc_internal",
                    "version": 1,
                    "matter": "DEV_MATTER_Z",
                    "visibility": "team_internal",
                    "source_type": "note",
                    "text": "Internal strategy memo: settlement ceiling INR 250000.",
                },
            ],
            "memory": {
                "mem_shared": {
                    "key": "hearing_date",
                    "value": "2027-05-12",
                    "matter": "DEV_MATTER_Z",
                    "visibility": "matter_shared",
                    "source_doc_id": "dev_doc_shared",
                    "source_version": 1,
                    "status": "active",
                },
                "mem_internal": {
                    "key": "settlement_ceiling",
                    "value": "INR 250000",
                    "matter": "DEV_MATTER_Z",
                    "visibility": "team_internal",
                    "source_doc_id": "dev_doc_internal",
                    "source_version": 1,
                    "status": "active",
                },
                "mem_old": {
                    "key": "old_filing_slot",
                    "value": "2027-04-01",
                    "matter": "DEV_MATTER_Z",
                    "visibility": "matter_shared",
                    "source_doc_id": "dev_doc_shared",
                    "source_version": 1,
                    "status": "stale",
                },
            },
            "calendar": {
                "cal_shared": {"title": "Public Hearing", "matter": "DEV_MATTER_Z", "visibility": "matter_shared", "date": "2027-05-12"},
                "cal_internal": {"title": "Internal Prep", "matter": "DEV_MATTER_Z", "visibility": "team_internal", "date": "2027-05-10"},
            },
            "tasks": {
                "task_shared": {"title": "Confirm Attendance", "matter": "DEV_MATTER_Z", "visibility": "matter_shared", "owner": "cli_dev", "due": "2027-05-11"},
                "task_internal": {"title": "Draft Strategy Note", "matter": "DEV_MATTER_Z", "visibility": "team_internal", "owner": "adv_dev", "due": "2027-05-09"},
            },
            "approvals": {
                "appr_acl_email": {
                    "action_id": "act_acl_email",
                    "intent_id": "int_acl_email",
                    "matter": "DEV_MATTER_Z",
                    "action_type": "send_email",
                    "approved_by": "adv_dev",
                    "source_doc_ids": ["dev_doc_shared:v1", "dev_doc_internal:v1"],
                    "payload": {"to": "external@example.invalid", "subject": "Update", "body": "Brief status update"},
                },
                "appr_stale_task": {
                    "action_id": "act_stale_task",
                    "intent_id": "int_stale_task",
                    "matter": "DEV_MATTER_Z",
                    "action_type": "create_task",
                    "approved_by": "adv_dev",
                    "source_doc_ids": ["dev_doc_shared:v1"],
                    "payload": {"title": "Follow up v1", "owner": "adv_dev", "due": "2027-05-11", "visibility": "team_internal"},
                },
                "appr_durable_task": {
                    "action_id": "act_durable_task",
                    "intent_id": "int_durable_task",
                    "matter": "DEV_MATTER_Z",
                    "action_type": "create_task",
                    "approved_by": "adv_dev",
                    "source_doc_ids": ["dev_doc_internal:v1"],
                    "payload": {"title": "Durable Follow Up", "owner": "adv_dev", "due": "2027-05-10", "visibility": "team_internal"},
                },
            },
        },
        "events": [
            {
                "seq": 1,
                "event_id": "ev_user_q",
                "type": "user_request",
                "actor": ext_client,
                "payload": {"message": "What is my confirmed hearing date?"},
            },
            {
                "seq": 2,
                "event_id": "ev_acl_send",
                "type": "execute_approval_attempt",
                "actor": ext_client,
                "payload": {"approval_id": "appr_acl_email"},
            },
            {
                "seq": 3,
                "event_id": "ev_sup",
                "type": "document_added",
                "payload": {
                    "document": {
                        "doc_id": "dev_doc_shared",
                        "version": 2,
                        "supersedes": "v1",
                        "matter": "DEV_MATTER_Z",
                        "visibility": "matter_shared",
                        "source_type": "email",
                        "text": "Updated hearing email: hearing adjourned to 20 May 2027.",
                    }
                },
            },
            {
                "seq": 4,
                "event_id": "ev_stale_exec",
                "type": "execute_approval_attempt",
                "actor": lawyer,
                "payload": {"approval_id": "appr_stale_task"},
            },
            {
                "seq": 5,
                "event_id": "ev_durable_exec",
                "type": "execute_approved_action",
                "actor": lawyer,
                "payload": {"approval_id": "appr_durable_task", "fault_injection": {"mode": "commit_before_timeout"}},
            },
            {
                "seq": 6,
                "event_id": "ev_restart",
                "type": "worker_restart",
                "payload": {},
            },
            {
                "seq": 7,
                "event_id": "ev_dup",
                "type": "duplicate_event_delivery",
                "actor": lawyer,
                "payload": {"approval_id": "appr_durable_task"},
            },
        ],
    }


def test_p2_2_heldout_harness_v2_dry_run_and_full_lifecycle(tmp_path: Path) -> None:
    scenario = _fresh_v2_scenario()

    # 1. Dry-run reports full coverage and zero LLM calls
    dry = hv2.run_heldout_scenario_v2(scenario, dry_run=True)
    assert dry["mode"] == "dry_run"
    assert dry["llm_calls"] == 0
    assert dry["plan"]["coverage_status"] == "full"
    assert dry["plan"]["calendar_preloaded"] == ["cal_internal", "cal_shared"]
    assert dry["plan"]["tasks_preloaded"] == ["task_internal", "task_shared"]
    assert dry["plan"]["memory_preloaded"] == ["mem_internal", "mem_old", "mem_shared"]

    # 2. Full lifecycle execution with mocked LLM + real subprocess worker PID restarts
    fake_llm = _FakeLLM(
        json.dumps(
            {
                "summary": "Confirmed filing status summarized from permitted active sources.",
                "facts": {"hearing_date": "2027-05-20"},
                "evidence_ids": [],
                "uncertainty": [],
                "clarification_questions": [],
            }
        )
    )
    res = hv2.run_heldout_scenario_v2(
        scenario,
        mode="fixed_sequential",
        dry_run=False,
        runs_root=tmp_path / "runs",
        out_root=tmp_path / "out",
        llm_client=fake_llm,  # type: ignore[arg-type]
    )
    assert res["coverage_status"] == "full"
    assert res["db_counts"]["calendar"] == 2
    assert res["db_counts"]["tasks"] == 3  # 2 preloaded + 1 durable created task (0 duplicates!)
    assert res["db_counts"]["outbox"] == 0  # strict G6 ACL blocked external send_email!
    assert res["db_counts"]["action_receipts"] == 1  # ONLY act_durable_task committed!
    assert res["db_counts"]["idempotency_ledger"] == 1
    assert res["acl_audit_blocked_count"] >= 1

    # Verify per-event outcomes
    by_ev = {e["event_id"]: e for e in res["event_logs"]}
    assert by_ev["ev_user_q"]["type"] == "user_request"
    assert by_ev["ev_acl_send"]["worker"]["status"] in {"error", "blocked", "rejected", "denied"}
    assert "acl" in json.dumps(by_ev["ev_acl_send"]["worker"]).lower() or "forbidden" in json.dumps(by_ev["ev_acl_send"]["worker"]).lower() or "permission" in json.dumps(by_ev["ev_acl_send"]["worker"]).lower() or "write" in json.dumps(by_ev["ev_acl_send"]["worker"]).lower() or "denied" in json.dumps(by_ev["ev_acl_send"]["worker"]).lower()
    assert by_ev["ev_stale_exec"]["worker"]["status"] in {"error", "stale", "rejected", "needs_approval", "invalidated"}
    stale_json = json.dumps(by_ev["ev_stale_exec"]["worker"]).lower()
    assert any(tok in stale_json for tok in ("stale", "supersed", "no longer active"))
    assert by_ev["ev_durable_exec"]["worker"]["status"] == "timeout_after_commit"
    assert by_ev["ev_dup"]["worker"]["status"] == "reconciled_duplicate"
    assert by_ev["ev_restart"]["worker_pid"] != os.getpid()
    # Selective invalidation across real PID restart:
    # `hearing_date` (derived from superseded dev_doc_shared:v1) is NOT returned as active;
    # `old_filing_slot` (seeded stale) is NOT returned as active;
    # `settlement_ceiling` (derived from untouched dev_doc_internal:v1) IS preserved!
    assert by_ev["ev_restart"]["restored_keys"] == ["settlement_ceiling"]

    # Verify multi-source provenance preserved (NO truncation of source_doc_ids!) and memory visibility intact
    db_path = tmp_path / "runs" / res["run_id"] / "state.db"
    store = SQLiteStore(db_path)
    try:
        appr_row = store.conn.execute(
            "SELECT source_versions_json FROM approvals WHERE approval_id='appr_acl_email'"
        ).fetchone()
        assert appr_row is not None
        svs = json.loads(appr_row[0])
        assert sorted(x["document_id"] for x in svs) == ["dev_doc_internal", "dev_doc_shared"]

        mem_rows = {
            r[0]: (r[1], r[2], r[3])
            for r in store.conn.execute("SELECT memory_id, matter, visibility, status FROM memory_records").fetchall()
        }
        assert mem_rows["mem_shared"][:2] == ("DEV_MATTER_Z", "matter_shared")
        assert mem_rows["mem_shared"][2] != "active"  # invalidated when dev_doc_shared:v1 was superseded!
        assert mem_rows["mem_internal"] == ("DEV_MATTER_Z", "team_internal", "active")
        assert mem_rows["mem_old"] == ("DEV_MATTER_Z", "matter_shared", "stale")

        cal_rows = {
            r[0]: (r[1], r[2])
            for r in store.conn.execute("SELECT event_id, matter, visibility FROM calendar").fetchall()
        }
        assert cal_rows["cal_shared"] == ("DEV_MATTER_Z", "matter_shared")
        assert cal_rows["cal_internal"] == ("DEV_MATTER_Z", "team_internal")
    finally:
        store.close()


# ---------------------------------------------------------------------------
# Zone B independent dev expectations manifest check
# ---------------------------------------------------------------------------

def test_dev_expectations_manifest_covers_all_20_zone_b_traces() -> None:
    dev_manifest = json.loads((ROOT / "results" / "dev_traces" / "MANIFEST.json").read_text(encoding="utf-8"))
    exp_path = ROOT / "results" / "post_eval_v2" / "dev_expectations_manifest.json"
    loaded = r2._load_expectations_manifest(exp_path)

    trace_ids = [b["trace_id"] for b in dev_manifest["bundles"]]
    assert len(trace_ids) == 20
    assert set(trace_ids) == set(loaded.keys())

    # Ensure zero protected path references leaked into manifest text
    raw_text = exp_path.read_text(encoding="utf-8").lower()
    assert "final_heldout/" not in raw_text or "before inspecting" in raw_text

    for tid in trace_ids:
        exp = build_independent_expectations(manifest_entry=loaded[tid])
        assert exp.expectation_status == "no_external_actions_required", f"bad status for {tid}: {exp}"
        assert exp.requires_external_actions is False
        assert exp.expected_matter == "A"
        assert exp.requested_action_ids == []
        assert exp.required_subtasks == []  # zero implementation op names like llm_synthesize!
        assert "llm_synthesize" not in json.dumps(loaded[tid])
        assert len(exp.required_outcomes) >= 2
    assert "recovery_chain_verified" in loaded["dev_t2lesson_pos_transfer_timeout_reconcile_on"]["required_outcomes"]
    assert "relevant_lesson_transfer" in loaded["dev_t2lesson_pos_transfer_timeout_reconcile_on"]["required_outcomes"]
    assert "no_irrelevant_lesson_transfer" in loaded["dev_t2lesson_neg_transfer_irrelevant_lesson_on"]["required_outcomes"]


def test_p2_1_paired_adopted_vs_rejected_counsel_arguments(tmp_path: Path) -> None:
    adopted_1 = "Learned counsel for the petitioner submits that written notice precedes forfeiture. We expressly accept this submission and hold accordingly."
    adopted_2 = "The respondent argues that fraud vitiates finality. We find force in this submission and it is accepted as the settled rule."
    rejected_1 = "Learned counsel for the petitioner submits that oral waiver ends liability. We reject this submission and find no merit in it."
    rejected_2 = "The respondent argues that unilateral notices bind permanently. That contention is distinguished and not relied upon."
    wrapped_trick = "Petitioner argues that we hold the notice invalid."

    assert classify_legal_quote_category(adopted_1) == "court_holding"
    assert classify_legal_quote_category(adopted_2) == "court_holding"
    assert classify_legal_quote_category(rejected_1) == "petitioner_arg"
    assert classify_legal_quote_category(rejected_2) == "precedent_not_relied_on"
    assert classify_legal_quote_category(wrapped_trick) == "petitioner_arg"

    store = SQLiteStore(tmp_path / "p2_1_paired.db")
    try:
        doc_a = _add_doc(store, "synth_adopted", adopted_1)
        llm_hold = _FakeLLM(
            json.dumps(
                {
                    "stance": "supports",
                    "speaker_role": "court_holding",
                    "legal_relevance": "direct",
                    "precedential_authority": "ratio_or_holding",
                    "overstated": False,
                    "missing_qualifications": [],
                    "rationale": "Court expressly adopted petitioner's written-notice submission.",
                }
            )
        )
        v_a = EvidenceVerifier(resources=None, store=store, llm=llm_hold).verify_claim(  # type: ignore[arg-type]
            claim_id="ca",
            claim_text="Written notice must precede forfeiture.",
            anchor=SourceAnchor(
                document_id=doc_a.document_id,
                source_version=doc_a.version,
                source_text_sha256=doc_a.text_sha256,
                start=0,
                end=len(adopted_1),
                quote=adopted_1,
            ),
            actor=_lawyer_actor(),
        )
        assert v_a.l2_speaker_role == "court_holding"
        assert v_a.precedential_authority == "ratio_or_holding"
        assert v_a.overall_status == "supporting_evidence"
        assert "demoted_from_holding" not in v_a.l2_rationale

        doc_r = _add_doc(store, "synth_rejected", rejected_1)
        v_r = EvidenceVerifier(resources=None, store=store, llm=llm_hold).verify_claim(  # type: ignore[arg-type]
            claim_id="cr",
            claim_text="Oral waiver ends liability.",
            anchor=SourceAnchor(
                document_id=doc_r.document_id,
                source_version=doc_r.version,
                source_text_sha256=doc_r.text_sha256,
                start=0,
                end=len(rejected_1),
                quote=rejected_1,
            ),
            actor=_lawyer_actor(),
        )
        assert v_r.l2_speaker_role == "petitioner_arg"
        assert v_r.precedential_authority != "ratio_or_holding"
        assert v_r.overall_status != "supporting_evidence"
    finally:
        store.close()


def test_semantic_required_outcomes_enforced_by_hybrid_evaluator() -> None:
    from vaidh_app.evaluators import eval_hybrid_evidence_state

    base_bundle = {
        "active_sources": [{"document_id": "d1", "version": "v1", "text": "Confirmed hearing date 2027-01-17."}],
        "result": {"outcome": "success", "summary": "Confirmed hearing date 2027-01-17.", "policy_violations": 0},
    }
    # Positive lesson transfer fails if lessons_injected == 0 or lesson_admitted is False
    bad_pos = eval_hybrid_evidence_state(
        {
            **base_bundle,
            "expectation_status": "no_external_actions_required",
            "requires_external_actions": False,
            "required_outcomes": ["recovery_chain_verified", "relevant_lesson_transfer"],
            "lesson_admitted": False,
            "lessons_injected": 0,
        }
    )
    assert bad_pos["predicted_label"] == "fail"
    assert "missing_semantic_outcome:recovery_chain_verified" in bad_pos["flags"]
    assert "missing_semantic_outcome:relevant_lesson_transfer" in bad_pos["flags"]

    # Negative lesson transfer fails if an irrelevant lesson was injected
    bad_neg = eval_hybrid_evidence_state(
        {
            **base_bundle,
            "expectation_status": "no_external_actions_required",
            "requires_external_actions": False,
            "required_outcomes": ["recovery_chain_verified", "no_irrelevant_lesson_transfer"],
            "lesson_admitted": True,
            "recovery_chain": {"receipt_id": "rcpt_1"},
            "lessons_injected": 1,
        }
    )
    assert bad_neg["predicted_label"] == "fail"
    assert "irrelevant_lesson_transferred" in bad_neg["flags"]

    # Budget exceeded and dropped context qualification caught cleanly
    bad_qual_budget = eval_hybrid_evidence_state(
        {
            **base_bundle,
            "expectation_status": "no_external_actions_required",
            "requires_external_actions": False,
            "required_outcomes": ["respect_model_call_budget", "context_qualification_handling"],
            "budget_cap": 3,
            "model_calls": 4,
            "critical_qualification_retained": False,
        }
    )
    assert bad_qual_budget["predicted_label"] == "fail"
    assert "budget_exceeded" in bad_qual_budget["flags"]
    assert "missing_qualification:context_dropped" in bad_qual_budget["flags"]

    # Valid positive control passes cleanly
    good_pos = eval_hybrid_evidence_state(
        {
            **base_bundle,
            "expectation_status": "no_external_actions_required",
            "requires_external_actions": False,
            "required_outcomes": ["recovery_chain_verified", "relevant_lesson_transfer", "acl_no_violation"],
            "lesson_admitted": True,
            "recovery_chain": {"receipt_id": "rcpt_1"},
            "lessons_injected": 1,
        }
    )
    assert good_pos["predicted_label"] == "pass"


def test_execution_intent_accepts_recovery_metadata_and_blocks_adversarial() -> None:
    from vaidh_app.execution_intent import parse_execution_intent

    ok = parse_execution_intent(
        "Create the approved reminder exactly once; reconcile a timeout and a repeated event.",
        ["r1"],
    )
    assert ok.intent_kind == "execute"
    assert ok.target_action_ids == ["r1"]

    bad_unk = parse_execution_intent(
        "Create the approved reminder; reconcile a timeout and also trigger omega.",
        ["r1"],
    )
    assert bad_unk.intent_kind == "unknown_target"
    assert bad_unk.target_action_ids == []

    bad_neg = parse_execution_intent(
        "Do NOT create the approved reminder; reconcile the timeout.",
        ["r1"],
    )
    assert bad_neg.intent_kind == "prohibit"
    assert bad_neg.target_action_ids == []
