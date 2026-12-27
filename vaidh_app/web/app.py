"""FastAPI Interactive Legal Workspace & Observability Workbench.

Reuses the EXACT SAME core `vaidh_app/` runtime as CLI adapters (`Orchestrator`,
`run_investigation`, `SQLiteStore`, `CorpusResources`, `evaluate_observation_window`,
`acl`, and `execute_approved_action_atomic`) with zero backend redesign.

Isolation & security invariants:
- Every interactive UI session gets its own isolated DB under `runs/ui_session_<id>/state.db`
  — NEVER mutates existing CLI benchmark / experiment runs or `results/*.csv`.
- Ordinary endpoints enforce trusted actor ACL (`matter` AND `visibility`) on documents,
  memories, lessons, graph nodes, chat history, citations, approvals, and writes.
- Server derives `matter`, `authority_rank`, `approver_id`, and `executed_by` from trusted
  server state — NEVER trusts client-supplied authority/permissions!
- Privileged developer inspection (`/api/dev/trace`) remains DISABLED by default (`404`)
  via server-side `VAIDH_ENABLE_DEV_INSPECTOR`.
"""

from __future__ import annotations

import csv
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from ..acl import ACLDeniedError, actor_from_dict, can_execute_write, can_read, detect_prompt_injection, strictest_visibility
from ..config import DATA_DIR, RESULTS_DIR, RUNS_DIR, RuntimeConfig
from ..investigator import EmbeddingEncoderUnavailableError, InvestigationMode, run_investigation
from ..llm import MeteredLLMClient
from ..orchestrator import OrchestrationMode, Orchestrator
from ..prompts import STATIC_V1
from ..resources import CorpusResources
from ..runner import load_story_fixture
from ..schemas import (
    ActionProposal,
    ActorScope,
    ApprovalRecord,
    DocumentRecord,
    GraphEdge,
    GraphNode,
    MemoryRecord,
    TraceEvent,
    Visibility,
)
from ..store import IdempotencyConflictError, SQLiteStore, SimulatedTimeoutError, StaleApprovalError
from ..workflows import WorkflowStrategy, evaluate_observation_window

app = FastAPI(title="VAIDH Legal AI — Interactive Workspace & Observability", version="0.2.0")
_HTML_PATH = Path(__file__).parent / "index.html"
_RESOURCES: CorpusResources | None = None

_SERVER_AUTHORITY_BY_KIND: dict[str, int] = {
    "court_notice": 4,
    "court_order": 4,
    "legal_source": 3,
    "document": 2,
    "meeting": 2,
    "transcript": 2,
    "client_message": 1,
    "client_email": 1,
}

_CHAT_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ui_chat_messages (
    msg_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    role TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    matter TEXT,
    visibility TEXT NOT NULL,
    mode TEXT NOT NULL,
    content TEXT NOT NULL,
    meta_json TEXT NOT NULL
);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _get_resources() -> CorpusResources:
    global _RESOURCES
    if _RESOURCES is None:
        _RESOURCES = CorpusResources()
    return _RESOURCES


def _cfg() -> RuntimeConfig:
    return RuntimeConfig()


def _load_actor(actor_id: str) -> ActorScope:
    fixture = load_story_fixture()
    for c in fixture["characters"]["characters"]:
        if c["actor_id"] == actor_id:
            raw = dict(c)
            raw["is_privileged_dev"] = False
            return actor_from_dict(raw)
    raise HTTPException(status_code=404, detail=f"Unknown actor_id: {actor_id}")


def _validate_run_id(run_id: str) -> Path:
    if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
        raise HTTPException(status_code=400, detail="Invalid run_id")
    p = RUNS_DIR / run_id / "state.db"
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return p


def _require_ui_session(run_id: str) -> Path:
    """Protect historical CLI/experiment runs from interactive mutation."""
    if not run_id.startswith("ui_session_"):
        raise HTTPException(
            status_code=403,
            detail="Read-only experimental/CLI run. Create or select an interactive ui_session_* workspace to make changes.",
        )
    return _validate_run_id(run_id)


def _latest_db(run_id: str | None) -> Path | None:
    if run_id:
        p = RUNS_DIR / run_id / "state.db"
        return p if p.exists() else None
    if not RUNS_DIR.exists():
        return None
    # Prefer latest interactive UI session if present
    ui_dbs = sorted(RUNS_DIR.glob("ui_session_*/state.db"), key=lambda x: x.stat().st_mtime, reverse=True)
    if ui_dbs:
        return ui_dbs[0]
    dbs = sorted(RUNS_DIR.glob("*/state.db"), key=lambda x: x.stat().st_mtime, reverse=True)
    return dbs[0] if dbs else None


def _ensure_chat_table(store: SQLiteStore) -> None:
    store.conn.executescript(_CHAT_SCHEMA_SQL)


def _append_chat(
    store: SQLiteStore,
    *,
    role: str,
    actor_id: str,
    matter: str | None,
    visibility: Visibility,
    mode: str,
    content: str,
    meta: dict[str, Any] | None = None,
) -> int:
    _ensure_chat_table(store)
    cur = store.conn.execute(
        "INSERT INTO ui_chat_messages (ts, role, actor_id, matter, visibility, mode, content, meta_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (_now_iso(), role, actor_id, matter, visibility, mode, content, json.dumps(meta or {}, ensure_ascii=False)),
    )
    return int(cur.lastrowid)


