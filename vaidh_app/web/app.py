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
import dataclasses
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

from ..acl import ACLDeniedError, actor_from_dict, can_execute_write, can_read, detect_prompt_injection, is_external_client_actor, strictest_visibility
from ..config import DATA_DIR, RESULTS_DIR, RUNS_DIR, RuntimeConfig
from ..extractor import ingest_document_facts_and_detect_contradictions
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
    ClientVisibility,
    DocumentRecord,
    GraphEdge,
    GraphNode,
    MemoryRecord,
    TraceEvent,
    VISIBILITY_RANK,
    Visibility,
)
from ..store import (
    IdempotencyConflictError,
    InvalidProposalTransitionError,
    SQLiteStore,
    SimulatedTimeoutError,
    StaleApprovalError,
    UnsupportedOperationError,
)
from ..workflows import WorkflowStrategy, evaluate_observation_window
from .portal_helpers import (
    build_document_diff,
    classify_lab_run,
    ensure_ws_tables,
    extract_uploaded_document_text_with_meta,
    format_proposal_effect_preview,
    is_custom_workspace,
    is_interactive_run,
    list_lab_datasets,
    load_actor_for_run,
    load_actors_for_run,
    read_lab_dataset,
    slugify,
)

app = FastAPI(title="VAIDH Legal AI — Generalized Portal & Evaluation Lab", version="0.3.0")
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


def _load_actor(actor_id: str, run_id: str | None = None) -> ActorScope:
    return load_actor_for_run(actor_id, run_id, runs_dir=RUNS_DIR)


def _validate_run_id(run_id: str) -> Path:
    if not run_id or "/" in run_id or "\\" in run_id or ".." in run_id:
        raise HTTPException(status_code=400, detail="Invalid run_id")
    p = RUNS_DIR / run_id / "state.db"
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return p


def _require_ui_session(run_id: str) -> Path:
    """Protect historical CLI/experiment/Lab runs strictly from interactive mutation (403)."""
    if not is_interactive_run(run_id):
        raise HTTPException(
            status_code=403,
            detail="Read-only Research/Lab run. Create or select a custom workspace (ws_*) or demo session (ui_session_*) to make changes.",
        )
    return _validate_run_id(run_id)


def _latest_db(run_id: str | None) -> Path | None:
    if run_id:
        p = RUNS_DIR / run_id / "state.db"
        return p if p.exists() else None
    if not RUNS_DIR.exists():
        return None
    ui_dbs = sorted(
        [*RUNS_DIR.glob("ws_*/state.db"), *RUNS_DIR.glob("ui_session_*/state.db")],
        key=lambda x: x.stat().st_mtime, reverse=True,
    )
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
class CreateMatterReq(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=1000)
    client_name: str = Field(min_length=1, max_length=120)
    opposing_party: str = Field(default="Unspecified", max_length=120)
    lead_lawyer_name: str = Field(default="Lead Counsel", max_length=120)
    tags: list[str] = Field(default_factory=list)


def _require_dev_inspector() -> None:
    """S7: Gate ALL Research/Eval Lab & raw trace endpoints strictly behind server-side dev flag."""
    if not _cfg().enable_dev_inspector:
        raise HTTPException(status_code=404, detail="Research/Evaluation Lab endpoint disabled by server configuration.")


class AddParticipantReq(BaseModel):
    run_id: str
    requester_actor_id: str
    actor_id: str = Field(min_length=2, max_length=48)
    name: str = Field(min_length=2, max_length=120)
    role: str = Field(min_length=2, max_length=80)
    allowed_visibility: list[ClientVisibility] = Field(default_factory=lambda: ["matter_shared"])
    may_approve: bool = False
    may_execute: bool = False


class UploadDocumentReq(BaseModel):
    run_id: str
    actor_id: str
    filename: str = Field(min_length=1, max_length=160)
    content_base64: str = Field(min_length=4)
    document_id: str = Field(min_length=2, max_length=120)
    version: str = Field(min_length=1, max_length=32)
    supersedes: str | None = None
    kind: Literal["court_notice", "court_order", "legal_source", "document", "meeting", "transcript", "client_message", "client_email"] = "document"
    visibility: ClientVisibility = "matter_shared"
    workflow_strategy: WorkflowStrategy = "adaptive_materiality"
    use_llm_extractor: bool = False


class NewSessionReq(BaseModel):
    seed_demo: bool = True
    label: str = "Legal Matter Session"


class AskReq(BaseModel):
    run_id: str
    actor_id: str
    message: str = Field(min_length=2, max_length=4000)
    task_kind: Literal["brief", "investigate"] = "brief"
    orchestration_mode: OrchestrationMode = "adaptive_dag_parallel"
    investigation_mode: InvestigationMode = "adversarial_hypothesis_verify"
    seed_document_ids: list[str] = Field(default_factory=list)
    include_public_research: bool = True
    offered_passage: dict[str, Any] | None = None


