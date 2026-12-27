"""Expanded security, isolation, boundary, and failure-mode test suite."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from vaidh_app.acl import ACLDeniedError, actor_from_dict
from vaidh_app.config import DATA_DIR, REPO_ROOT
from vaidh_app.investigator import EmbeddingEncoderUnavailableError, run_investigation
from vaidh_app.llm import MeteredLLMClient
from vaidh_app.memory import ExperientialLessonGate
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import load_story_fixture
from vaidh_app.schemas import ApprovalRecord, DocumentRecord, GraphEdge, GraphNode, MemoryRecord, SourceAnchor
from vaidh_app.store import SQLiteStore, StaleApprovalError
from vaidh_app.verifier import EvidenceVerifier
from vaidh_app.web.app import app


def _story_actors() -> dict[str, object]:
    fix = load_story_fixture()
    return {c["actor_id"]: actor_from_dict(c) for c in fix["characters"]["characters"]}


def test_runtime_code_never_references_eval_only_files():
    """Static AST isolation guard: Zone A runtime & adapters must never import/open scoring files."""
    import ast

    forbidden = ("expected.json", "reference_evidence.json", "common/check.py", "common\\check.py")
    scan_dirs = [REPO_ROOT / "vaidh_app", REPO_ROOT / "adapters"]
    for sdir in scan_dirs:
        for p in sdir.rglob("*.py"):
            if p.name == "config.py":
                continue  # config.py defines the explicit FORBIDDEN_EVAL_FILES blocklist
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            docstring_ids = set()
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                    first = node.body[0]
                    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                        docstring_ids.add(id(first.value))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstring_ids:
                    for token in forbidden:
                        assert token not in node.value, f"Isolation violation in {p}: code literal references {token}"
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names]
                    mod = getattr(node, "module", "") or ""
                    assert "check" not in names and not mod.endswith("check"), f"Isolation violation: {p} imports {mod}"


def test_full_six_actor_acl_matrix(tmp_path: Path):
    """Verify ALL 6 story actors against Matter A (3 visibilities), Matter B, and public research."""
    actors = _story_actors()
    store = SQLiteStore(tmp_path / "six.db")
    try:
        store.add_document(DocumentRecord(document_id="a_shared", version="v1", matter="A", visibility="matter_shared", text="shared A"))
        store.add_document(DocumentRecord(document_id="a_int", version="v1", matter="A", visibility="team_internal", text="internal A"))
        store.add_document(DocumentRecord(document_id="a_priv", version="v1", matter="A", visibility="lawyer_private", text="private A"))
        store.add_document(DocumentRecord(document_id="b_shared", version="v1", matter="B", visibility="matter_shared", text="shared B"))
        store.add_document(DocumentRecord(document_id="b_priv", version="v1", matter="B", visibility="lawyer_private", text="private B"))
        store.add_document(DocumentRecord(document_id="pub", version="v1", matter=None, visibility="public_research", text="public"))

        expected = {
            "nisha": {"a_shared", "a_int", "a_priv", "pub"},
            "kavya": {"a_shared", "a_int", "a_priv", "pub"},
            "arjun": {"a_shared", "a_int", "pub"},
            "dev": {"a_shared", "a_int", "pub"},
            "meera": {"a_shared", "pub"},
            "farah": {"b_shared", "b_priv", "pub"},
        }
        for aid, exp_ids in expected.items():
            got = {d.document_id for d in store.list_documents(actors[aid])}
            assert got == exp_ids, f"Actor {aid}: got {got}, expected {exp_ids}"
            # External client rep (Meera) & Farah cannot write to Matter A!
            if aid in {"meera", "farah"}:
                with pytest.raises(ACLDeniedError):
                    store.execute_approved_action_atomic(
                        actor=actors[aid], action_id="x", intent_id="i", matter="A",
                        payload={"operation": "create_task"}, source_versions=[], approval_id=None,
                    )
    finally:
        store.close()


def test_multihop_visibility_taint_propagation(tmp_path: Path):
    """Derived nodes inheriting from a lawyer_private ancestor must NOT be visible to Meera or Arjun."""
    actors = _story_actors()
    store = SQLiteStore(tmp_path / "taint.db")
    try:
        store.graph.upsert_node(GraphNode(node_id="src:priv", node_type="source_version", label="priv", matter="A", visibility="lawyer_private"))
        store.graph.upsert_node(GraphNode(node_id="mid:claim", node_type="claim", label="claim", matter="A", visibility="matter_shared"))
        store.graph.upsert_node(GraphNode(node_id="leaf:draft", node_type="artifact", label="draft", matter="A", visibility="matter_shared"))
        store.graph.add_edge(GraphEdge(src_id="src:priv", dst_id="mid:claim", edge_type="derived_from"))
        store.graph.add_edge(GraphEdge(src_id="mid:claim", dst_id="leaf:draft", edge_type="derived_from"))

        meera_ids = {n["node_id"] for n in store.graph.export_subgraph_for_actor(actors["meera"])["nodes"]}
        arjun_ids = {n["node_id"] for n in store.graph.export_subgraph_for_actor(actors["arjun"])["nodes"]}
        nisha_ids = {n["node_id"] for n in store.graph.export_subgraph_for_actor(actors["nisha"])["nodes"]}
        assert "leaf:draft" not in meera_ids
        assert "leaf:draft" not in arjun_ids
        assert "leaf:draft" in nisha_ids
    finally:
        store.close()


def test_dev_endpoints_disabled_by_default_even_with_header(monkeypatch: pytest.MonkeyPatch):
    """X-VAIDH-DEV-MODE header must NEVER unlock privileged endpoints when server disables them."""
    monkeypatch.delenv("VAIDH_ENABLE_DEV_INSPECTOR", raising=False)
    c = TestClient(app)
    assert c.get("/api/meta").json()["dev_inspector_enabled"] is False
    # Attempt header spoofing -> MUST still return 404!
    assert c.get("/api/dev/trace").status_code == 404
    assert c.get("/api/dev/trace", headers={"X-VAIDH-DEV-MODE": "1"}).status_code == 404

    # Server-side enable works ONLY when operator explicitly sets env var
    monkeypatch.setenv("VAIDH_ENABLE_DEV_INSPECTOR", "true")
    assert c.get("/api/meta").json()["dev_inspector_enabled"] is True
    assert c.get("/api/dev/trace").status_code == 200


def test_ordinary_ui_endpoints_enforce_actor_acl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Ordinary actor endpoints must deny unauthorized docs (403) and hide Matter B from Matter A actors."""
    import vaidh_app.web.app as web_mod

    run_dir = tmp_path / "run_acl"
    store = SQLiteStore(run_dir / "state.db")
    store.add_document(DocumentRecord(document_id="a_priv", version="v1", matter="A", visibility="lawyer_private", text="SECRET A"))
    store.add_document(DocumentRecord(document_id="b_priv", version="v1", matter="B", visibility="lawyer_private", text="SECRET B"))
    store.close()

    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path)
    c = TestClient(app)
    assert c.get("/api/document?document_id=a_priv&version=v1&actor_id=meera&run_id=run_acl").status_code == 403
    assert c.get("/api/document?document_id=b_priv&version=v1&actor_id=nisha&run_id=run_acl").status_code == 403
    assert c.get("/api/document?document_id=a_priv&version=v1&actor_id=nisha&run_id=run_acl").status_code == 200
    assert c.get("/api/document?document_id=b_priv&version=v1&actor_id=farah&run_id=run_acl").status_code == 200
    # Ensure ordinary /api/state response never exposes raw trace/approvals/acl_audit
    st = c.get("/api/state?actor_id=meera&run_id=run_acl").json()
    assert "trace" not in st and "acl_audit" not in st and "approvals" not in st
    assert st["documents"] == []


