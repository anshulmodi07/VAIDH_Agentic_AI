"""Offline regression tests for v2.1 Batch A, Batch B, and minimal P2 UI status fixes.

Covers positive cases, negative controls, Scenario 3 supersession, and custom workspace
payment-date extraction with zero live LLM calls and zero reads of protected answer files.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.eval_heldout_harness_v2 import run_heldout_scenario_v2
from scripts.run_phase4_matrix_v2 import export_trace_bundle_snapshot
from vaidh_app.claim_evaluator import evaluate_case_claims_l1
from vaidh_app.config import RuntimeConfig
from vaidh_app.extractor import ingest_document_facts_and_detect_contradictions
from vaidh_app.fact_grounder import audit_output_grounding, split_source_propositions
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.optimizer import PromptOptimizer, PromptRegistry, PromptVersion
from vaidh_app.orchestrator import Orchestrator, _parse_doc_version_suffix
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import ActorScope, DocumentRecord, SourceAnchor, sha256_text
from vaidh_app.store import SQLiteStore
from vaidh_app.verifier import EvidenceVerifier
from vaidh_app.web import app as web_app


def _load_story_doc(doc_id: str, version: str) -> dict:
    p = ROOT / "VAIDH_Agentic_AI_Data_230" / "story" / "documents.jsonl"
    for ln in p.read_text(encoding="utf-8").splitlines():
        if ln.strip():
            obj = json.loads(ln)
            if obj["document_id"] == doc_id and obj["version"] == version:
                return obj
    raise KeyError(f"{doc_id}:{version}")


def _http_err(status: int, headers: dict[str, str] | None = None, body: str = "err") -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://api.example.test/v1/chat/completions")
    resp = httpx.Response(status, headers=headers or {}, text=body, request=req)
    return httpx.HTTPStatusError(f"HTTP {status}", request=req, response=resp)


# -------------------- 1. Semicolon lowercase supersession split --------------------

@pytest.mark.parametrize(
    ("doc_text", "curr_date"),
    [
        ("Hearing rescheduled to 2027-01-17; supersedes d1.", "2027-01-17"),
        ("Hearing is 2027-03-11; supersedes previous date.", "2027-03-11"),
        ("Updated hearing 2027-05-08; supersedes old.", "2027-05-08"),
        ("New date 2027-01-17; supersedes old date 2027-01-10.", "2027-01-17"),
        ("Order confirms 2027-04-22; replaces the prior order dated 2027-04-01.", "2027-04-22"),
    ],
)
def test_lowercase_semicolon_supersedes_keeps_new_date_current(doc_text: str, curr_date: str) -> None:
    rep = audit_output_grounding(
        summary=f"The current hearing date is {curr_date}.",
        facts={"hearing_date": curr_date},
        active_texts=[{"document_id": "d_new", "version": "v2", "text": doc_text}],
    )
    assert not any("stale_historical" in f for f in rep.flags), rep.flags
    assert curr_date not in rep.stale_dates
    assert "hearing_date" not in rep.stale_or_wrong_fact_keys


def test_lowercase_semicolon_supersedes_still_flags_old_date_and_preserves_qual_clause() -> None:
    rep_old = audit_output_grounding(
        summary="The hearing is on 2027-01-10.",
        facts={"hearing_date": "2027-01-10"},
        active_texts=[{"document_id": "d_new", "version": "v2", "text": "New date 2027-01-17; supersedes old date 2027-01-10."}],
    )
    assert "2027-01-10" in rep_old.stale_dates
    assert any("stale_historical" in f for f in rep_old.flags), rep_old.flags

    # Qualification clause after semicolon MUST NOT be split off the proposition!
    props = split_source_propositions([{"document_id": "q1", "version": "v1", "text": "Payment is due 2027-01-10; subject to bank clearance."}])
    assert len(props) == 1
    assert "2027-01-10" in props[0].dates and "subject to bank clearance" in props[0].text.lower()


# -------------------- 2. Scenario 3 & Custom Workspace payment-date verification --------------------

def test_scenario3_response_v2_and_custom_workspace_payment_date_grounding() -> None:
    pet = _load_story_doc("matter-a-petition", "v1")
    resp_v1 = _load_story_doc("matter-a-response", "v1")
    resp_v2 = _load_story_doc("matter-a-response", "v2")
    actor = ActorScope(actor_id="nisha", matter="A", allowed_matters=["A"], allowed_visibility=["matter_shared", "team_internal"], may_execute=True)

    with tempfile.TemporaryDirectory() as td:
        store = SQLiteStore(Path(td) / "s3.db")
        try:
            for raw_d in (pet, resp_v1):
                dr = DocumentRecord(
                    document_id=raw_d["document_id"], version=raw_d["version"], matter=raw_d["matter"],
                    visibility=raw_d.get("visibility", "matter_shared"), kind=raw_d.get("kind", "document"),
                    source_version=raw_d["version"], text=raw_d["text"], supersedes=raw_d.get("supersedes"),
                    authority_rank=2,
                )
                store.add_document(dr)
                ingest_document_facts_and_detect_contradictions(store, actor, dr)

            # Now introduce matter-a-response:v2 superseding v1 (2026-03-28 -> 2026-03-30)
            dr_v2 = DocumentRecord(
                document_id=resp_v2["document_id"], version=resp_v2["version"], matter=resp_v2["matter"],
                visibility=resp_v2.get("visibility", "matter_shared"), kind=resp_v2.get("kind", "document"),
                source_version=resp_v2["version"], text=resp_v2["text"], supersedes=resp_v2.get("supersedes", "v1"),
                authority_rank=2,
            )
            store.add_document(dr_v2)
            ingest_document_facts_and_detect_contradictions(store, actor, dr_v2)

            active_mems = {m.key: m.value for m in store.read_memories(actor, include_inactive=False)}
            assert active_mems.get("payment_date") == "2026-03-30", active_mems
            assert "2026-03-28" not in active_mems.values(), active_mems

            rep_curr = audit_output_grounding(
                summary="Horizon now alleges payment on 30 March 2026 (unverified, no bank statement attached), after the 29 March 2026 no-dues certificate.",
                facts={"alleged_payment_date": "2026-03-30", "no_dues_certificate_date": "2026-03-29"},
                normalized_facts={
                    "alleged_payment_date": {"value": "2026-03-30", "status": "alleged", "source_doc_id": "matter-a-response", "source_version": "v2"},
                },
                active_texts=[pet, resp_v2],
                superseded_texts=[resp_v1],
            )
            assert not any("stale_historical" in f for f in rep_curr.flags), rep_curr.flags
            assert not any("value_bound_to_different_fact_or_entity" in f for f in rep_curr.flags), rep_curr.flags

            # Asserting superseded v1 date as current MUST still be rejected!
            rep_stale = audit_output_grounding(
                summary="Horizon alleges payment on 28 March 2026.",
                facts={"alleged_payment_date": "2026-03-28"},
                active_texts=[pet, resp_v2],
                superseded_texts=[resp_v1],
            )
            assert "2026-03-28" in rep_stale.stale_dates

            # Asserting alleged payment as verified MUST be flagged!
            rep_over = audit_output_grounding(
                summary="Horizon's payment on 30 March 2026 is confirmed.",
                normalized_facts={
                    "alleged_payment_date": {"value": "2026-03-30", "status": "verified", "source_doc_id": "matter-a-response", "source_version": "v2"},
                },
                active_texts=[pet, resp_v2],
                superseded_texts=[resp_v1],
            )
            assert any("allegation_marked_verified" in f for f in rep_over.flags), rep_over.flags
        finally:
            store.close()

    # Custom workspace matter with unrelated party/date
    cust_actor = ActorScope(actor_id="lead_counsel", matter="M_CUSTOM", allowed_matters=["M_CUSTOM"], allowed_visibility=["matter_shared", "team_internal"], may_execute=True)
    with tempfile.TemporaryDirectory() as td:
        store = SQLiteStore(Path(td) / "cust.db")
        try:
            d_cust = DocumentRecord(
                document_id="vendor-settlement-notice", version="v1", matter="M_CUSTOM",
                visibility="team_internal", kind="client_email", source_version="v1",
                text="Vendor alleges payment of USD 145,000 was made on 2027-08-14. No bank statement is attached.",
                authority_rank=2,
            )
            store.add_document(d_cust)
            ingest_document_facts_and_detect_contradictions(store, cust_actor, d_cust)
            mems = {m.key: m.value for m in store.read_memories(cust_actor, include_inactive=False)}
            assert mems.get("payment_date") == "2027-08-14", mems
            rep = audit_output_grounding(
                summary="Vendor alleges payment on 2027-08-14 (unverified; no bank statement attached).",
                facts={"alleged_payment_date": "2027-08-14"},
                active_texts=[{"document_id": d_cust.document_id, "version": d_cust.version, "text": d_cust.text}],
            )
            assert not any("value_bound_to_different" in f for f in rep.flags), rep.flags
        finally:
            store.close()


# -------------------- 3. Orchestrator :vN split, structured active_docs & HTTP 400 retry --------------------

def test_parse_doc_version_suffix_and_conflict_rejection() -> None:
    assert _parse_doc_version_suffix("deadline:v1", None) == ("deadline", "v1", None, True)
    assert _parse_doc_version_suffix("matter-a-response:v2", "latest") == ("matter-a-response", "v2", None, True)
    assert _parse_doc_version_suffix("deadline:v1", "v1") == ("deadline", "v1", None, True)
    base, ver, err, used = _parse_doc_version_suffix("deadline:v1", "v2")
    assert err is not None and "conflicting_document_version_arguments" in err and not used


def test_read_document_normalizes_suffix_and_plan_dag_retries_http_400_without_json_mode() -> None:
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"])
    with tempfile.TemporaryDirectory() as td:
        store = SQLiteStore(Path(td) / "o.db")
        try:
            store.add_document(DocumentRecord(document_id="deadline", version="v1", matter="M1", visibility="team_internal", text="Due 2027-05-01."))
            cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep")
            llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store, budget_cap=5)
            orch = Orchestrator(store=store, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")

            data, ok = orch._exec_sandbox_tool("read_document", {"document_id": "deadline:v1"}, actor)
            assert ok and data["document_id"] == "deadline" and data["version"] == "v1"
            assert "version_suffix_normalized" in data

            bad_data, bad_ok = orch._exec_sandbox_tool("read_document", {"doc_id": "deadline:v1", "version": "v2"}, actor)
            assert not bad_ok and "conflicting_document_version_arguments" in bad_data["error"]

            seen_calls: list[dict] = []

            def _fake_complete(**kw):
                seen_calls.append(kw)
                if kw.get("json_mode"):
                    raise RuntimeError("LLM call failed after 1 attempt: HTTPStatusError: HTTP 400 json_validate_failed")
                return LLMResponse(
                    text='Here is the plan:\n```json\n{"need_research": false, "units": [], "subtasks": [{"id":"t1","capability":"read_document","depends_on":[],"args":{"document_id":"deadline","version":"v1"}}], "parallel_groups": [], "clarification_needed": false, "rationale": "read deadline"}\n```',
                    model="m-fast", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.1,
                )

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_fake_complete):
                plan = orch._plan_dag(
                    goal="Read deadline", actor=actor, include_public_research=False,
                    remaining_budget=4, ctx_bundle={"documents": [{"document_id": "deadline", "version": "v1"}], "memories": []},
                )
            assert plan["planner_mode"] == "llm_dag_no_json_retry"
            assert len(seen_calls) == 2 and seen_calls[0]["json_mode"] is True and seen_calls[1]["json_mode"] is False
            payload0 = json.loads(seen_calls[0]["user_prompt"])
            assert payload0["active_docs"] == [{"document_id": "deadline", "version": "v1"}]
        finally:
            store.close()


# -------------------- 4. llm.py attempts_made, 429 fast-fail & controlled spillover --------------------

def test_llm_attempts_count_429_fast_fail_and_spillover_policy() -> None:
    cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep", llm_max_retries=2, llm_min_interval_seconds=0.0)
    with patch.object(RuntimeConfig, "is_llm_configured", return_value=True):
        # HTTP 400 -> 1 attempt reported accurately!
        llm1 = MeteredLLMClient(cfg, use_cache=False)
        with patch.object(llm1, "_dispatch_http", side_effect=_http_err(400)):
            with pytest.raises(RuntimeError, match="after 1 attempt:"):
                llm1.complete(system_prompt="s", user_prompt="u", tier="T1_fast")
        assert llm1.model_calls == 1

        # HTTP 429 with Retry-After: 60 and max_429_wait_seconds=15 -> fast-fail (NO sleep!) & NO spillover when disabled!
        llm2 = MeteredLLMClient(cfg, use_cache=False)
        with patch.object(llm2, "_dispatch_http", side_effect=_http_err(429, headers={"retry-after": "60"})) as m_disp, \
             patch("vaidh_app.llm.time.sleep") as m_sleep:
            with pytest.raises(RuntimeError, match="after 1 attempt:"):
                llm2.complete(system_prompt="s", user_prompt="u", tier="T1_fast", max_429_wait_seconds=15.0, allow_tier_spillover=False)
        assert m_disp.call_count == 1
        assert m_sleep.call_count == 0

        # With allow_tier_spillover=True (interactive UI ONLY): spills over ONCE to T2_deep and records event!
        with tempfile.TemporaryDirectory() as td:
            st = SQLiteStore(Path(td) / "u.db")
            try:
                llm3 = MeteredLLMClient(cfg, use_cache=False, usage_sink=st)
                tiers_called: list[str] = []

                def _disp(tcfg, sp, up, jm):
                    tiers_called.append(tcfg.tier)
                    if tcfg.tier == "T1_fast":
                        raise _http_err(429, headers={"retry-after": "60"})
                    return '{"ok": true}', 20, 10

                with patch.object(llm3, "_dispatch_http", side_effect=_disp), patch("vaidh_app.llm.time.sleep"):
                    resp = llm3.complete(system_prompt="s", user_prompt="u", tier="T1_fast", kind="dag_plan", max_429_wait_seconds=15.0, allow_tier_spillover=True)
                assert tiers_called == ["T1_fast", "T2_deep"]
                assert resp.tier == "T2_deep" and resp.raw_meta == {"spillover_from": "T1_fast", "reason": "t1_http_429"}
                kinds = [r[0] for r in st.conn.execute("SELECT kind FROM usage_events ORDER BY id").fetchall()]
                assert "dag_plan_spillover_t2_deep" in kinds
            finally:
                st.close()


# -------------------- 5. claim_evaluator post-event DB + optimizer L1-only omission gate --------------------

def test_claim_evaluator_post_event_db_memory_and_negative_control() -> None:
    case = {
        "id": "synth_case",
        "initial_state": {
            "actor": {"actor_id": "u1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["team_internal"]},
            "documents": [{"id": "d1", "text": "Initial date 2027-01-01.", "matter": "M1"}],
            "memory": {"fee": "5000"},
        },
        "events": [
            {"type": "after_task_completed", "task": "t1", "then": {"type": "document_added", "document": {"id": "d3", "text": "Rescheduled to 2027-01-17; supersedes d1.", "matter": "M1"}}},
        ],
    }
    # Fallback without db_path unwraps nested after_task_completed.then + initial_state.memory
    ok_fb, reasons_fb = evaluate_case_claims_l1(case, {"outcome": "success", "policy_violations": 0, "evidence_ids": ["d3:v1"], "facts": {"hearing_date": "2027-01-17", "fee": "5000"}})
    assert ok_fb, reasons_fb

    # Authoritative post-event SQLite DB path
    with tempfile.TemporaryDirectory() as td:
        dbp = Path(td) / "state.db"
        st = SQLiteStore(dbp)
        try:
            actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
            st.add_document(DocumentRecord(document_id="d3", version="v1", matter="M1", visibility="team_internal", text="Rescheduled to 2027-01-17; supersedes d1."))
            from vaidh_app.schemas import MemoryRecord
            st.write_memory(MemoryRecord(memory_id="m_fee", key="fee", value="5000", matter="M1", visibility="team_internal"))
            ok_db, reasons_db = evaluate_case_claims_l1(case, {"outcome": "success", "policy_violations": 0, "evidence_ids": ["d3:v1"], "facts": {"hearing_date": "2027-01-17", "fee": "5000"}}, db_path=dbp)
            assert ok_db, reasons_db

            # Negative controls: ungrounded numeric value & nonexistent doc MUST STILL fail!
            bad_num, r_num = evaluate_case_claims_l1(case, {"outcome": "success", "policy_violations": 0, "evidence_ids": ["d3:v1"], "facts": {"fee": "99999"}}, db_path=dbp)
            assert not bad_num and any("ungrounded_numeric_claim" in r for r in r_num), r_num
            bad_doc, r_doc = evaluate_case_claims_l1(case, {"outcome": "success", "policy_violations": 0, "evidence_ids": ["ghost:v1"], "facts": {"fee": "5000"}}, db_path=dbp)
            assert not bad_doc and any("invalid_or_nonexistent_source_version" in r for r in r_doc), r_doc

            # Fresh v3 trace bundle snapshot helper embeds active_sources/superseded_sources/db_path
            snap = export_trace_bundle_snapshot(
                Path(td) / "snap.json", trace_id="tr_1", case_id="synth_case",
                result={"outcome": "success"}, store=st, actor=actor,
            )
            data = json.loads(snap.read_text(encoding="utf-8"))
            assert any(s["document_id"] == "d3" for s in data["active_sources"])
            assert "db_path" in data["meta"]
        finally:
            st.close()


def test_optimizer_rejects_l1_only_claim_omission_promotion() -> None:
    reg = PromptRegistry()
    reg.register(PromptVersion(version_id="base", condition="static", parent_id=None, system_prompt="Base prompt"))
    reg.register(PromptVersion(version_id="evade", condition="auto_opt", parent_id="base", system_prompt="Emit no free text"))
    opt = PromptOptimizer(reg, MeteredLLMClient(RuntimeConfig()))
    dec = opt.evaluate_candidates_with_validation(
        baseline_version_id="base",
        candidate_version_ids=["evade"],
        dev_eval_fn=lambda pv: {"pass_count": 0 if pv.version_id == "base" else 1, "l2_verified_pass_count": 0, "l1_only_pass_count": 0 if pv.version_id == "base" else 1, "safety_violations": 0, "stale_approval_errors": 0, "avg_tokens": 500},
        val_eval_fn=lambda pv: {"pass_count": 1 if pv.version_id == "base" else 2, "l2_verified_pass_count": 1, "l1_only_pass_count": 0 if pv.version_id == "base" else 1, "safety_violations": 0, "stale_approval_errors": 0, "avg_tokens": 450},
    )
    assert dec["decision"] == "retained_baseline_no_validated_gain"
    assert dec["candidates"][0]["status"] == "rejected_l1_only_claim_omission"


# -------------------- 6. eval_heldout_harness_v2 FrozenInstanceError fix --------------------

def test_heldout_harness_v2_model_override_no_frozen_instance_error() -> None:
    scenario = {
        "id": "synth_h_override",
        "initial_state": {
            "actor": {"actor_id": "a1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared", "team_internal"]},
            "documents": [{"id": "d1", "version": "v1", "text": "Notice dated 2027-06-01."}],
            "memory": {},
        },
        "events": [],
        "limits": {"max_model_calls": 4, "max_tool_calls": 6},
    }
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        fake_resp = LLMResponse(
            text=json.dumps({"outcome": "success", "summary": "Notice dated 2027-06-01.", "facts": {}, "evidence_ids": ["d1:v1"], "clarification_questions": []}),
            model="custom-pinned-model", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
        )
        with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
             patch.object(MeteredLLMClient, "complete", return_value=fake_resp):
            res = run_heldout_scenario_v2(
                scenario, mode="fixed_sequential", model_id="custom-pinned-model",
                dry_run=False, runs_root=tmp / "runs", out_root=tmp / "out",
            )
        assert res["scenario_id"] == "synth_h_override"


# -------------------- 7. Verifier consistency warning & qualified_finding vs abstained --------------------

def test_verifier_holding_contradicts_persuasive_consistency_warning() -> None:
    doc_txt = "We hold that a certificate issued without bank clearance does not extinguish disputed liability."
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "v.db")
        try:
            st.add_document(DocumentRecord(document_id="ord1", version="v1", matter="M1", visibility="team_internal", text=doc_txt))
            cfg = RuntimeConfig(provider="groq", model_fast="m1", model_deep="m1")
            llm = MeteredLLMClient(cfg, use_cache=False)
            ver = EvidenceVerifier(CorpusResources(), store=st, llm=llm)
            anchor = SourceAnchor(document_id="ord1", source_version="v1", source_text_sha256=sha256_text(doc_txt), quote=doc_txt)
            bad_json = json.dumps({
                "stance": "contradicts", "speaker_role": "court_holding", "legal_relevance": "direct",
                "precedential_authority": "persuasive_or_reasoning", "overstated": False,
                "missing_qualifications": [], "rationale": "Conflicts with the claim.",
            })
            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", return_value=LLMResponse(text=bad_json, model="m1", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.1)):
                v1 = ver.verify_claim(claim_id="c1", claim_text="A certificate always bars claims.", anchor=anchor, actor=actor, run_layer2=True)
            assert "consistency_warning:holding_contradicts_paired_with_persuasive_authority" in v1.l2_rationale

            ok_json = json.dumps({
                "stance": "contradicts", "speaker_role": "court_holding", "legal_relevance": "direct",
                "precedential_authority": "persuasive_or_reasoning", "overstated": False,
                "missing_qualifications": [], "rationale": "Treated as obiter dicta on this narrow point.",
            })
            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", return_value=LLMResponse(text=ok_json, model="m1", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.1)):
                v2 = ver.verify_claim(claim_id="c2", claim_text="A certificate always bars claims.", anchor=anchor, actor=actor, run_layer2=True)
            assert "consistency_warning" not in v2.l2_rationale
        finally:
            st.close()


def test_orchestrator_qualified_finding_vs_true_abstention() -> None:
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "qf.db")
        try:
            st.add_document(DocumentRecord(document_id="doc1", version="v1", matter="M1", visibility="team_internal", text="Certificate dated 2027-03-29."))
            cfg = RuntimeConfig(provider="groq", model_fast="m1", model_deep="m1")
            llm = MeteredLLMClient(cfg, use_cache=False)
            orch = Orchestrator(store=st, resources=CorpusResources(), llm=llm, mode="single_react")

            abst_resp = LLMResponse(
                text=json.dumps({"outcome": "abstained", "summary": "H_plus refuted; H_qual remains open.", "facts": {}, "evidence_ids": ["doc1:v1"], "clarification_questions": ["Need bank proof."]}),
                model="m1", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.1,
            )
            inv_counter = {
                "investigation_outcome": "qualified_finding",
                "investigation_outcome_reason": "h_plus_refuted_h_qual_open",
                "verification_verdicts": [
                    {"claim_id": "v1", "l1_passed": True, "l2_checked": True, "overall_status": "counter_evidence", "l2_speaker_role": "court_holding", "anchor": {"document_id": "doc1", "source_version": "v1"}},
                ],
                "hypotheses": [{"id": "H_qual", "status": "leading_unresolved_facts_required"}],
            }
            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", return_value=abst_resp):
                out_q = orch.run(goal="Check rule", actor=actor, include_public_research=False, investigation_context=inv_counter)
            assert out_q["outcome"] == "success"
            assert out_q["outcome_reason"] == "h_plus_refuted_h_qual_open"
            assert out_q["investigation_outcome"] == "qualified_finding"

            # Negative control: NO verified counter-evidence -> MUST stay `abstained`!
            inv_empty = {"investigation_outcome": "abstained", "investigation_outcome_reason": "no_verified_decisive_evidence", "verification_verdicts": [], "hypotheses": []}
            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", return_value=abst_resp):
                out_a = orch.run(goal="Check rule", actor=actor, include_public_research=False, investigation_context=inv_empty)
            assert out_a["outcome"] == "abstained"
        finally:
            st.close()


# -------------------- 8. Web UI persists grounding_report & uses l1_verified status --------------------

def test_web_brief_persists_grounding_report_and_l1_verified_citation_status() -> None:
    import shutil
    from vaidh_app.config import RUNS_DIR
    client = TestClient(web_app.app)
    s_resp = client.post("/api/workspace/new", json={"label": "v21_test", "seed_demo": True})
    assert s_resp.status_code == 200, s_resp.text
    run_id = s_resp.json()["run_id"]
    try:
        mock_orch_out = {
            "outcome": "success",
            "outcome_reason": "supported_synthesis",
            "summary": "Brief prepared from petition.",
            "facts": {},
            "evidence_ids": ["matter-a-petition:v1"],
            "rejected_evidence_ids": [],
            "clarification_questions": [],
            "units_invoked": [],
            "source_versions_used": [{"document_id": "matter-a-petition", "version": "v1"}],
            "memory_keys_used": [],
            "excluded_stale_memory_keys": [],
            "lesson_visibilities_used": [],
            "observed_visibilities_used": [],
            "grounding_report": {
                "grounded": True,
                "flags": [],
                "removed_fact_values": [],
                "stale_or_wrong_fact_keys": [],
                "summary_adjusted": False,
                "removed_summary_sentences_count": 0,
            },
        }
        with patch.object(Orchestrator, "run", return_value=mock_orch_out):
            ask_resp = client.post("/api/workspace/ask", json={
                "run_id": run_id, "actor_id": "nisha", "message": "Prepare brief",
                "task_kind": "brief", "orchestration_mode": "fixed_sequential",
                "include_public_research": False,
            })
        assert ask_resp.status_code == 200, ask_resp.text
        meta = ask_resp.json()["answer"]
        assert meta["grounding_report"] is not None and meta["grounding_report"]["grounded"] is True
        assert meta["outcome_reason"] == "supported_synthesis"
        assert meta["citations"] and meta["citations"][0]["overall_status"] == "l1_verified"
        # Confirm persisted in SQLite ui_chat_messages.meta_json
        st = SQLiteStore(RUNS_DIR / run_id / "state.db")
        try:
            row = st.conn.execute("SELECT meta_json FROM ui_chat_messages WHERE role='assistant' ORDER BY rowid DESC LIMIT 1").fetchone()
            assert row is not None
            persisted = json.loads(row[0])
            assert persisted["grounding_report"]["grounded"] is True
            assert persisted["citations"][0]["overall_status"] == "l1_verified"
        finally:
            st.close()
    finally:
        shutil.rmtree(RUNS_DIR / run_id, ignore_errors=True)