class AddDocumentReq(BaseModel):
    run_id: str
    actor_id: str
    document_id: str = Field(min_length=2, max_length=120)
    version: str = Field(min_length=1, max_length=32)
    supersedes: str | None = None
    kind: Literal["court_notice", "court_order", "legal_source", "document", "meeting", "transcript", "client_message", "client_email"] = "document"
    visibility: ClientVisibility = "matter_shared"
    text: str = Field(min_length=2, max_length=20000)
    workflow_strategy: WorkflowStrategy = "adaptive_materiality"


class CreateProposalReq(BaseModel):
    """P1 fix: zero assignment-specific defaults (dates, rooms, owners, intents) in generic schema!"""
    run_id: str
    actor_id: str
    intent_id: str = "scheduled_action"
    action_id: str = Field(min_length=2, max_length=120)
    title: str = Field(min_length=2, max_length=200)
    remind_at: str | None = None
    hearing_at: str | None = None
    due: str | None = None
    location: str | None = None
    recipient: str | None = None
    body: str | None = None
    source_document_id: str
    source_version: str
    operation: Literal["create_calendar_reminder", "create_task", "send_message"] = "create_task"
    owner: str | None = None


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
def list_actors(run_id: str | None = Query(None)) -> dict[str, Any]:
    return {"actors": load_actors_for_run(run_id, runs_dir=RUNS_DIR)}


@app.get("/api/runs")
def list_runs() -> dict[str, Any]:
    if not RUNS_DIR.exists():
        return {"runs": [], "ui_sessions": [], "workspaces": [], "lab_runs": []}
    all_runs = sorted([p.parent.name for p in RUNS_DIR.glob("*/state.db")], key=lambda n: (RUNS_DIR / n / "state.db").stat().st_mtime, reverse=True)
    workspaces = [r for r in all_runs if r.startswith("ws_")]
    ui_sessions = [r for r in all_runs if r.startswith("ui_session_")]
    lab_runs = [r for r in all_runs if not r.startswith("ws_") and not r.startswith("ui_session_")]
    return {"runs": all_runs, "workspaces": workspaces, "ui_sessions": ui_sessions, "lab_runs": lab_runs}


@app.get("/api/matters/list")
def list_custom_matters() -> dict[str, Any]:
    """List ONLY user-created custom Legal Workspaces (`ws_*`), never demo or lab runs."""
    if not RUNS_DIR.exists():
        return {"workspaces": []}
    out: list[dict[str, Any]] = []
    for db in sorted(RUNS_DIR.glob("ws_*/state.db"), key=lambda p: p.stat().st_mtime, reverse=True):
        st = SQLiteStore(db)
        try:
            ensure_ws_tables(st)
            m = st.conn.execute("SELECT matter_id, name, description, client_name, opposing_party, tags_json, created_at FROM ws_matters LIMIT 1").fetchone()
            p_cnt = st.conn.execute("SELECT COUNT(*) FROM ws_participants").fetchone()[0]
            d_cnt = st.conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            if m:
                out.append({
                    "run_id": db.parent.name, "matter_id": m[0], "name": m[1], "description": m[2],
                    "client_name": m[3], "opposing_party": m[4], "tags": json.loads(m[5] or "[]"),
                    "created_at": m[6], "participant_count": p_cnt, "document_count": d_cnt,
                })
        finally:
            st.close()
    return {"workspaces": out}


@app.post("/api/matters/create")
def create_custom_matter(req: CreateMatterReq) -> dict[str, Any]:
    """Create a brand-new isolated Legal Workspace (`ws_*`) with zero hardcoded story fixtures."""
    slug = slugify(req.name, fallback="matter")
    matter_id = f"M-{slug[:12].upper()}-{uuid.uuid4().hex[:4].upper()}"
    rid = f"ws_{slug}_{uuid.uuid4().hex[:6]}"
    rdir = RUNS_DIR / rid
    rdir.mkdir(parents=True, exist_ok=True)
    lead_id = slugify(req.lead_lawyer_name, fallback="lead")
    store = SQLiteStore(rdir / "state.db")
    try:
        ensure_ws_tables(store)
        _ensure_chat_table(store)
        store.set_meta("workspace_kind", "custom_matter")
        store.set_meta("workspace_org", f"ORG-{matter_id}")
        store.set_meta("matter_id", matter_id)
        store.set_meta("label", req.name)
        store.conn.execute(
            "INSERT INTO ws_matters (matter_id, name, description, client_name, opposing_party, tags_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (matter_id, req.name, req.description, req.client_name, req.opposing_party, json.dumps(req.tags), _now_iso()),
        )
        store.conn.execute(
            "INSERT INTO ws_participants (actor_id, name, role, matter, allowed_matters_json, allowed_visibility_json, may_approve, may_execute, created_at) VALUES (?, ?, ?, ?, ?, ?, 1, 1, ?)",
            (lead_id, req.lead_lawyer_name, "Lead Counsel", matter_id, json.dumps([matter_id]), json.dumps(["matter_shared", "team_internal", "lawyer_private"]), _now_iso()),
        )
        store.append_trace(TraceEvent(
            ts=_now_iso(), event_type="custom_matter_created", step_id=matter_id,
            actor_id="system", worker_pid=os.getpid(), status="ok",
            outputs={"name": req.name, "client": req.client_name, "lead_actor_id": lead_id},
        ))
        return {"run_id": rid, "matter_id": matter_id, "lead_actor_id": lead_id, "name": req.name}
    finally:
        store.close()