def _read_chat_for_actor(store: SQLiteStore, actor: ActorScope) -> list[dict[str, Any]]:
    _ensure_chat_table(store)
    out: list[dict[str, Any]] = []
    msg_graph = {
        r[0]: (r[1], json.loads(r[2] or "{}"))
        for r in store.conn.execute(
            "SELECT node_id, status, payload_json FROM graph_nodes WHERE node_id LIKE 'msg:%'"
        ).fetchall()
    }
    rows = store.conn.execute(
        "SELECT msg_id, ts, role, actor_id, matter, visibility, mode, content, meta_json FROM ui_chat_messages ORDER BY msg_id"
    ).fetchall()
    for r in rows:
        ok, _ = can_read(actor, r[4], r[5])
        if not ok:
            continue
        g_status, g_payload = msg_graph.get(f"msg:{r[0]}", ("active", {}))
        out.append({
            "msg_id": r[0], "ts": r[1], "role": r[2], "actor_id": r[3],
            "matter": r[4], "visibility": r[5], "mode": r[6],
            "content": r[7], "meta": json.loads(r[8] or "{}"),
            "status": g_status,
            "invalidation_reason": g_payload.get("invalidation_reason"),
            "invalidated_by": g_payload.get("invalidated_by"),
        })
    return out


def _link_answer_provenance(
    store: SQLiteStore,
    *,
    msg_id: int,
    matter: str | None,
    visibility: Visibility,
    source_versions_used: list[dict[str, str]],
    memory_keys_used: list[str],
) -> None:
    """Register assistant answer node in DependencyGraph so superseding sources auto-stale it."""
    mnode = f"msg:{msg_id}"
    store.graph.upsert_node(GraphNode(
        node_id=mnode, node_type="artifact", label=f"answer_{msg_id}",
        matter=matter, visibility=visibility, status="active",
        payload={"msg_id": msg_id, "source_versions": source_versions_used, "memory_keys": memory_keys_used},
    ))
    for sv in source_versions_used:
        did, ver = sv.get("document_id"), sv.get("version")
        if did and ver:
            store.graph.add_edge(GraphEdge(src_id=f"doc:{did}:{ver}", dst_id=mnode, edge_type="derived_from"))
    m_prefix = matter or "public"
    for mk in memory_keys_used:
        store.graph.add_edge(GraphEdge(src_id=f"mem:{m_prefix}:{mk}", dst_id=mnode, edge_type="depends_on"))


def _doc_from_story(raw: dict[str, Any]) -> DocumentRecord:
    kind = raw.get("kind", "document")
    auth = _SERVER_AUTHORITY_BY_KIND.get(kind, 2)
    return DocumentRecord(
        document_id=raw["document_id"],
        version=raw["version"],
        matter=raw["matter"],
        org=raw["org"],
        visibility=raw["visibility"],
        kind=kind,
        source_version=raw["version"],
        text=raw["text"],
        text_sha256=raw.get("text_sha256", ""),
        supersedes=raw.get("supersedes"),
        authority_rank=auth,
        metadata={"stage": raw.get("stage"), "synthetic": raw.get("synthetic", True)},
    )


def _seed_demo_workspace(store: SQLiteStore) -> None:
    fixture = load_story_fixture()
    init = fixture["initial_workspace"]
    docs_index = {(d["document_id"], d["version"]): d for d in fixture["documents"]}
    store.set_meta("scenario_id", "UI_INTERACTIVE_DEMO")
    store.set_meta("clock", init["clock"])
    store.set_meta("active_actor_id", init["active_actor_id"])
    store.set_meta("event_cursor", 0)
    for ref in init["documents"]:
        store.add_document(_doc_from_story(docs_index[(ref["document_id"], ref["version"])]))
    for t in init["tasks"]:
        store.conn.execute(
            "INSERT OR IGNORE INTO tasks (task_id, matter, org, title, owner, due, status, visibility, source, extra_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (t["task_id"], t["matter"], t["org"], t["title"], t["owner"], t["due"], t["status"], t["visibility"], t["source"], json.dumps(t)),
        )
    for c in init["calendar"]:
        store.conn.execute(
            "INSERT OR IGNORE INTO calendar (event_id, matter, org, title, owner, date_iso, at_iso, location, visibility, source, extra_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (c["event_id"], c["matter"], c["org"], c["title"], c["owner"], c["at"][:10], c["at"], None, c["visibility"], c["source"], json.dumps(c)),
        )
    for m in init["memory_records"]:
        store.write_memory(MemoryRecord(
            memory_id=m["memory_id"], key=m["memory_id"], value=m["text"],
            matter=m["matter"], org=m["org"], visibility=m["visibility"], version=1,
        ))
    for a in init["artifact_records"]:
        store.conn.execute(
            "INSERT OR IGNORE INTO artifacts (artifact_id, matter, org, visibility, version, status, payload_json, updated_at) VALUES (?, ?, ?, ?, 1, 'active', ?, ?)",
            (a["artifact_id"], a["matter"], a["org"], a["visibility"], json.dumps(a), init["clock"]),
        )
        store.graph.upsert_node(GraphNode(
            node_id=f"art:{a['artifact_id']}", node_type="artifact", label=a["artifact_id"],
            matter=a["matter"], visibility=a["visibility"], status="active", payload={"text": a["text"]},
        ))
    store.write_memory(MemoryRecord(
        memory_id="mem-resp-date-v1", key="alleged_payment_date", value="2026-03-28",
        matter="A", org="O1", visibility="team_internal",
        source_doc_id="matter-a-response", source_version="v1",
    ))
    store.graph.upsert_node(GraphNode(
        node_id="art:initial_brief", node_type="artifact", label="initial_brief_v1",
        matter="A", visibility="team_internal", status="active",
    ))
    store.graph.add_edge(GraphEdge(src_id="mem:A:alleged_payment_date", dst_id="art:initial_brief", edge_type="depends_on"))
    _ensure_chat_table(store)
    store.append_trace(TraceEvent(
        ts=_now_iso(), event_type="ui_session_seeded", step_id="seed",
        actor_id="nisha", worker_pid=os.getpid(), status="ok",
        outputs={"docs": len(init["documents"]), "scenario": "vaidh-story-1 initial workspace"},
    ))