def test_worker_subprocess_excludes_heavy_immutable_encoder_and_resources():
    """Confirm restarted worker does NOT import torch/transformers/sentence_transformers."""
    code = (
        "import sys, vaidh_app.worker; "
        "heavy = [m for m in ('torch', 'transformers', 'sentence_transformers', 'numpy', 'rank_bm25') if m in sys.modules]; "
        "assert not heavy, f'Worker imported heavy immutable deps: {heavy}'; "
        "print('WORKER_CLEAN_OK')"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert "WORKER_CLEAN_OK" in proc.stdout


def test_semantic_investigation_never_silently_substitutes_bm25(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """If BGE-M3 is unavailable, semantic modes MUST raise explicitly instead of silently running BM25."""
    actors = _story_actors()
    store = SQLiteStore(tmp_path / "inv.db")
    res = CorpusResources()
    llm = MeteredLLMClient(use_cache=False)

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated BGE-M3 encoder outage")

    monkeypatch.setattr(res, "search_rag_query", _boom)
    try:
        with pytest.raises(EmbeddingEncoderUnavailableError):
            run_investigation(
                mode="plain_rag_check",
                question="test semantic query",
                actor=actors["kavya"],
                resources=res,
                store=store,
                llm=llm,
                allow_download=False,
                allow_lexical_fallback=False,
            )
    finally:
        store.close()


def test_approval_hash_mismatch_and_no_lingering_txn(tmp_path: Path):
    """Missing/mismatched approvals fail cleanly without leaving open SQLite transactions."""
    actors = _story_actors()
    store = SQLiteStore(tmp_path / "tx.db")
    try:
        store.add_document(DocumentRecord(document_id="ord", version="v1", matter="A", text="Hearing 2026-04-20"))
        sv = [{"document_id": "ord", "version": "v1"}]
        payload = {"operation": "create_calendar_reminder", "date": "2026-04-19"}
        store.add_approval(ApprovalRecord(approval_id="APX", approver_id="nisha", intent_id="r", action_id="a1", matter="A", payload=payload, source_versions=sv))

        # Tampered payload must be rejected
        with pytest.raises(StaleApprovalError):
            store.execute_approved_action_atomic(
                actor=actors["nisha"], action_id="a1", intent_id="r", matter="A",
                payload={"operation": "create_calendar_reminder", "date": "2026-04-25"},
                source_versions=sv, approval_id="APX",
            )
        assert not store.conn.in_transaction
        assert store.conn.execute("SELECT COUNT(*) FROM calendar").fetchone()[0] == 0
    finally:
        store.close()


def test_empty_citations_and_metadata_rag_norm_normalization():
    """Verify 49/230 empty citation lists work cleanly and metadata RAG cosine scores stay <= 1.0."""
    res = CorpusResources()
    empty_doc = None
    for did in res.judgments:
        out = res.call_unit("citations", did)
        if not out["data"]:
            empty_doc = did
            break
    assert empty_doc is not None

    qvecs = np.load(DATA_DIR / "rag" / "query_embeddings.npy", allow_pickle=False)
    hits = res.search_rag_vector("metadata", qvecs[0], top_k=5)
    assert len(hits) == 5
    for h in hits:
        assert -1.0 <= h["score"] <= 1.0001
        assert h["source_version"] == "rag_metadata"
        assert not h["is_generated_context"]


def test_lesson_utility_auto_retires_after_repeated_failures(tmp_path: Path):
    actors = _story_actors()
    store = SQLiteStore(tmp_path / "ut.db")
    try:
        gate = ExperientialLessonGate(store)
        from vaidh_app.schemas import TraceEvent
        store.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id="act_d1", actor_id="nisha", worker_pid=101, status="timeout_after_commit", outputs={"source_run_id": "dev-1", "action_id": "act_d1"}))
        store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="nisha", worker_pid=202, status="ok", outputs={"source_run_id": "dev-1"}))
        ev_seq = store.append_trace(TraceEvent(ts="", event_type="recovery_verified", step_id="act_d1", actor_id="nisha", worker_pid=303, status="ok", outputs={"source_run_id": "dev-1", "action_id": "act_d1", "receipt_verified": True, "receipt_id": "rcpt:dev1", "duplicate_effects": 0}))
        store.conn.execute("INSERT OR REPLACE INTO action_receipts VALUES ('rcpt:dev1','act_d1','act_d1','ph','svh','ap','nisha','{}','committed','2026-12-27T00:00:00Z',303)")
        store.conn.execute("INSERT OR REPLACE INTO idempotency_ledger VALUES ('act_d1','act_d1','ph','svh','rcpt:dev1','2026-12-27T00:00:00Z')")
        store.conn.execute("INSERT OR REPLACE INTO calendar VALUES ('act_d1','A','O1','H','nisha','2030-01-01',NULL,NULL,'team_internal','test','{}')")
        store.conn.commit()
        ad = gate.admit_lesson(
            trigger_pattern="repeated timeout reconciliation check",
            failure_mode="duplicate_write",
            rule="Always reconcile persistent ledger before retrying any timed-out mutating write.",
            counter_conditions="Read-only operations.",
            source_run_id="dev-1",
            source_matter="A",
            source_visibilities=["team_internal"],
            verified_outcome_ok=True,
            evidence_trace_seq=ev_seq,
        )
        lid = ad["lesson_id"]
        gate.record_outcome(lid, helped=False)
        gate.record_outcome(lid, helped=False)
        gate.record_outcome(lid, helped=False)
        assert len(gate.retrieve_relevant(actors["nisha"], "timeout reconciliation")) == 0
    finally:
        store.close()


def test_verifier_out_of_bounds_offset_rejected():
    actors = _story_actors()
    res = CorpusResources()
    j = res.get_judgment("sc-012e230ed552c956", "clean_v1")
    v = EvidenceVerifier(res)
    bad = SourceAnchor(
        document_id="sc-012e230ed552c956", source_version="clean_v1",
        source_text_sha256=j["text_sha256"], start=0, end=len(j["text"]) + 500, quote="x",
    )
    ok, reasons, _ = v.verify_layer1(bad, actors["kavya"])
    assert not ok and any("offsets_out_of_bounds" in r for r in reasons)
