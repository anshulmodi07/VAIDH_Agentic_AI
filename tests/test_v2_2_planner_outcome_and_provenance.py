"""Positive & negative regression tests for generic improvements #1-#5 (v2.2).

Zero hardcoded benchmark keys, zero live LLM calls, zero weakened ACL/provenance checks.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_v2_common36 import _prepare_fresh_run_dir
from vaidh_app.config import RUNS_DIR, RuntimeConfig
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.output_provenance import (
    REJECTED_MEMORY,
    REJECTED_SUPERSEDED,
    REJECTED_UNRECOGNIZED_OR_UNAUTH,
    validate_output_provenance,
)
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import ActorScope, DocumentRecord
from vaidh_app.store import SQLiteStore
from vaidh_app.web import app as web_app


# --- #1: Read-only capability filter & DAG defense-in-depth ---

def test_dag_planner_excludes_mutating_capabilities_and_blocks_rogue_dispatch() -> None:
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared", "team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "t1.db")
        try:
            st.add_document(DocumentRecord(document_id="doc1", version="v1", matter="M1", visibility="team_internal", text="Current notice dated 2027-05-01."))
            cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep")
            llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=st, budget_cap=6)
            orch = Orchestrator(store=st, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")

            caps = orch._healthy_capability_summary(include_public_research=False)
            cap_ids = {c["id"] for c in caps}
            assert "read_document" in cap_ids and "search_documents" in cap_ids and "read_memory" in cap_ids
            assert "write_memory" not in cap_ids
            assert "prepare_action" not in cap_ids
            assert "apply_action" not in cap_ids

            # Negative control: even if a rogue planner emits prepare_action -> apply_action, DAG blocks it!
            rogue_plan = json.dumps({
                "need_research": False, "units": [],
                "subtasks": [
                    {"id": "n1", "capability": "read_document", "depends_on": [], "args": {"document_id": "doc1", "version": "v1"}},
                    {"id": "n2", "capability": "prepare_action", "depends_on": ["n1"], "args": {}},
                    {"id": "n3", "capability": "apply_action", "depends_on": ["n2"], "args": {}},
                ],
                "parallel_groups": [], "clarification_needed": False, "rationale": "rogue",
            })
            synth_ok = json.dumps({"outcome": "success", "summary": "Notice dated 2027-05-01.", "facts": {"notice_date": "2027-05-01"}, "evidence_ids": ["doc1"]})

            def _fake(**kw):
                if kw.get("kind") == "dag_plan":
                    # Verify prompt payload never lists mutating tools!
                    pl = json.loads(kw["user_prompt"])
                    adv_ids = {c["id"] for c in pl["healthy_capabilities"]}
                    assert not (adv_ids & {"write_memory", "prepare_action", "apply_action"})
                    return LLMResponse(text=rogue_plan, model="m-fast", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01)
                return LLMResponse(text=synth_ok, model="m-fast", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01)

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_fake):
                out = orch.run(goal="Check notice", actor=actor, include_public_research=False)
            assert "n2" in out["degraded_nodes"]
            assert "n3" in out["skipped_nodes"]
            assert out["outcome"] == "abstained" and out["outcome_reason"] == "degraded_execution"
        finally:
            st.close()


# --- #2: _plan_dag JSON repair retry on no_json_object_found ---

def test_plan_dag_retries_once_on_no_json_and_respects_budget_floor() -> None:
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "t2.db")
        try:
            cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep")
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=5)
            orch = Orchestrator(store=st, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")
            ctx = {"documents": [{"document_id": "d1", "version": "v1"}], "memories": []}

            # Positive: prose first -> valid JSON on repair retry
            kinds: list[str] = []

            def _recover(**kw):
                kinds.append(kw.get("kind", ""))
                if len(kinds) == 1:
                    return LLMResponse(text="Let me think about the documents first.", model="m-fast", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01)
                return LLMResponse(
                    text='{"need_research": false, "units": [], "subtasks": [{"id":"r1","capability":"read_document","depends_on":[],"args":{"document_id":"d1","version":"v1"}}], "parallel_groups": [], "clarification_needed": false, "rationale": "ok"}',
                    model="m-fast", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01,
                )

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_recover):
                plan = orch._plan_dag(goal="Check d1", actor=actor, include_public_research=False, remaining_budget=5, ctx_bundle=ctx)
            assert plan["planner_mode"] == "llm_dag_json_repair_retry"
            assert kinds == ["dag_plan", "dag_plan_json_repair_retry"]

            # Negative: tight budget (< 2 remaining after first call) MUST NOT retry
            llm_tight = MeteredLLMClient(cfg, use_cache=False, budget_cap=2)
            orch_tight = Orchestrator(store=st, resources=CorpusResources(), llm=llm_tight, mode="adaptive_dag_parallel")
            calls_tight = [0]

            def _bad_prose(**kw):
                calls_tight[0] += 1
                llm_tight.model_calls += 1
                return LLMResponse(text="still not json", model="m-fast", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01)

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm_tight, "complete", side_effect=_bad_prose):
                p_tight = orch_tight._plan_dag(goal="Check d1", actor=actor, include_public_research=False, remaining_budget=3, ctx_bundle=ctx)
            assert p_tight["planner_mode"] == "fallback_compact"
            assert calls_tight[0] == 1
        finally:
            st.close()


# --- #3: Synthesis prompt balances valid negative answers vs unconfirmed decisive facts ---

def test_valid_negative_answer_stays_success_and_prompt_rules_present() -> None:
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "t3.db")
        try:
            st.add_document(DocumentRecord(document_id="policy", version="v1", matter="M1", visibility="team_internal", text="Early termination without 30 days written notice is NOT permitted."))
            cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep")
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=4)
            orch = Orchestrator(store=st, resources=CorpusResources(), llm=llm, mode="fixed_sequential")

            seen_sys: list[str] = []

            def _neg_ans(**kw):
                seen_sys.append(kw["system_prompt"])
                return LLMResponse(
                    text=json.dumps({
                        "outcome": "success",
                        "summary": "No: early termination without 30 days written notice is not permitted under policy:v1.",
                        "facts": {"termination_without_notice_permitted": False},
                        "evidence_ids": ["policy"],
                        "rejected_evidence_ids": [],
                        "clarification_questions": [],
                    }),
                    model="m-fast", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
                )

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_neg_ans):
                out = orch.run(goal="Is termination allowed without notice?", actor=actor, include_public_research=False)

            assert out["outcome"] == "success"
            assert out["facts"]["termination_without_notice_permitted"] is False
            synth_sys = seen_sys[-1]
            assert "OUTCOME & NEGATIVE-ANSWER RULE" in synth_sys
            assert "valid negative" in synth_sys.lower()
            assert "REFUTED-SOURCE RULE" in synth_sys
        finally:
            st.close()


# --- #4: Active-but-refuted IDs preserved; zero echo on unauthorized/unknown/decorated IDs ---

def test_provenance_preserves_refuted_active_doc_id_without_weakening_zero_echo() -> None:
    actor = ActorScope(actor_id="client", matter="M1", allowed_matters=["M1"], allowed_visibility=["matter_shared"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "t4.db")
        try:
            st.add_document(DocumentRecord(document_id="rule_notice", version="v1", matter="M1", visibility="matter_shared", text="Standard notice is 14 days."))
            st.add_document(DocumentRecord(document_id="rule_payment", version="v1", matter="M1", visibility="matter_shared", text="Payment due in 10 days."))
            st.add_document(DocumentRecord(document_id="rule_old", version="v1", matter="M1", visibility="matter_shared", text="Old notice was 7 days."))
            st.add_document(DocumentRecord(document_id="rule_new", version="v1", matter="M1", visibility="matter_shared", text="Current notice is 14 days.", supersedes="rule_old"))
            st.add_document(DocumentRecord(document_id="rule_notice", version="v2", matter="M1", visibility="matter_shared", text="Updated notice is 14 days.", supersedes="v1"))
            st.add_document(DocumentRecord(document_id="secret_priv", version="v9", matter="M1", visibility="lawyer_private", text="Confidential."))

            prov = validate_output_provenance(
                out={
                    "evidence_ids": ["rule_notice:v2"],
                    "rejected_evidence_ids": [
                        "rule_payment",           # active permitted, NOT cited -> PRESERVE canonical ID!
                        "rule_notice",            # active BUT already cited in evidence_ids -> generic bucket!
                        "rule_old:v1",            # permitted superseded -> REJECTED_SUPERSEDED!
                        "memory:cached_days",     # memory ref -> REJECTED_MEMORY!
                        "secret_priv:v9",         # unauthorized private -> ZERO ECHO!
                        "SECRET_PRIV",            # case variant -> ZERO ECHO!
                        "fake_nonexistent_doc",   # nonexistent -> ZERO ECHO!
                    ],
                },
                actor=actor,
                store=st,
                active_docs=[],
                superseded_docs=[{"document_id": "rule_old", "version": "v1", "matter": "M1", "visibility": "matter_shared"}],
                research_hits=[],
            )
            assert prov.evidence_ids == ["rule_notice"]
            assert "rule_payment" in prov.rejected_evidence_ids
            assert REJECTED_SUPERSEDED in prov.rejected_evidence_ids
            assert REJECTED_MEMORY in prov.rejected_evidence_ids
            assert REJECTED_UNRECOGNIZED_OR_UNAUTH in prov.rejected_evidence_ids
            blob = json.dumps(prov.rejected_evidence_ids)
            for forbidden in ("secret_priv", "SECRET_PRIV", "v9", "fake_nonexistent_doc", "rule_old", "cached_days"):
                assert forbidden not in blob, f"LEAKED {forbidden!r} in {blob}"
        finally:
            st.close()

    # Web endpoint check: active refuted doc preserved, private doc redacted!
    client = TestClient(web_app.app)
    s_resp = client.post("/api/workspace/new", json={"label": "v22_refuted_test", "seed_demo": True})
    assert s_resp.status_code == 200
    rid = s_resp.json()["run_id"]
    try:
        mock_out = {
            "outcome": "success",
            "outcome_reason": "supported_synthesis",
            "summary": "Checked sources.",
            "facts": {},
            "evidence_ids": ["matter-a-petition:v1"],
            "rejected_evidence_ids": ["matter-a-response", "TOP-SECRET-LEAK"],
            "clarification_questions": [],
            "units_invoked": [],
            "source_versions_used": [{"document_id": "matter-a-petition", "version": "v1"}],
            "memory_keys_used": [],
            "excluded_stale_memory_keys": [],
            "lesson_visibilities_used": [],
            "observed_visibilities_used": [],
        }
        with patch.object(Orchestrator, "run", return_value=mock_out):
            r = client.post("/api/workspace/ask", json={
                "run_id": rid, "actor_id": "nisha", "message": "Check.",
                "task_kind": "brief", "orchestration_mode": "fixed_sequential", "include_public_research": False,
            })
        assert r.status_code == 200
        ans = r.json()["answer"]
        assert "matter-a-response" in ans["rejected_evidence_ids"]
        assert REJECTED_UNRECOGNIZED_OR_UNAUTH in ans["rejected_evidence_ids"]
        assert "TOP-SECRET-LEAK" not in json.dumps(ans["rejected_evidence_ids"])
    finally:
        shutil.rmtree(RUNS_DIR / rid, ignore_errors=True)


# --- #5: Preserve interrupted run dir evidence & create fresh retry dir ---

def test_prepare_fresh_run_dir_archives_interrupted_evidence() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        # First run: empty/new -> no archive
        r1, arch1 = _prepare_fresh_run_dir(base, "official_X_t1")
        assert arch1 is None and r1.exists() and not any(r1.iterdir())

        # Simulate interrupted attempt leaving partial state.db behind
        marker = r1 / "state.db"
        marker.write_text("partial-interrupted-evidence", encoding="utf-8")

        # Retry: old dir archived intact with evidence preserved; new rdir completely empty!
        r2, arch2 = _prepare_fresh_run_dir(base, "official_X_t1")
        assert arch2 is not None and arch2.exists()
        assert "official_X_t1_interrupted_" in arch2.name
        assert (arch2 / "state.db").read_text(encoding="utf-8") == "partial-interrupted-evidence"
        assert r2 == base / "official_X_t1"
        assert r2.exists() and not any(r2.iterdir())