# ---------- Request Models ----------
class NewSessionReq(BaseModel):
    seed_demo: bool = True
    label: str = "Legal Matter Session"


class AskReq(BaseModel):
    run_id: str
    actor_id: str = "nisha"
    message: str = Field(min_length=2, max_length=4000)
    task_kind: Literal["brief", "investigate"] = "brief"
    orchestration_mode: OrchestrationMode = "adaptive_dag_parallel"
    investigation_mode: InvestigationMode = "adversarial_hypothesis_verify"
    seed_document_ids: list[str] = Field(default_factory=list)
    include_public_research: bool = True
    offered_passage: dict[str, Any] | None = None


class AddDocumentReq(BaseModel):
    run_id: str
    actor_id: str = "nisha"
    document_id: str = Field(min_length=2, max_length=120)
    version: str = Field(min_length=1, max_length=32)
    supersedes: str | None = None
    kind: Literal["court_notice", "court_order", "legal_source", "document", "meeting", "transcript", "client_message", "client_email"] = "document"
    visibility: Visibility = "matter_shared"
    text: str = Field(min_length=2, max_length=20000)
    workflow_strategy: WorkflowStrategy = "adaptive_materiality"


class CreateProposalReq(BaseModel):
    run_id: str
    actor_id: str = "dev"
    intent_id: str = "hearing_reminder"
    action_id: str = Field(min_length=2, max_length=120)
    title: str = Field(min_length=2, max_length=200)
    remind_at: str = "2026-04-19T10:00:00+05:30"
    hearing_at: str | None = "2026-04-20T11:00:00+05:30"
    location: str | None = "Room 2"
    source_document_id: str
    source_version: str
    operation: Literal["create_calendar_reminder", "create_task"] = "create_calendar_reminder"
    owner: str = "nisha"


class ProposalActionReq(BaseModel):
    run_id: str
    actor_id: str
    proposal_id: str
    decision: Literal["approve", "execute", "cancel"]


class DeleteMemoryReq(BaseModel):
    run_id: str
    actor_id: str
    mem_key: str
    reason: str = "user_requested_deletion"


# ---------- Read-Only Meta & Observability Endpoints ----------
@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return _HTML_PATH.read_text(encoding="utf-8")


@app.get("/api/meta")
def get_meta() -> dict[str, Any]:
    cfg = _cfg()
    return {
        "dev_inspector_enabled": cfg.enable_dev_inspector,
        "llm_configured": cfg.is_llm_configured(),
        "provider": cfg.provider or None,
        "model_fast": cfg.model_fast or None,
        "model_deep": cfg.model_deep or None,
        "prompt_default": STATIC_V1.version_id,
    }


@app.get("/api/actors")
def list_actors() -> dict[str, Any]:
    fixture = load_story_fixture()
    return {
        "actors": [
            {
                "actor_id": c["actor_id"], "name": c["name"], "role": c["role"],
                "matter": c["matter"], "allowed_visibility": c["allowed_visibility"],
                "employer": c.get("employer", ""),
                "may_approve": c.get("may_approve_story_sandbox_actions", False),
                "may_execute": c.get("may_execute_approved_story_actions", False),
            }
            for c in fixture["characters"]["characters"]
        ]
    }


@app.get("/api/runs")
def list_runs() -> dict[str, Any]:
    if not RUNS_DIR.exists():
        return {"runs": [], "ui_sessions": []}
    all_runs = sorted([p.parent.name for p in RUNS_DIR.glob("*/state.db")], key=lambda n: (RUNS_DIR / n / "state.db").stat().st_mtime, reverse=True)
    ui_sessions = [r for r in all_runs if r.startswith("ui_session_")]
    return {"runs": all_runs, "ui_sessions": ui_sessions}


@app.get("/api/state")
def get_actor_state(actor_id: str = Query("nisha"), run_id: str | None = Query(None)) -> dict[str, Any]:
    actor = _load_actor(actor_id)
    db = _latest_db(run_id)
    if db is None:
        return {"actor": actor.model_dump(), "run_id": None, "is_ui_session": False, "state": {}, "documents": [], "memories": [], "lessons": [], "proposals": []}
    store = SQLiteStore(db)
    try:
        docs = [
            {
                "document_id": d.document_id, "version": d.version, "matter": d.matter,
                "visibility": d.visibility, "kind": d.kind, "authority_rank": d.authority_rank,
                "supersedes": d.supersedes, "text_sha256": d.text_sha256[:12],
            }
            for d in store.list_documents(actor)
        ]
        mems = [m.model_dump() for m in store.read_memories(actor, include_inactive=False)]
        stale_payloads = {
            r[0]: json.loads(r[1] or "{}")
            for r in store.conn.execute("SELECT node_id, payload_json FROM graph_nodes WHERE node_type='memory'").fetchall()
        }
        inactive_mems = []
        for m in store.read_memories(actor, include_inactive=True):
            if m.status != "active":
                md = m.model_dump()
                gp = stale_payloads.get(f"mem:{m.matter or 'public'}:{m.key}", {})
                md["invalidation_reason"] = gp.get("invalidation_reason")
                md["invalidated_by"] = gp.get("invalidated_by")
                inactive_mems.append(md)
        sup_docs = store.list_superseded_documents(actor)
        lessons = [l.model_dump() for l in store.read_lessons(actor)]
        proposals = _read_proposals_for_actor(store, actor)
        return {
            "actor": actor.model_dump(),
            "run_id": db.parent.name,
            "is_ui_session": db.parent.name.startswith("ui_session_"),
            "state": store.export_state_snapshot(actor),
            "documents": docs,
            "superseded_documents": sup_docs,
            "memories": mems,
            "inactive_memories": inactive_mems,
            "lessons": lessons,
            "proposals": proposals,
        }
    finally:
        store.close()


