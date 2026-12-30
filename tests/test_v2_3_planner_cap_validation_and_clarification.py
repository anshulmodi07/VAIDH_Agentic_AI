"""Positive & negative regression tests for v2.3 planner validation, bounded repair & synthesis awareness.

Zero hardcoded benchmark keys, zero live LLM calls, zero weakened execution/ACL/grounding safeguards.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vaidh_app.config import RuntimeConfig
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import ActorScope, DocumentRecord
from vaidh_app.store import SQLiteStore


def test_plan_dag_prompt_scopes_units_and_states_synthesis_awareness() -> None:
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "p1.db")
        try:
            cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep")
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=5)
            orch = Orchestrator(store=st, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")
            ctx = {"documents": [{"document_id": "d1", "version": "v1"}], "memories": []}
            seen_sys: list[str] = []

            def _ok(**kw):
                seen_sys.append(kw["system_prompt"])
                return LLMResponse(
                    text=json.dumps({"need_research": False, "units": ["conclusions"], "subtasks": [{"id": "t1", "capability": "read_document", "depends_on": [], "args": {"document_id": "d1", "version": "v1"}}], "parallel_groups": [], "clarification_needed": False, "rationale": "ok"}),
                    model="m-fast", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
                )

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_ok):
                p_off = orch._plan_dag(goal="Summarize d1 and build checklist", actor=actor, include_public_research=False, remaining_budget=5, ctx_bundle=ctx)
            # When public research is disabled: corpus unit names must NOT be advertised & returned units must be empty!
            assert "extractive_summaries" not in seen_sys[0]
            assert "DISABLED" in seen_sys[0]
            assert "SYNTHESIS AWARENESS" in seen_sys[0]
            assert "NEVER set `clarification_needed=true`" in seen_sys[0]
            assert p_off["units"] == []

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_ok):
                p_on = orch._plan_dag(goal="Check precedent", actor=actor, include_public_research=True, remaining_budget=5, ctx_bundle=ctx)
            assert "unit:<name>" in seen_sys[1]
            assert p_on["units"] == ["conclusions"]
        finally:
            st.close()


def test_plan_dag_bounded_repair_fixes_hallucinated_cap_and_prefixes_public_unit() -> None:
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "p2.db")
        try:
            st.add_document(DocumentRecord(document_id="safe", version="v1", matter="M1", visibility="team_internal", text="Matter A delayed invoice."))
            cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep")
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=6)
            orch = Orchestrator(store=st, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")
            ctx = {"documents": [{"document_id": "safe", "version": "v1"}], "memories": []}
            kinds: list[str] = []

            def _repair_ok(**kw):
                kinds.append(kw.get("kind", ""))
                if len(kinds) == 1:
                    # First plan hallucinates bare unit name `extractive_summaries` while public research is OFF
                    return LLMResponse(
                        text=json.dumps({
                            "need_research": False, "units": [],
                            "subtasks": [
                                {"id": "t1", "capability": "read_document", "depends_on": [], "args": {"document_id": "safe", "version": "v1"}},
                                {"id": "t2", "capability": "extractive_summaries", "depends_on": ["t1"], "args": {}},
                            ],
                            "parallel_groups": [], "clarification_needed": False, "rationale": "bad cap",
                        }),
                        model="m-fast", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
                    )
                # Bounded repair returns exact allowlisted plan!
                pl = json.loads(kw["user_prompt"])
                assert {"id": "t2", "capability": "extractive_summaries"} in pl["rejected_subtasks"]
                assert "read_document" in pl["allowed_capability_ids"]
                assert "prepare_action" not in pl["allowed_capability_ids"]
                return LLMResponse(
                    text=json.dumps({
                        "need_research": False, "units": [],
                        "subtasks": [{"id": "t1", "capability": "read_document", "depends_on": [], "args": {"document_id": "safe", "version": "v1"}}],
                        "parallel_groups": [], "clarification_needed": False, "rationale": "repaired",
                    }),
                    model="m-fast", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
                )

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_repair_ok):
                plan = orch._plan_dag(goal="Summarize safe", actor=actor, include_public_research=False, remaining_budget=6, ctx_bundle=ctx)
            assert kinds == ["dag_plan", "dag_plan_cap_repair_retry"]
            assert plan["planner_mode"] == "llm_dag_cap_repair_retry"
            assert plan["invalid_subtasks"] == []
            assert [s["capability"] for s in plan["subtasks"]] == ["read_document"]

            # Public research ON: bare unit name normalizes deterministically to `unit:<name>` (0 repair calls!)
            llm_pub = MeteredLLMClient(cfg, use_cache=False, budget_cap=4)
            orch_pub = Orchestrator(store=st, resources=CorpusResources(), llm=llm_pub, mode="adaptive_dag_parallel")
            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm_pub, "complete", return_value=LLMResponse(
                     text=json.dumps({"need_research": True, "units": ["citations"], "subtasks": [{"id": "u1", "capability": "citations", "depends_on": [], "args": {"document_id": "sc-1"}}], "parallel_groups": [], "clarification_needed": False, "rationale": "cite"}),
                     model="m-fast", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01,
                 )) as m_pub:
                p_pub = orch_pub._plan_dag(goal="Cite authority", actor=actor, include_public_research=True, remaining_budget=4, ctx_bundle=ctx)
            assert m_pub.call_count == 1
            assert p_pub["subtasks"][0]["capability"] == "unit:citations"
            assert p_pub["prefixed_capabilities"] == ["citations->unit:citations"]
            assert p_pub["invalid_subtasks"] == []
        finally:
            st.close()


def test_plan_dag_negative_persistent_unknown_capability_never_silently_dropped() -> None:
    """Negative control: if an invalid/required capability persists after bounded repair, DO NOT silently drop it!"""
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "p3.db")
        try:
            st.add_document(DocumentRecord(document_id="doc1", version="v1", matter="M1", visibility="team_internal", text="Active doc."))
            cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep")
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=6)
            orch = Orchestrator(store=st, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")

            bad_plan = json.dumps({
                "need_research": False, "units": [],
                "subtasks": [
                    {"id": "t1", "capability": "read_document", "depends_on": [], "args": {"document_id": "doc1", "version": "v1"}},
                    {"id": "t2", "capability": "bogus_external_api", "depends_on": ["t1"], "args": {}},
                ],
                "parallel_groups": [], "clarification_needed": False, "rationale": "needs missing api",
            })
            synth = json.dumps({"outcome": "success", "summary": "Read doc1.", "facts": {}, "evidence_ids": ["doc1"]})
            kinds: list[str] = []

            def _always_bad(**kw):
                k = kw.get("kind", "")
                kinds.append(k)
                if k.startswith("dag_plan"):
                    return LLMResponse(text=bad_plan, model="m-fast", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01)
                return LLMResponse(text=synth, model="m-fast", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01)

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_always_bad):
                out = orch.run(goal="Use bogus_external_api", actor=actor, include_public_research=False)

            assert kinds.count("dag_plan") == 1
            assert kinds.count("dag_plan_cap_repair_retry") == 1  # bounded to EXACTLY 1 repair!
            assert "t2" in out["degraded_nodes"]
            assert out["outcome"] == "abstained" and out["outcome_reason"] == "degraded_execution"
        finally:
            st.close()


def test_plan_dag_negative_tight_budget_skips_cap_repair_and_keeps_invalid_visible() -> None:
    actor = ActorScope(actor_id="u1", matter="M1", allowed_matters=["M1"], allowed_visibility=["team_internal"])
    with tempfile.TemporaryDirectory() as td:
        st = SQLiteStore(Path(td) / "p4.db")
        try:
            cfg = RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep")
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=2)
            orch = Orchestrator(store=st, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")
            calls = [0]

            def _bad_once(**kw):
                calls[0] += 1
                llm.model_calls += 1
                return LLMResponse(
                    text=json.dumps({"need_research": False, "units": [], "subtasks": [{"id": "x1", "capability": "extract_dates", "depends_on": [], "args": {}}], "parallel_groups": [], "clarification_needed": False, "rationale": "x"}),
                    model="m-fast", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01,
                )

            with patch.object(RuntimeConfig, "is_llm_configured", return_value=True), \
                 patch.object(llm, "complete", side_effect=_bad_once):
                plan = orch._plan_dag(goal="Extract dates", actor=actor, include_public_research=False, remaining_budget=3, ctx_bundle={"documents": [], "memories": []})
            assert calls[0] == 1  # budget floor respected!
            assert plan["invalid_subtasks"] == [{"id": "x1", "capability": "extract_dates"}]
            assert plan["subtasks"][0]["capability"] == "extract_dates"
        finally:
            st.close()
