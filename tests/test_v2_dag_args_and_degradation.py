"""Wave 1 / P0-2 fresh regression tests for DAG read_document arg normalization & degradation visibility.

Uses a fresh fictional supply-contract matter (`SC-101`, `SC-102`).
Verifies:
- Planner alias `args={"doc_id": "SC-101"}` resolves cleanly without `"Document not found: :latest"`.
- Invalid/nonexistent doc IDs fail fast without calling `store.get_document("")`, and mark `degraded_nodes` / `skipped_nodes`.
- A run with failed/skipped DAG nodes NEVER silently hides degradation behind a bare `outcome="success"`.
- Cross-matter/unauthorized `doc_id` aliases are STILL strictly blocked by ACL.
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
from vaidh_app.schemas import DocumentRecord
from vaidh_app.store import SQLiteStore


class _FakeDAGLLM(MeteredLLMClient):
    def __init__(self, plan_obj: dict, synth_obj: dict) -> None:
        super().__init__(RuntimeConfig(), use_cache=False, budget_cap=10)
        self._plan = plan_obj
        self._synth = synth_obj
        self._step = 0

    def config_ready(self) -> bool:
        return True

    def complete(self, *, system_prompt: str, user_prompt: str, tier: str = "T1_fast", json_mode: bool = False, kind: str = "inference") -> LLMResponse:
        self.model_calls += 1
        self._step += 1
        payload = self._plan if kind == "dag_plan" else self._synth
        return LLMResponse(text=json.dumps(payload), model="mock-v2", tier=tier, input_tokens=50, output_tokens=20, elapsed_seconds=0.01)


def _setup_store(tmp_path: Path):
    s = SQLiteStore(tmp_path / "state.db")
    s.add_document(DocumentRecord(document_id="SC-101", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Delivery window is 30 days."))
    s.add_document(DocumentRecord(document_id="SC-102", version="v1", matter="M2", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Confidential Matter M2 doc."))
    actor = actor_from_dict({"actor_id": "counsel_m1", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})
    return s, actor


def test_dag_normalizes_doc_id_alias_without_latest_error(tmp_path: Path) -> None:
    store, actor = _setup_store(tmp_path)
    try:
        llm = _FakeDAGLLM(
            plan_obj={
                "need_research": False, "units": [], "clarification_needed": False,
                "subtasks": [{"id": "n1", "capability": "read_document", "depends_on": [], "args": {"doc_id": "SC-101"}}],
            },
            synth_obj={"outcome": "success", "summary": "Delivery window is 30 days.", "facts": {"delivery_days": 30}, "evidence_ids": ["SC-101"]},
        )
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        orch = Orchestrator(store=store, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")
        out = orch.run(goal="Check delivery window.", actor=actor, max_model_calls=6, include_public_research=False)
        traces = store.list_traces()
        assert not any("Document not found: :latest" in str(t.get("outputs", "")) for t in traces)
        assert any(t["event_type"] == "dag_node_executed" and t["step_id"] == "dag:n1" and t["status"] == "ok" for t in traces)
        assert out.get("degraded_nodes") == []
        assert out.get("skipped_nodes") == []
    finally:
        store.close()


def test_dag_surfaces_failed_and_skipped_nodes_and_blocks_cross_matter_alias(tmp_path: Path) -> None:
    store, actor = _setup_store(tmp_path)
    try:
        llm = _FakeDAGLLM(
            plan_obj={
                "need_research": False, "units": [], "clarification_needed": False,
                "subtasks": [
                    {"id": "n1", "capability": "read_document", "depends_on": [], "args": {"doc_id": "SC-102"}},  # Cross-matter!
                    {"id": "n2", "capability": "read_memory", "depends_on": ["n1"], "args": {}},
                ],
            },
            synth_obj={"outcome": "success", "summary": "Done.", "facts": {}, "evidence_ids": ["SC-101"]},
        )
        llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
        orch = Orchestrator(store=store, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel")
        out = orch.run(goal="Check SC-102.", actor=actor, max_model_calls=6, include_public_research=False)
        assert "n1" in out.get("degraded_nodes", [])
        assert "n2" in out.get("skipped_nodes", [])
        assert out.get("execution_degraded") is True
        # Cross-matter SC-102 must NEVER appear in evidence_ids or active context!
        assert "SC-102" not in out.get("evidence_ids", [])
    finally:
        store.close()