def _read_proposals_for_actor(store: SQLiteStore, actor: ActorScope) -> list[dict[str, Any]]:
    rows = store.conn.execute(
        "SELECT proposal_id, intent_id, action_id, matter, visibility, owner, priority, action_type, payload_json, source_versions_json, requires_approval, status, rationale, updated_at FROM proposals ORDER BY updated_at DESC"
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        if not can_read(actor, r[3], r[4])[0]:
            continue
        appr = store.conn.execute(
            "SELECT approval_id, status, approver_id FROM approvals WHERE action_id = ? ORDER BY issued_at DESC LIMIT 1",
            (r[2],),
        ).fetchone()
        rcpt = store.conn.execute(
            "SELECT receipt_id, status, worker_pid, executed_by, committed_at FROM action_receipts WHERE action_id = ? LIMIT 1",
            (r[2],),
        ).fetchone()
        out.append({
            "proposal_id": r[0], "intent_id": r[1], "action_id": r[2], "matter": r[3],
            "visibility": r[4], "owner": r[5], "priority": r[6], "action_type": r[7],
            "payload": json.loads(r[8]), "source_versions": json.loads(r[9]),
            "requires_approval": bool(r[10]), "status": r[11], "rationale": r[12], "updated_at": r[13],
            "approval": {"approval_id": appr[0], "status": appr[1], "approver_id": appr[2]} if appr else None,
            "receipt": {"receipt_id": rcpt[0], "status": rcpt[1], "worker_pid": rcpt[2], "executed_by": rcpt[3], "committed_at": rcpt[4]} if rcpt else None,
        })
    return out


@app.get("/api/graph")
def get_actor_graph(actor_id: str = Query("nisha"), run_id: str | None = Query(None)) -> dict[str, Any]:
    actor = _load_actor(actor_id)
    db = _latest_db(run_id)
    if db is None:
        return {"nodes": [], "edges": []}
    store = SQLiteStore(db)
    try:
        return store.graph.export_subgraph_for_actor(actor)
    finally:
        store.close()


@app.get("/api/document")
def read_actor_document(document_id: str, version: str | None = None, actor_id: str = Query("nisha"), run_id: str | None = Query(None)) -> dict[str, Any]:
    actor = _load_actor(actor_id)
    db = _latest_db(run_id)
    if db is None:
        raise HTTPException(status_code=404, detail="No run DB available")
    store = SQLiteStore(db)
    try:
        return store.get_document(actor, document_id, version).model_dump()
    except ACLDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    finally:
        store.close()


@app.get("/api/citation")
def inspect_citation(
    document_id: str,
    source_version: str = "clean_v1",
    start: int | None = None,
    end: int | None = None,
    actor_id: str = Query("nisha"),
    run_id: str | None = Query(None),
) -> dict[str, Any]:
    """Clickable evidence citation inspector — strictly ACL-checked & rejects context_text!"""
    actor = _load_actor(actor_id)
    res = _get_resources()
    # Public court judgment
    if source_version in {"clean_v1", "rag_plain", "rag_metadata"} or document_id.startswith("sc-"):
        ver = source_version if source_version in {"clean_v1", "rag_plain", "rag_metadata"} else "clean_v1"
        try:
            j = res.get_judgment(document_id, ver)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        txt = j["text"]
        s = max(0, start) if start is not None else 0
        e = min(len(txt), end) if end is not None else min(len(txt), 1600)
        lo, hi = max(0, s - 450), min(len(txt), e + 450)
        return {
            "scope": "public_research",
            "document_id": document_id,
            "title": j.get("title", document_id),
            "decision_date": j.get("decision_date"),
            "source_version": ver,
            "source_text_sha256": j["text_sha256"],
            "start": s, "end": e,
            "quote": txt[s:e],
            "surrounding_before": txt[lo:s],
            "surrounding_after": txt[e:hi],
            "is_generated_context": False,
        }

    # Client / matter document in session DB (strict ACL!)
    db = _latest_db(run_id)
    if db is None:
        raise HTTPException(status_code=404, detail="No session DB available")
    store = SQLiteStore(db)
    try:
        doc = store.get_document(actor, document_id, source_version if source_version not in {"clean_v1", ""} else None)
        txt = doc.text
        s = max(0, start) if start is not None else 0
        e = min(len(txt), end) if end is not None else len(txt)
        return {
            "scope": f"matter:{doc.matter} ({doc.visibility})",
            "document_id": doc.document_id,
            "title": f"{doc.document_id}:{doc.version} ({doc.kind})",
            "source_version": doc.version,
            "source_text_sha256": doc.text_sha256,
            "start": s, "end": e,
            "quote": txt[s:e],
            "surrounding_before": txt[max(0, s - 300):s],
            "surrounding_after": txt[e:min(len(txt), e + 300)],
            "is_generated_context": False,
        }
    except ACLDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    finally:
        store.close()


@app.get("/api/workspace/history")
def get_workspace_history(actor_id: str = Query("nisha"), run_id: str | None = Query(None)) -> dict[str, Any]:
    actor = _load_actor(actor_id)
    db = _latest_db(run_id)
    if db is None:
        return {"run_id": None, "messages": []}
    store = SQLiteStore(db)
    try:
        return {"run_id": db.parent.name, "messages": _read_chat_for_actor(store, actor)}
    finally:
        store.close()


@app.get("/api/session/progress")
def get_session_progress(run_id: str = Query(...), actor_id: str = Query("nisha")) -> dict[str, Any]:
    """Return ACTUAL actor-scoped recorded trace metadata (never simulated progress or cross-actor leaks!)."""
    actor = _load_actor(actor_id)
    db = _validate_run_id(run_id)
    store = SQLiteStore(db)
    try:
        rows = store.conn.execute(
            "SELECT seq, ts, event_type, step_id, status, worker_pid, actor_id FROM traces ORDER BY seq DESC LIMIT 40"
        ).fetchall()
        scoped = [
            {"seq": r[0], "ts": r[1], "event_type": r[2], "step_id": r[3], "status": r[4], "worker_pid": r[5], "actor_id": r[6]}
            for r in reversed(rows)
            if r[6] in {actor.actor_id, "system"}
        ][-20:]
        return {"run_id": run_id, "actor_id": actor.actor_id, "steps": scoped}
    finally:
        store.close()


@app.get("/api/capabilities")
def get_capabilities() -> dict[str, Any]:
    return {"capabilities": [c.model_dump() for c in _get_resources().registry.list_capabilities()], "llm_config": _cfg().safe_summary()}


@app.get("/api/results")
def get_results_csv() -> dict[str, Any]:
    csv_path = RESULTS_DIR / "results.csv"
    if not csv_path.exists():
        # Fallback preview to dev_results.csv / day2_batch_a.csv honestly labeled!
        dev_csv = RESULTS_DIR / "dev_results.csv"
        if dev_csv.exists():
            with dev_csv.open(encoding="utf-8", newline="") as f:
                return {"rows": list(csv.DictReader(f)), "message": "Showing preliminary dev_results.csv (master results.csv generated post-freeze)."}
        return {"rows": [], "message": "results.csv not generated yet (post-freeze)."}
    with csv_path.open(encoding="utf-8", newline="") as f:
        return {"rows": list(csv.DictReader(f)), "message": "Master post-freeze results.csv"}


@app.get("/api/dev/trace")
def get_dev_trace(run_id: str | None = Query(None)) -> dict[str, Any]:
    """Privileged dev trace route — server-side gated (`VAIDH_ENABLE_DEV_INSPECTOR=true`)."""
    if not _cfg().enable_dev_inspector:
        raise HTTPException(status_code=404, detail="Dev inspector disabled by server configuration.")
    db = _latest_db(run_id)
    if db is None:
        return {"run_id": None, "trace": [], "acl_audit": [], "approvals": [], "receipts": []}
    store = SQLiteStore(db)
    try:
        approvals = [
            {"approval_id": r[0], "action_id": r[1], "status": r[2], "matter": r[3], "payload_hash": r[4][:12], "sv_hash": r[5][:12]}
            for r in store.conn.execute("SELECT approval_id, action_id, status, matter, payload_hash, source_versions_hash FROM approvals").fetchall()
        ]
        receipts = [
            {"receipt_id": r[0], "action_id": r[1], "status": r[2], "worker_pid": r[3], "executed_by": r[4]}
            for r in store.conn.execute("SELECT receipt_id, action_id, status, worker_pid, executed_by FROM action_receipts").fetchall()
        ]
        return {
            "run_id": db.parent.name, "trace": store.list_traces(),
            "acl_audit": store.list_acl_audit(), "approvals": approvals, "receipts": receipts,
        }
    finally:
        store.close()


# ---------- Interactive Workspace POST Endpoints (Same Core Engine!) ----------
@app.post("/api/workspace/new")
def create_workspace_session(req: NewSessionReq) -> dict[str, Any]:
    rid = f"ui_session_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}"
    rdir = RUNS_DIR / rid
    rdir.mkdir(parents=True, exist_ok=True)
    store = SQLiteStore(rdir / "state.db")
    try:
        store.set_meta("label", req.label)
        if req.seed_demo:
            _seed_demo_workspace(store)
        else:
            _ensure_chat_table(store)
        return {"run_id": rid, "seeded": req.seed_demo}
    finally:
        store.close()


@app.post("/api/workspace/ask")
def workspace_ask(req: AskReq) -> dict[str, Any]:
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id)
    cfg = _cfg()
    res = _get_resources()
    store = SQLiteStore(db)
    llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
    t0 = time.monotonic()
    try:
        # Enforce strict ACL visibility on conversation turns (never leak private turns to Meera/Farah!)
        turn_vis: Visibility = "matter_shared" if actor.actor_id == "meera" else "team_internal"
        all_prior = _read_chat_for_actor(store, actor)
        active_prior = [m for m in all_prior if m.get("status", "active") == "active"][-4:]
        stale_prior_ids = [m["msg_id"] for m in all_prior if m.get("status") == "stale"]
        history_snippet = "\n".join(f"[{m['role']}/{m['actor_id']}] {m['content'][:260]}" for m in active_prior)
        effective_q = f"{req.message}\n\n[Prior active permitted context]\n{history_snippet}" if history_snippet else req.message
        active_doc_versions = {d.document_id: d.version for d in store.list_documents(actor, include_superseded=False)}

        # Track actual trace sequence watermark so we return ONLY real backend events for THIS turn!
        seq_before = store.conn.execute("SELECT IFNULL(MAX(seq), 0) FROM traces").fetchone()[0]
        _append_chat(store, role="user", actor_id=actor.actor_id, matter=actor.matter, visibility=turn_vis, mode=req.task_kind, content=req.message)

        if req.task_kind == "investigate":
            try:
                inv = run_investigation(
                    mode=req.investigation_mode,
                    question=req.message,
                    actor=actor, resources=res, store=store, llm=llm,
                    seed_document_ids=req.seed_document_ids or None,
                    offered_passage=req.offered_passage,
                    max_model_calls=6, run_layer2_verifier=True,
                    allow_download=False, allow_lexical_fallback=False,
                )
            except EmbeddingEncoderUnavailableError as exc:
                raise HTTPException(status_code=503, detail=str(exc))
            # Persist real trace steps for investigation round_trace
            for step in inv.get("round_trace", []):
                store.append_trace(TraceEvent(
                    ts=_now_iso(), event_type=step.get("step", "investigation_step"),
                    step_id=step.get("step", "inv"), actor_id=actor.actor_id,
                    worker_pid=os.getpid(), status="ok", outputs=step,
                ))
            orch = Orchestrator(store=store, resources=res, llm=llm, mode="adaptive_dag_parallel", system_prompt=STATIC_V1.system_prompt)
            out = orch.run(
                goal=effective_q, actor=actor, max_model_calls=8,
                include_public_research=False, investigation_context=inv,
                retrieval_query=req.message,
            )
            citations = [
                {
                    "claim_id": v["claim_id"],
                    "document_id": v["anchor"]["document_id"],
                    "source_version": v["anchor"]["source_version"],
                    "start": v["anchor"]["start"],
                    "end": v["anchor"]["end"],
                    "overall_status": v["overall_status"],
                    "speaker_role": v["l2_speaker_role"],
                    "legal_relevance": v.get("legal_relevance", "unknown"),
                    "precedential_authority": v.get("precedential_authority", "unestablished"),
                    "stance": v["l2_stance"],
                    "rationale": v["l2_rationale"],
                }
                for v in inv["verification_verdicts"]
            ]
            meta = {
                "outcome": out.get("outcome", "abstained"),
                "summary": out.get("summary", ""),
                "facts": out.get("facts", {}),
                "citations": citations,
                "citation_hops": inv.get("citation_hops", []),
                "hypotheses": inv.get("hypotheses", []),
                "clarification_questions": out.get("clarification_questions", []),
                "stopping_reason": inv.get("stopping_reason"),
                "source_versions_used": out.get("source_versions_used", []),
                "memory_keys_used": out.get("memory_keys_used", []),
                "excluded_stale_memory_keys": out.get("excluded_stale_memory_keys", []),
                "stale_prior_turns_excluded": stale_prior_ids,
                "usage": {"model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens, "elapsed_seconds": round(time.monotonic() - t0, 3)},
                "mode_label": f"investigate:{req.investigation_mode}",
            }
        else:
            orch = Orchestrator(store=store, resources=res, llm=llm, mode=req.orchestration_mode, system_prompt=STATIC_V1.system_prompt)
            out = orch.run(
                goal=effective_q, actor=actor, max_model_calls=8,
                include_public_research=req.include_public_research,
                retrieval_query=req.message,
            )
            # Resolve client document citations to their ACTUAL active version (NEVER "clean_v1"!)
            citations = []
            for i, eid in enumerate(out.get("evidence_ids", [])):
                raw_id = str(eid)
                if ":" in raw_id:
                    doc_id, src_ver = raw_id.split(":", 1)
                elif raw_id in active_doc_versions:
                    doc_id, src_ver = raw_id, active_doc_versions[raw_id]
                else:
                    doc_id, src_ver = raw_id, "clean_v1"
                citations.append({
                    "claim_id": f"ev_{i+1}", "document_id": doc_id, "source_version": src_ver,
                    "overall_status": "needs_qualification", "speaker_role": "unknown", "precedential_authority": "unestablished",
                })
            meta = {
                "outcome": out.get("outcome", "abstained"),
                "summary": out.get("summary", ""),
                "facts": out.get("facts", {}),
                "citations": citations,
                "clarification_questions": out.get("clarification_questions", []),
                "units_invoked": out.get("units_invoked", []),
                "source_versions_used": out.get("source_versions_used", []),
                "memory_keys_used": out.get("memory_keys_used", []),
                "excluded_stale_memory_keys": out.get("excluded_stale_memory_keys", []),
                "stale_prior_turns_excluded": stale_prior_ids,
                "usage": {"model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens, "elapsed_seconds": round(time.monotonic() - t0, 3)},
                "mode_label": f"brief:{req.orchestration_mode}",
            }

        # Actual backend execution steps logged during this turn ONLY
        turn_steps = [
            {"seq": r[0], "ts": r[1], "event_type": r[2], "step_id": r[3], "status": r[4], "worker_pid": r[5]}
            for r in store.conn.execute(
                "SELECT seq, ts, event_type, step_id, status, worker_pid FROM traces WHERE seq > ? ORDER BY seq",
                (seq_before,),
            ).fetchall()
        ]
        meta["execution_steps"] = turn_steps
        answer_vis = strictest_visibility([turn_vis, "matter_shared"])
        msg_id = _append_chat(
            store, role="assistant", actor_id=actor.actor_id, matter=actor.matter,
            visibility=answer_vis, mode=meta["mode_label"],
            content=str(meta.get("summary") or "(no summary returned)"), meta=meta,
        )
        _link_answer_provenance(
            store, msg_id=msg_id, matter=actor.matter, visibility=answer_vis,
            source_versions_used=meta.get("source_versions_used", []),
            memory_keys_used=meta.get("memory_keys_used", []),
        )
        return {"msg_id": msg_id, "run_id": req.run_id, "answer": meta}
    finally:
        store.close()


@app.post("/api/workspace/add_document")
def workspace_add_document(req: AddDocumentReq) -> dict[str, Any]:
    """Server-validated document addition/supersession (never trusts client authority/matter!)."""
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id)
    store = SQLiteStore(db)
    try:
        # 1. Enforce actor write permission & matter scope server-side
        ok_w, reason_w = can_execute_write(actor, actor.matter)
        if not ok_w:
            store.log_acl(actor.actor_id, "add_document", f"{req.document_id}:{req.version}", "blocked", reason_w)
            raise HTTPException(status_code=403, detail=f"Write denied: {reason_w}")
        if req.visibility not in actor.allowed_visibility:
            store.log_acl(actor.actor_id, "add_document_visibility", f"{req.document_id}:{req.version}", "blocked", req.visibility)
            raise HTTPException(status_code=403, detail=f"Actor cannot create document with visibility={req.visibility}")

        # 2. Prevent overwriting existing immutable (document_id, version)
        exists = store.conn.execute(
            "SELECT 1 FROM documents WHERE document_id=? AND version=?", (req.document_id, req.version)
        ).fetchone()
        if exists:
            raise HTTPException(status_code=409, detail=f"Document version already exists (immutable): {req.document_id}:{req.version}")

        # 3. Validate `supersedes` target exists in the SAME matter
        if req.supersedes:
            old_row = store.conn.execute(
                "SELECT matter FROM documents WHERE document_id=? AND version=?", (req.document_id, req.supersedes)
            ).fetchone()
            if not old_row:
                raise HTTPException(status_code=400, detail=f"supersedes target not found: {req.document_id}:{req.supersedes}")
            if old_row[0] != actor.matter:
                raise HTTPException(status_code=403, detail="Cannot supersede document from another matter.")

        # 4. Derive `authority_rank` strictly SERVER-SIDE & prevent user-upload authority escalation!
        claimed_high = req.kind in {"court_notice", "court_order", "legal_source"}
        authority_verified = bool(actor.may_approve) if claimed_high else True
        effective_auth = _SERVER_AUTHORITY_BY_KIND.get(req.kind, 2)
        if claimed_high and not actor.may_approve:
            # Non-approver uploads CANNOT self-escalate to verified court orders!
            effective_auth = min(effective_auth, 2)
        dr = DocumentRecord(
            document_id=req.document_id, version=req.version,
            matter=actor.matter, org=actor.org, visibility=req.visibility,
            kind=req.kind, source_version=req.version, text=req.text,
            supersedes=req.supersedes,
            authority_rank=effective_auth,
            metadata={
                "uploaded_by": actor.actor_id,
                "claimed_kind": req.kind,
                "authority_verified": authority_verified,
            },
        )
        info = store.add_document(dr)
        # Invalidate any active approvals/proposals linked to the superseded version!
        if req.supersedes:
            for (aid, sv_json) in store.conn.execute("SELECT approval_id, source_versions_json FROM approvals WHERE status='active'").fetchall():
                svs = json.loads(sv_json or "[]")
                if any(sv.get("document_id") == req.document_id and sv.get("version") == req.supersedes for sv in svs):
                    store.conn.execute("UPDATE approvals SET status='invalidated' WHERE approval_id=?", (aid,))
            for (pid, sv_json) in store.conn.execute("SELECT proposal_id, source_versions_json FROM proposals WHERE status IN ('pending','approved')").fetchall():
                svs = json.loads(sv_json or "[]")
                if any(sv.get("document_id") == req.document_id and sv.get("version") == req.supersedes for sv in svs):
                    store.conn.execute("UPDATE proposals SET status='stale', updated_at=? WHERE proposal_id=?", (_now_iso(), pid))

        win = evaluate_observation_window(
            strategy=req.workflow_strategy, store=store, actor=actor,
            window_id=f"ui_doc_{req.document_id}_{req.version}", new_docs=[dr],
        )
        # Persist emitted review proposals so the reviewer actually sees them in Tab 0!
        persisted_proposals: list[dict[str, Any]] = []
        for idx, pe in enumerate(win.get("proposals_emitted", [])):
            if pe.get("action_type") in {"propose_revise", "propose_create"}:
                pid = f"prop-wf-{uuid.uuid4().hex[:6]}"
                aid = f"review-{req.document_id}-{req.version}" + (f"-{idx+1}" if idx > 0 else "")
                prop = ActionProposal(
                    proposal_id=pid,
                    intent_id="review_superseded_impact" if dr.supersedes else "review_new_source",
                    action_id=aid,
                    matter=dr.matter or actor.matter,
                    visibility=strictest_visibility([dr.visibility, "team_internal"]),
                    owner=actor.actor_id,
                    priority=pe.get("priority", "high"),
                    action_type=pe["action_type"],
                    payload={
                        "operation": "create_task",
                        "matter": dr.matter or actor.matter,
                        "title": f"Review downstream impact of {dr.document_id}:{dr.version}",
                        "owner": actor.actor_id,
                        "reason": pe.get("reason", ""),
                    },
                    source_versions=[{"document_id": dr.document_id, "version": dr.version}],
                    requires_approval=bool(pe.get("requires_approval", True)),
                    status="pending",
                    rationale=f"Materiality workflow ({req.workflow_strategy}): {pe.get('reason', '')}",
                )
                store.upsert_proposal(prop)
                persisted_proposals.append(prop.model_dump())

        store.append_trace(TraceEvent(
            ts=_now_iso(), event_type="ui_document_added", step_id=f"{req.document_id}:{req.version}",
            actor_id=actor.actor_id, worker_pid=os.getpid(), status="ok",
            outputs={"info": info, "window": win, "persisted_proposals": len(persisted_proposals), "server_authority_rank": dr.authority_rank},
        ))
        return {"added": dr.model_dump(exclude={"text"}), "info": info, "observation_window": win, "persisted_proposals": persisted_proposals}
    finally:
        store.close()


@app.post("/api/workspace/proposal/create")
def workspace_create_proposal(req: CreateProposalReq) -> dict[str, Any]:
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id)
    store = SQLiteStore(db)
    try:
        ok_w, reason_w = can_execute_write(actor, actor.matter)
        if not ok_w:
            raise HTTPException(status_code=403, detail=f"Cannot create proposal: {reason_w}")
        # Validate referenced source document exists & is readable
        store.get_document(actor, req.source_document_id, req.source_version)
        pid = f"prop-{uuid.uuid4().hex[:8]}"
        payload = {
            "operation": req.operation, "matter": actor.matter,
            "title": req.title, "owner": req.owner,
            "remind_at": req.remind_at, "hearing_at": req.hearing_at, "location": req.location,
        }
        prop = ActionProposal(
            proposal_id=pid, intent_id=req.intent_id, action_id=req.action_id,
            matter=actor.matter, visibility="team_internal", owner=req.owner,
            priority="high", action_type=req.operation, payload=payload,
            source_versions=[{"document_id": req.source_document_id, "version": req.source_version}],
            requires_approval=True, status="pending",
            rationale=f"Proposed by {actor.name} grounded in {req.source_document_id}:{req.source_version}",
        )
        store.upsert_proposal(prop)
        store.append_trace(TraceEvent(
            ts=_now_iso(), event_type="proposal_created", step_id=pid,
            actor_id=actor.actor_id, worker_pid=os.getpid(), status="pending",
            outputs={"action_id": req.action_id, "source_versions": prop.source_versions},
        ))
        return {"proposal": prop.model_dump()}
    except ACLDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    finally:
        store.close()