@app.post("/api/matters/participants")
def add_custom_participant(req: AddParticipantReq) -> dict[str, Any]:
    if not is_custom_workspace(req.run_id):
        raise HTTPException(status_code=403, detail="Participants can only be added to custom ws_* workspaces.")
    db = _validate_run_id(req.run_id)
    requester = _load_actor(req.requester_actor_id, req.run_id)
    if not requester.may_approve:
        raise HTTPException(status_code=403, detail="Only a workspace approver/lead counsel can add participants.")
    store = SQLiteStore(db)
    try:
        ensure_ws_tables(store)
        matter_id = str(store.get_meta("matter_id", requester.matter))
        aid = slugify(req.actor_id, fallback="user")
        if store.conn.execute("SELECT 1 FROM ws_participants WHERE actor_id=?", (aid,)).fetchone():
            raise HTTPException(status_code=409, detail=f"Participant '{aid}' already exists.")
        store.conn.execute(
            "INSERT INTO ws_participants (actor_id, name, role, matter, allowed_matters_json, allowed_visibility_json, may_approve, may_execute, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (aid, req.name, req.role, matter_id, json.dumps([matter_id]), json.dumps(req.allowed_visibility), int(req.may_approve), int(req.may_execute), _now_iso()),
        )
        store.append_trace(TraceEvent(
            ts=_now_iso(), event_type="participant_added", step_id=aid,
            actor_id=requester.actor_id, worker_pid=os.getpid(), status="ok",
            outputs={"name": req.name, "role": req.role, "visibility": req.allowed_visibility},
        ))
        return {"actor_id": aid, "matter_id": matter_id, "name": req.name, "role": req.role}
    finally:
        store.close()


@app.get("/api/document/history")
def get_document_history(document_id: str, actor_id: str = Query("nisha"), run_id: str = Query(...)) -> dict[str, Any]:
    """ACL-filtered version lineage & unified diff for any document."""
    actor = _load_actor(actor_id, run_id)
    db = _validate_run_id(run_id)
    store = SQLiteStore(db)
    try:
        rows = store.conn.execute(
            "SELECT version, matter, visibility, kind, supersedes, authority_rank, text, text_sha256, metadata_json, added_at FROM documents WHERE document_id=? ORDER BY added_at, rowid",
            (document_id,),
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=404, detail=f"Document not found: {document_id}")
        statuses = {
            r[0]: r[1]
            for r in store.conn.execute("SELECT node_id, status FROM graph_nodes WHERE node_id LIKE ?", (f"doc:{document_id}:%",)).fetchall()
        }
        versions: list[dict[str, Any]] = []
        prev_txt = ""
        prev_ver = ""
        for r in rows:
            ok, reason = can_read(actor, r[1], r[2])
            if not ok:
                store.log_acl(actor.actor_id, "document_history", f"{document_id}:{r[0]}", "blocked", reason)
                continue
            meta = json.loads(r[8] or "{}")
            diff_txt = build_document_diff(prev_txt, r[6], prev_ver, r[0]) if prev_ver else ""
            versions.append({
                "version": r[0], "matter": r[1], "visibility": r[2], "kind": r[3],
                "supersedes": r[4], "authority_rank": r[5],
                "authority_verified": meta.get("authority_verified", True),
                "uploaded_by": meta.get("uploaded_by", "system"),
                "status": statuses.get(f"doc:{document_id}:{r[0]}", "active"),
                "text_sha256": r[7][:16], "added_at": r[9],
                "text_preview": r[6][:800], "diff_from_previous": diff_txt,
            })
            prev_txt, prev_ver = r[6], r[0]
        if not versions:
            raise HTTPException(status_code=403, detail="No versions of this document are accessible to this actor.")
        return {"document_id": document_id, "versions": versions}
    finally:
        store.close()


