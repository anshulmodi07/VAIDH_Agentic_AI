"""Wave 1 / P0-4 fresh regression tests for generic canonical evidence_ids & output hygiene.

CRITICAL security invariant (User Req #5):
- Normalization MUST NEVER legitimize unauthorized, hallucinated, or superseded citations!
- Only active, ACL-permitted documents in the current context may remain in `evidence_ids`.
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


class _SynthOnlyLLM(MeteredLLMClient):
    def __init__(self, synth_obj: dict) -> None:
        super().__init__(RuntimeConfig(), use_cache=False, budget_cap=6)
        self._synth = synth_obj
        self.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]

    def complete(self, *, system_prompt: str, user_prompt: str, tier: str = "T1_fast", json_mode: bool = False, kind: str = "inference") -> LLMResponse:
        self.model_calls += 1
        return LLMResponse(text=json.dumps(self._synth), model="mock-v2", tier=tier, input_tokens=40, output_tokens=20, elapsed_seconds=0.01)


def test_evidence_id_normalization_strips_active_version_and_rejects_bad_or_superseded_or_private(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "state.db")
    try:
        store.add_document(DocumentRecord(document_id="DOC-1", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Original term 10 days."))
        store.add_document(DocumentRecord(document_id="DOC-2", version="v1", matter="M1", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Amended term 20 days; supersedes DOC-1.", supersedes="DOC-1"))
        store.add_document(DocumentRecord(document_id="DOC-PRIV", version="v1", matter="M1", org="O1", visibility="lawyer_private", kind="document", source_version="v1", text="Privileged note."))
        store.add_document(DocumentRecord(document_id="DOC-M2", version="v1", matter="M2", org="O1", visibility="matter_shared", kind="document", source_version="v1", text="Other matter."))
        actor = actor_from_dict({"actor_id": "assoc", "org": "O1", "matter": "M1", "allowed_matters": ["M1"], "allowed_visibility": ["matter_shared"]})

        llm = _SynthOnlyLLM({
            "outcome": "success",
            "summary": "Amended term is 20 days.",
            "facts": {"term_days": 20},
            # Mix of valid-with-version, superseded, private, cross-matter, memory-prefix, and hallucinated!
            "evidence_ids": ["DOC-2:v1", "DOC-1", "DOC-1:v1", "DOC-PRIV", "DOC-M2", "memory:term_days:v1", "HALLUC-99"],
            "counter_evidence_ids": ["DOC-2:v1", "BAD-COUNTER"],
            "rejected_evidence_ids": [],
        })
        orch = Orchestrator(store=store, resources=CorpusResources(), llm=llm, mode="fixed_sequential")
        out = orch.run(goal="Check active term.", actor=actor, max_model_calls=4, include_public_research=False)
        assert out["evidence_ids"] == ["DOC-2"]
        assert out["counter_evidence_ids"] == ["DOC-2"]
        rej = set(out["rejected_evidence_ids"])
        # Permitted superseded, memory-prefix, and nonexistent IDs stay auditable in rejected_evidence_ids
        for bad in ("DOC-1", "DOC-1:v1", "memory:term_days:v1", "HALLUC-99", "BAD-COUNTER"):
            assert bad in rej, f"Expected {bad} in rejected_evidence_ids, got {rej}"
        # Unauthorized (private / cross-matter) identifiers MUST NEVER leak in rejection metadata!
        assert "redacted:unauthorized_source" in rej
        for secret_id in ("DOC-PRIV", "DOC-M2"):
            assert secret_id not in rej, f"Unauthorized identifier {secret_id} leaked in rejected_evidence_ids!"
            assert secret_id not in str(out.get("schema_validation_errors", []))
    finally:
        store.close()