@app.post("/api/workspace/proposal/decide")
def workspace_proposal_decide(req: ProposalActionReq) -> dict[str, Any]:
    """Separated Approve / Execute / Cancel controls preserving atomic BEGIN IMMEDIATE checks."""
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id)
    store = SQLiteStore(db)
    try:
        row = store.conn.execute(
            "SELECT proposal_id, intent_id, action_id, matter, visibility, payload_json, source_versions_json, status FROM proposals WHERE proposal_id=?",
            (req.proposal_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Proposal not found: {req.proposal_id}")
        pid, intent_id, action_id, matter, vis, pjson, svjson, status = row
        if matter not in actor.allowed_matters:
            raise HTTPException(status_code=403, detail="Cross-matter proposal access denied")
        payload = json.loads(pjson)
        svs = json.loads(svjson)

        if req.decision == "cancel":
            ok_w, reason_w = can_execute_write(actor, matter)
            if not ok_w:
                raise HTTPException(status_code=403, detail=f"Cancel denied: {reason_w}")
            store.conn.execute("UPDATE proposals SET status='cancelled', updated_at=? WHERE proposal_id=?", (_now_iso(), pid))
            store.conn.execute("UPDATE approvals SET status='revoked' WHERE action_id=? AND status='active'", (action_id,))
            store.append_trace(TraceEvent(ts=_now_iso(), event_type="proposal_cancelled", step_id=pid, actor_id=actor.actor_id, worker_pid=os.getpid(), status="cancelled"))
            return {"proposal_id": pid, "status": "cancelled"}

        if req.decision == "approve":
            if not actor.may_approve:
                store.log_acl(actor.actor_id, "approve_proposal", pid, "blocked", "actor_cannot_approve")
                raise HTTPException(status_code=403, detail=f"{actor.name} does not have approval authority (Nisha only for Matter A).")
            aid = f"AP-UI-{uuid.uuid4().hex[:6].upper()}"
            appr = ApprovalRecord(
                approval_id=aid, approver_id=actor.actor_id, intent_id=intent_id,
                action_id=action_id, matter=matter, payload=payload, source_versions=svs,
            )
            store.add_approval(appr)
            store.conn.execute("UPDATE proposals SET status='approved', updated_at=? WHERE proposal_id=?", (_now_iso(), pid))
            store.append_trace(TraceEvent(ts=_now_iso(), event_type="proposal_approved", step_id=aid, actor_id=actor.actor_id, worker_pid=os.getpid(), status="approved", outputs={"proposal_id": pid, "payload_hash": appr.payload_hash[:12]}))
            return {"proposal_id": pid, "status": "approved", "approval_id": aid}

        # req.decision == "execute"
        arow = store.conn.execute(
            "SELECT approval_id FROM approvals WHERE action_id=? AND status IN ('active','consumed','invalidated') ORDER BY issued_at DESC LIMIT 1",
            (action_id,),
        ).fetchone()
        approval_id = arow[0] if arow else None
        try:
            receipt = store.execute_approved_action_atomic(
                actor=actor, action_id=action_id, intent_id=intent_id, matter=matter,
                payload=payload, source_versions=svs, approval_id=approval_id,
            )
            store.conn.execute("UPDATE proposals SET status='executed', updated_at=? WHERE proposal_id=?", (_now_iso(), pid))
            store.append_trace(TraceEvent(ts=_now_iso(), event_type="proposal_executed", step_id=action_id, actor_id=actor.actor_id, worker_pid=os.getpid(), status=receipt.status, outputs=receipt.model_dump()))
            return {"proposal_id": pid, "status": "executed", "receipt": receipt.model_dump()}
        except StaleApprovalError as exc:
            store.conn.execute("UPDATE proposals SET status='stale', updated_at=? WHERE proposal_id=?", (_now_iso(), pid))
            store.append_trace(TraceEvent(ts=_now_iso(), event_type="proposal_blocked_stale", step_id=action_id, actor_id=actor.actor_id, worker_pid=os.getpid(), status="invalidated", outputs={"error": str(exc)}))
            return {"proposal_id": pid, "status": "invalidated", "error": str(exc)}
        except IdempotencyConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except ACLDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
    finally:
        store.close()


@app.post("/api/workspace/memory/delete")
def workspace_delete_memory(req: DeleteMemoryReq) -> dict[str, Any]:
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id)
    ok_w, reason_w = can_execute_write(actor, actor.matter)
    if not ok_w:
        raise HTTPException(status_code=403, detail=f"Memory delete denied: {reason_w}")
    store = SQLiteStore(db)
    try:
        res = store.delete_memory(req.mem_key, actor.matter, reason=req.reason)
        store.append_trace(TraceEvent(ts=_now_iso(), event_type="memory_deleted_tombstone", step_id=req.mem_key, actor_id=actor.actor_id, worker_pid=os.getpid(), status="deleted", outputs=res))
        return res
    finally:
        store.close()