@app.get("/api/lab/runs")
def lab_list_runs(
    task: str = Query(""),
    strategy: str = Query(""),
    case_id: str = Query(""),
    stage: str = Query(""),
    status: str = Query(""),
) -> dict[str, Any]:
    """Read-only Research & Evaluation Lab run browser — strictly server-side dev-gated (S7)."""
    _require_dev_inspector()
    if not RUNS_DIR.exists():
        return {"runs": [], "total": 0}
    items = []
    for p in sorted(RUNS_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not p.is_dir() or p.name.startswith("ws_"):
            continue
        info = classify_lab_run(p)
        if task and task.lower() not in info["task"].lower():
            continue
        if strategy and strategy.lower() != info["strategy"].lower():
            continue
        if case_id and case_id.lower() not in info["case_id"].lower():
            continue
        if stage and stage.lower() != info["stage"].lower():
            continue
        if status and status.lower() != info["status"].lower():
            continue
        items.append(info)
    return {"runs": items, "total": len(items)}


@app.get("/api/lab/datasets")
def lab_list_datasets() -> dict[str, Any]:
    _require_dev_inspector()
    return {"datasets": list_lab_datasets(RESULTS_DIR)}


@app.get("/api/lab/dataset/{name}")
def lab_get_dataset(name: str) -> dict[str, Any]:
    _require_dev_inspector()
    return read_lab_dataset(name, RESULTS_DIR)


@app.get("/api/state")
def get_actor_state(actor_id: str = Query("nisha"), run_id: str | None = Query(None)) -> dict[str, Any]:
    actor = _load_actor(actor_id, run_id)
    db = _latest_db(run_id)
    if db is None:
        return {"actor": actor.model_dump(), "run_id": None, "is_ui_session": False, "is_custom_workspace": False, "state": {}, "documents": [], "memories": [], "inactive_memories": [], "superseded_documents": [], "lessons": [], "proposals": []}
    store = SQLiteStore(db)
    try:
        docs = [
            {
                "document_id": d.document_id, "version": d.version, "matter": d.matter,
                "visibility": d.visibility, "kind": d.kind, "authority_rank": d.authority_rank,
                "authority_verified": d.metadata.get("authority_verified", True),
                "uploaded_by": d.metadata.get("uploaded_by", "system"),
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
            "is_ui_session": is_interactive_run(db.parent.name),
            "is_custom_workspace": is_custom_workspace(db.parent.name),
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
        payload_d = json.loads(r[8])
        out.append({
            "proposal_id": r[0], "intent_id": r[1], "action_id": r[2], "matter": r[3],
            "visibility": r[4], "owner": r[5], "priority": r[6], "action_type": r[7],
            "payload": payload_d, "source_versions": json.loads(r[9]),
            "requires_approval": bool(r[10]), "status": r[11], "rationale": r[12], "updated_at": r[13],
            "effect_preview": format_proposal_effect_preview(r[7], payload_d),
            "approval": {"approval_id": appr[0], "status": appr[1], "approver_id": appr[2]} if appr else None,
            "receipt": {"receipt_id": rcpt[0], "status": rcpt[1], "worker_pid": rcpt[2], "executed_by": rcpt[3], "committed_at": rcpt[4]} if rcpt else None,
        })
    return out


@app.get("/api/graph")
def get_actor_graph(actor_id: str = Query("nisha"), run_id: str | None = Query(None)) -> dict[str, Any]:
    actor = _load_actor(actor_id, run_id)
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
    actor = _load_actor(actor_id, run_id)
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
    actor = _load_actor(actor_id, run_id)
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
    actor = _load_actor(actor_id, run_id)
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
    actor = _load_actor(actor_id, run_id)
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
    _require_dev_inspector()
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


def _compact_grounding_report(out_d: dict[str, Any]) -> dict[str, Any] | None:
    gr = out_d.get("grounding_report")
    if not isinstance(gr, dict):
        return None
    return {
        "grounded": bool(gr.get("grounded", True)),
        "flags": list(gr.get("flags") or []),
        "removed_fact_values": list(gr.get("removed_fact_values") or []),
        "stale_or_wrong_fact_keys": list(gr.get("stale_or_wrong_fact_keys") or []),
        "summary_adjusted": bool(gr.get("summary_adjusted", False)),
        "removed_summary_sentences_count": int(gr.get("removed_summary_sentences_count", 0) or 0),
    }


@app.post("/api/workspace/ask")
def workspace_ask(req: AskReq) -> dict[str, Any]:
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id, req.run_id)
    base_cfg = _cfg()
    # Interactive UI turns ONLY: cap 429 wait at 15s and allow explicitly logged T1_fast -> T2_deep spillover.
    # Controlled CLI benchmarks keep `llm_allow_tier_spillover=False`.
    spillover_active = bool(base_cfg.model_fast and base_cfg.model_deep and base_cfg.model_fast != base_cfg.model_deep)
    cfg = dataclasses.replace(
        base_cfg,
        llm_max_429_wait_seconds=min(base_cfg.llm_max_429_wait_seconds, 15.0),
        llm_allow_tier_spillover=spillover_active,
    )
    res = _get_resources()
    store = SQLiteStore(db)
    llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
    t0 = time.monotonic()
    try:
        # P2 fix: derive turn visibility from effective permissions — NEVER literal actor name!
        turn_vis: Visibility = "matter_shared" if is_external_client_actor(actor) else "team_internal"
        all_prior = _read_chat_for_actor(store, actor)
        active_prior = [m for m in all_prior if m.get("status", "active") == "active"][-4:]
        stale_prior_ids = [m["msg_id"] for m in all_prior if m.get("status") == "stale"]
        prior_vis_list = [m["visibility"] for m in active_prior]
        history_snippet = "\n".join(f"[{m['role']}/{m['actor_id']}] {m['content'][:260]}" for m in active_prior)
        effective_q = f"{req.message}\n\n[Prior active permitted context]\n{history_snippet}" if history_snippet else req.message
        active_docs_list = store.list_documents(actor, include_superseded=False)
        active_doc_versions = {d.document_id: d.version for d in active_docs_list}
        doc_vis_map = {(d.document_id, d.version): d.visibility for d in active_docs_list}
        mem_vis_map = {m.key: m.visibility for m in store.read_memories(actor, include_inactive=False)}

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
                "outcome_reason": out.get("outcome_reason"),
                "investigation_outcome": out.get("investigation_outcome") or inv.get("investigation_outcome"),
                "summary": out.get("summary", ""),
                "facts": out.get("facts", {}),
                "grounding_report": _compact_grounding_report(out),
                "citations": citations,
                "citation_hops": inv.get("citation_hops", []),
                "hypotheses": inv.get("hypotheses", []),
                "clarification_questions": out.get("clarification_questions", []),
                "stopping_reason": inv.get("stopping_reason"),
                "source_versions_used": out.get("source_versions_used", []),
                "memory_keys_used": out.get("memory_keys_used", []),
                "excluded_stale_memory_keys": out.get("excluded_stale_memory_keys", []),
                "stale_prior_turns_excluded": stale_prior_ids,
                "usage": {"model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens, "elapsed_seconds": round(time.monotonic() - t0, 3), "tier_spillover_enabled": spillover_active},
                "mode_label": f"investigate:{req.investigation_mode}",
            }
        else:
            orch = Orchestrator(store=store, resources=res, llm=llm, mode=req.orchestration_mode, system_prompt=STATIC_V1.system_prompt)
            out = orch.run(
                goal=effective_q, actor=actor, max_model_calls=8,
                include_public_research=req.include_public_research,
                retrieval_query=req.message,
            )
            # I4 fix: Deterministic Layer-1 citation integrity check on ordinary briefs (0 LLM calls)!
            from ..verifier import EvidenceVerifier
            from ..schemas import SourceAnchor
            ev_ver = EvidenceVerifier(resources=res, store=store, llm=None)
            doc_sha_map = {(d.document_id, d.version): d.text_sha256 for d in active_docs_list}
            citations = []
            from ..output_provenance import (
                ALLOWED_REJECTION_CATEGORIES,
                REJECTED_UNRECOGNIZED_OR_UNAUTH,
                REJECTION_CATEGORY_DESCRIPTIONS,
            )
            rejected_ids: list[str] = []
            rejection_reasons: dict[str, list[str]] = {}
            cited_active_set = {str(e).split(":", 1)[0] for e in (out.get("evidence_ids") or [])}
            for pre_rej in (out.get("rejected_evidence_ids") or []):
                rs = str(pre_rej or "").strip()
                if rs in ALLOWED_REJECTION_CATEGORIES:
                    cat = rs
                    desc = REJECTION_CATEGORY_DESCRIPTIONS[cat]
                elif rs in active_doc_versions and rs not in cited_active_set:
                    cat = rs
                    desc = "active_source_explicitly_refuted_or_inapplicable"
                else:
                    cat = REJECTED_UNRECOGNIZED_OR_UNAUTH
                    desc = REJECTION_CATEGORY_DESCRIPTIONS[cat]
                if cat not in rejected_ids:
                    rejected_ids.append(cat)
                rejection_reasons.setdefault(cat, [desc])
            for i, eid in enumerate(out.get("evidence_ids", [])):
                raw_id = str(eid)
                if ":" in raw_id:
                    doc_id, src_ver = raw_id.split(":", 1)
                elif raw_id in active_doc_versions:
                    doc_id, src_ver = raw_id, active_doc_versions[raw_id]
                else:
                    doc_id, src_ver = raw_id, "clean_v1"
                sha = doc_sha_map.get((doc_id, src_ver), "")
                if not sha and src_ver == "clean_v1":
                    try:
                        sha = res.get_judgment(doc_id, "clean_v1")["text_sha256"]
                    except Exception:
                        sha = ""
                l1_ok, l1_reasons, _ = ev_ver.verify_layer1(
                    SourceAnchor(document_id=doc_id, source_version=src_ver, source_text_sha256=sha), actor
                ) if sha else (False, ["source_not_found_or_inaccessible"], "")
                if not l1_ok:
                    if REJECTED_UNRECOGNIZED_OR_UNAUTH not in rejected_ids:
                        rejected_ids.append(REJECTED_UNRECOGNIZED_OR_UNAUTH)
                    rejection_reasons.setdefault(REJECTED_UNRECOGNIZED_OR_UNAUTH, [REJECTION_CATEGORY_DESCRIPTIONS[REJECTED_UNRECOGNIZED_OR_UNAUTH]])
                citations.append({
                    "claim_id": f"ev_{i+1}", "document_id": doc_id, "source_version": src_ver,
                    "l1_passed": l1_ok,
                    "overall_status": "l1_verified" if l1_ok else "integrity_failure",
                    "rejection_reasons": l1_reasons,
                    "speaker_role": "unknown", "precedential_authority": "unestablished",
                })
            meta = {
                "outcome": out.get("outcome", "abstained"),
                "outcome_reason": out.get("outcome_reason"),
                "summary": out.get("summary", ""),
                "facts": out.get("facts", {}),
                "grounding_report": _compact_grounding_report(out),
                "citations": citations,
                "rejected_evidence_ids": list(dict.fromkeys(rejected_ids)),
                "rejection_reasons": rejection_reasons,
                "clarification_questions": out.get("clarification_questions", []),
                "units_invoked": out.get("units_invoked", []),
                "source_versions_used": out.get("source_versions_used", []),
                "memory_keys_used": out.get("memory_keys_used", []),
                "excluded_stale_memory_keys": out.get("excluded_stale_memory_keys", []),
                "stale_prior_turns_excluded": stale_prior_ids,
                "usage": {"model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens, "elapsed_seconds": round(time.monotonic() - t0, 3), "tier_spillover_enabled": spillover_active},
                "mode_label": f"brief:{req.orchestration_mode}",
            }

        # Actual backend execution steps logged during this turn ONLY (actor-scoped!)
        turn_steps = [
            {"seq": r[0], "ts": r[1], "event_type": r[2], "step_id": r[3], "status": r[4], "worker_pid": r[5]}
            for r in store.conn.execute(
                "SELECT seq, ts, event_type, step_id, status, worker_pid FROM traces WHERE seq > ? AND actor_id IN (?, 'system') ORDER BY seq",
                (seq_before, actor.actor_id),
            ).fetchall()
        ]
        meta["execution_steps"] = turn_steps
        # S1 fix: inherit STRICTEST visibility across ALL contributing docs, memories, historical inputs, lessons & prior turns!
        contrib_vis: list[Visibility | str] = [turn_vis, *prior_vis_list]
        for sv in meta.get("source_versions_used", []):
            dv = doc_vis_map.get((sv.get("document_id", ""), sv.get("version", "")))
            contrib_vis.append(dv if dv else "lawyer_private")
        for mk in meta.get("memory_keys_used", []):
            mv = mem_vis_map.get(mk)
            contrib_vis.append(mv if mv else "lawyer_private")
        for lv in out.get("lesson_visibilities_used", []):
            contrib_vis.append(lv if lv else "lawyer_private")
        for ov in out.get("observed_visibilities_used", []):
            contrib_vis.append(ov if ov else "lawyer_private")
        answer_vis = strictest_visibility(contrib_vis)
        meta["visibility"] = answer_vis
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


def _ingest_document_shared(
    store: SQLiteStore,
    actor: ActorScope,
    *,
    document_id: str,
    version: str,
    supersedes: str | None,
    kind: str,
    visibility: Visibility,
    text: str,
    workflow_strategy: WorkflowStrategy,
    extra_meta: dict[str, Any] | None = None,
    use_llm_extractor: bool = False,
) -> dict[str, Any]:
    ok_w, reason_w = can_execute_write(actor, actor.matter)
    if not ok_w:
        store.log_acl(actor.actor_id, "add_document", f"{document_id}:{version}", "blocked", reason_w)
        raise HTTPException(status_code=403, detail=f"Write denied: {reason_w}")
    if visibility == "public_research":
        raise HTTPException(status_code=403, detail="Client documents cannot be classified as public_research.")
    if visibility not in actor.allowed_visibility:
        store.log_acl(actor.actor_id, "add_document_visibility", f"{document_id}:{version}", "blocked", visibility)
        raise HTTPException(status_code=403, detail=f"Actor cannot create document with visibility={visibility}")
    if store.conn.execute("SELECT 1 FROM documents WHERE document_id=? AND version=?", (document_id, version)).fetchone():
        raise HTTPException(status_code=409, detail=f"Document version already exists (immutable): {document_id}:{version}")
    if supersedes:
        # S6 fix: check superseded source through actor-scoped read path & prevent visibility downgrade!
        try:
            old_doc = store.get_document(actor, document_id, supersedes)
        except KeyError:
            raise HTTPException(status_code=400, detail=f"supersedes target not found: {document_id}:{supersedes}")
        except ACLDeniedError as exc:
            raise HTTPException(status_code=403, detail=f"Cannot supersede inaccessible document: {exc}")
        if old_doc.matter != actor.matter:
            raise HTTPException(status_code=403, detail="Cannot supersede document from another matter.")
        if VISIBILITY_RANK[visibility] < VISIBILITY_RANK[old_doc.visibility]:
            raise HTTPException(status_code=403, detail=f"Visibility downgrade denied ({old_doc.visibility} -> {visibility}).")

    claimed_high = kind in {"court_notice", "court_order", "legal_source"}
    authority_verified = bool(actor.may_approve) if claimed_high else True
    effective_auth = _SERVER_AUTHORITY_BY_KIND.get(kind, 2)
    if claimed_high and not actor.may_approve:
        effective_auth = min(effective_auth, 2)
    meta = {"uploaded_by": actor.actor_id, "claimed_kind": kind, "authority_verified": authority_verified, **(extra_meta or {})}
    dr = DocumentRecord(
        document_id=document_id, version=version, matter=actor.matter, org=actor.org,
        visibility=visibility, kind=kind, source_version=version, text=text,
        supersedes=supersedes, authority_rank=effective_auth, metadata=meta,
    )
    try:
        info = store.add_document(dr, actor=actor)
    except ACLDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if supersedes:
        for (aid, sv_json) in store.conn.execute("SELECT approval_id, source_versions_json FROM approvals WHERE status='active'").fetchall():
            if any(sv.get("document_id") == document_id and sv.get("version") == supersedes for sv in json.loads(sv_json or "[]")):
                store.conn.execute("UPDATE approvals SET status='invalidated' WHERE approval_id=?", (aid,))
        for (pid, sv_json) in store.conn.execute("SELECT proposal_id, source_versions_json FROM proposals WHERE status IN ('pending','approved')").fetchall():
            if any(sv.get("document_id") == document_id and sv.get("version") == supersedes for sv in json.loads(sv_json or "[]")):
                store.conn.execute("UPDATE proposals SET status='stale', updated_at=? WHERE proposal_id=?", (_now_iso(), pid))

    # Automatic structured fact extraction & semantic contradiction detection!
    llm_opt = MeteredLLMClient(_cfg(), use_cache=False, usage_sink=store, budget_cap=1) if use_llm_extractor else None
    extraction = ingest_document_facts_and_detect_contradictions(store, actor, dr, llm=llm_opt, use_llm=use_llm_extractor)

    win = evaluate_observation_window(
        strategy=workflow_strategy, store=store, actor=actor,
        window_id=f"ui_doc_{document_id}_{version}", new_docs=[dr],
    )
    persisted_proposals: list[dict[str, Any]] = []
    # Also propose human review if semantic contradictions were found even without `supersedes`!
    pending_emits = list(win.get("proposals_emitted", []))
    if extraction["contradictions"] and not any(pe.get("action_type") == "propose_revise" for pe in pending_emits):
        pending_emits.append({
            "action_type": "propose_revise", "priority": "high", "requires_approval": True,
            "reason": f"semantic_contradictions={len(extraction['contradictions'])} ({', '.join(c['key'] for c in extraction['contradictions'][:3])})",
        })
    for idx, pe in enumerate(pending_emits):
        if pe.get("action_type") in {"propose_revise", "propose_create", "propose_cancel", "propose_reschedule"}:
            pid = f"prop-wf-{uuid.uuid4().hex[:6]}"
            aid = f"review-{document_id}-{version}" + (f"-{idx+1}" if idx > 0 else "")
            prop = ActionProposal(
                proposal_id=pid,
                intent_id="review_contradiction" if extraction["contradictions"] else ("review_superseded_impact" if dr.supersedes else "review_new_source"),
                action_id=aid, matter=dr.matter or actor.matter,
                visibility=strictest_visibility([dr.visibility, "team_internal"]),
                owner=actor.actor_id, priority=pe.get("priority", "high"),
                action_type=pe["action_type"],
                payload={"operation": "create_task", "matter": dr.matter or actor.matter, "title": f"Review downstream impact of {dr.document_id}:{dr.version}", "owner": actor.actor_id, "reason": pe.get("reason", "")},
                source_versions=[{"document_id": dr.document_id, "version": dr.version}],
                requires_approval=bool(pe.get("requires_approval", True)), status="pending",
                rationale=f"Materiality workflow ({workflow_strategy}): {pe.get('reason', '')}",
            )
            store.upsert_proposal(prop)
            persisted_proposals.append(prop.model_dump())

    store.append_trace(TraceEvent(
        ts=_now_iso(), event_type="ui_document_added", step_id=f"{document_id}:{version}",
        actor_id=actor.actor_id, worker_pid=os.getpid(), status="ok",
        outputs={"info": info, "extraction_count": extraction["extracted_count"], "contradictions": len(extraction["contradictions"]), "window": win, "persisted_proposals": len(persisted_proposals), "server_authority_rank": dr.authority_rank},
    ))
    return {"added": dr.model_dump(exclude={"text"}), "info": info, "extraction": extraction, "observation_window": win, "persisted_proposals": persisted_proposals}


@app.post("/api/workspace/add_document")
def workspace_add_document(req: AddDocumentReq) -> dict[str, Any]:
    """Server-validated document addition/supersession + auto fact extraction + contradiction check."""
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id, req.run_id)
    store = SQLiteStore(db)
    try:
        return _ingest_document_shared(
            store, actor, document_id=req.document_id, version=req.version,
            supersedes=req.supersedes, kind=req.kind, visibility=req.visibility,
            text=req.text, workflow_strategy=req.workflow_strategy,
        )
    finally:
        store.close()


@app.post("/api/workspace/upload")
def workspace_upload_document(req: UploadDocumentReq) -> dict[str, Any]:
    """Upload PDF/TXT/MD (base64, max 5 MB) into an interactive workspace with full ACL & extraction."""
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id, req.run_id)
    safe_name, text, size_bytes, ingestion_meta = extract_uploaded_document_text_with_meta(req.filename, req.content_base64)
    store = SQLiteStore(db)
    try:
        res_ing = _ingest_document_shared(
            store, actor, document_id=req.document_id, version=req.version,
            supersedes=req.supersedes, kind=req.kind, visibility=req.visibility,
            text=text, workflow_strategy=req.workflow_strategy,
            extra_meta={"uploaded_filename": safe_name, "uploaded_bytes": size_bytes, "ingestion_meta": ingestion_meta},
            use_llm_extractor=req.use_llm_extractor,
        )
        res_ing["ingestion_meta"] = ingestion_meta
        return res_ing
    finally:
        store.close()


@app.post("/api/workspace/proposal/create")
def workspace_create_proposal(req: CreateProposalReq) -> dict[str, Any]:
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id, req.run_id)
    store = SQLiteStore(db)
    try:
        ok_w, reason_w = can_execute_write(actor, actor.matter)
        if not ok_w:
            raise HTTPException(status_code=403, detail=f"Cannot create proposal: {reason_w}")
        # Validate referenced source document exists & is readable, and inherit its strictest visibility!
        src_doc = store.get_document(actor, req.source_document_id, req.source_version)
        prop_vis = strictest_visibility([src_doc.visibility, "team_internal"])
        pid = f"prop-{uuid.uuid4().hex[:8]}"
        owner = req.owner or actor.actor_id
        payload = {
            "operation": req.operation, "matter": actor.matter,
            "title": req.title, "owner": owner,
            "remind_at": req.remind_at, "hearing_at": req.hearing_at, "location": req.location,
        }
        prop = ActionProposal(
            proposal_id=pid, intent_id=req.intent_id, action_id=req.action_id,
            matter=actor.matter, visibility=prop_vis, owner=owner,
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
    """S4 fix: Atomic proposal visibility, explicit transition table & receipt-backed execution."""
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id, req.run_id)
    store = SQLiteStore(db)
    try:
        if req.decision in {"approve", "cancel"}:
            try:
                res = store.decide_proposal_atomic(proposal_id=req.proposal_id, actor=actor, decision=req.decision)
            except KeyError as exc:
                raise HTTPException(status_code=404, detail=str(exc))
            except ACLDeniedError as exc:
                store.log_acl(actor.actor_id, f"{req.decision}_proposal", req.proposal_id, "blocked", exc.reason)
                raise HTTPException(status_code=403, detail=str(exc))
            except InvalidProposalTransitionError as exc:
                raise HTTPException(status_code=409, detail=str(exc))
            store.append_trace(TraceEvent(ts=_now_iso(), event_type=f"proposal_{res['status']}", step_id=req.proposal_id, actor_id=actor.actor_id, worker_pid=os.getpid(), status=res["status"], outputs=res))
            return res

        # req.decision == "execute"
        row = store.conn.execute(
            "SELECT proposal_id, intent_id, action_id, matter, visibility, payload_json, source_versions_json, status FROM proposals WHERE proposal_id=?",
            (req.proposal_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Proposal not found: {req.proposal_id}")
        pid, intent_id, action_id, matter, vis, pjson, svjson, status = row
        ok_pr, reason_pr = can_read(actor, matter, vis)
        if not ok_pr:
            raise HTTPException(status_code=403, detail=f"Proposal access denied: {reason_pr}")
        payload = json.loads(pjson)
        svs = json.loads(svjson)
        arow = store.conn.execute(
            "SELECT approval_id FROM approvals WHERE action_id=? AND status IN ('active','consumed','invalidated') ORDER BY issued_at DESC LIMIT 1",
            (action_id,),
        ).fetchone()
        approval_id = arow[0] if arow else None
        try:
            receipt = store.execute_approved_action_atomic(
                actor=actor, action_id=action_id, intent_id=intent_id, matter=matter,
                payload=payload, source_versions=svs, approval_id=approval_id,
                proposal_id=pid,
            )
            store.append_trace(TraceEvent(ts=_now_iso(), event_type="proposal_executed", step_id=action_id, actor_id=actor.actor_id, worker_pid=os.getpid(), status=receipt.status, outputs=receipt.model_dump()))
            return {"proposal_id": pid, "status": "executed", "receipt": receipt.model_dump()}
        except StaleApprovalError as exc:
            store.append_trace(TraceEvent(ts=_now_iso(), event_type="proposal_blocked_stale", step_id=action_id, actor_id=actor.actor_id, worker_pid=os.getpid(), status="invalidated", outputs={"error": str(exc)}))
            return {"proposal_id": pid, "status": "invalidated", "error": str(exc)}
        except (IdempotencyConflictError, InvalidProposalTransitionError) as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except UnsupportedOperationError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except ACLDeniedError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
    finally:
        store.close()


@app.post("/api/workspace/memory/delete")
def workspace_delete_memory(req: DeleteMemoryReq) -> dict[str, Any]:
    """S3 fix: actor-scoped delete INSIDE BEGIN IMMEDIATE (cannot delete hidden private memories!)."""
    db = _require_ui_session(req.run_id)
    actor = _load_actor(req.actor_id, req.run_id)
    store = SQLiteStore(db)
    try:
        try:
            res = store.delete_memory(req.mem_key, actor.matter, reason=req.reason, actor=actor)
        except ACLDeniedError as exc:
            store.log_acl(actor.actor_id, "delete_memory", req.mem_key, "blocked", exc.reason)
            raise HTTPException(status_code=403, detail=f"Memory delete denied: {exc.reason}")
        store.append_trace(TraceEvent(ts=_now_iso(), event_type="memory_deleted_tombstone", step_id=req.mem_key, actor_id=actor.actor_id, worker_pid=os.getpid(), status="deleted", outputs=res))
        return res
    finally:
        store.close()
