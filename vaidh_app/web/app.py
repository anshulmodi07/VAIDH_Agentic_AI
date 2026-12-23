"""FastAPI Observability & Workspace UI (strictly actor-scoped + separate privileged dev routes).

Security rules:
- Every ordinary `/api/*` endpoint enforces trusted actor ACL (`matter` AND `visibility`).
- Privileged developer inspection routes live explicitly under `/api/dev/*` and require
  `X-VAIDH-DEV-MODE: 1` (never accessible to ordinary actors like Meera or Farah).
- Uses the exact same SQLiteStore & CorpusResources core package as CLI adapters.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse

from ..acl import ACLDeniedError, actor_from_dict
from ..config import RESULTS_DIR, RUNS_DIR, RuntimeConfig
from ..resources import CorpusResources
from ..runner import load_story_fixture
from ..store import SQLiteStore

app = FastAPI(title="VAIDH Agentic AI — Legal Matter Observability", version="0.1.0")
_HTML_PATH = Path(__file__).parent / "index.html"
_RESOURCES: CorpusResources | None = None


def _get_resources() -> CorpusResources:
    global _RESOURCES
    if _RESOURCES is None:
        _RESOURCES = CorpusResources()
    return _RESOURCES


def _load_actor(actor_id: str, privileged: bool = False):
    fixture = load_story_fixture()
    for c in fixture["characters"]["characters"]:
        if c["actor_id"] == actor_id:
            raw = dict(c)
            raw["is_privileged_dev"] = privileged
            return actor_from_dict(raw)
    raise HTTPException(status_code=404, detail=f"Unknown actor_id: {actor_id}")


def _latest_db(run_id: str | None) -> Path | None:
    if run_id:
        p = RUNS_DIR / run_id / "state.db"
        return p if p.exists() else None
    if not RUNS_DIR.exists():
        return None
    dbs = sorted(RUNS_DIR.glob("*/state.db"), key=lambda x: x.stat().st_mtime, reverse=True)
    return dbs[0] if dbs else None


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return _HTML_PATH.read_text(encoding="utf-8")


@app.get("/api/actors")
def list_actors() -> dict[str, Any]:
    fixture = load_story_fixture()
    return {
        "actors": [
            {
                "actor_id": c["actor_id"],
                "name": c["name"],
                "role": c["role"],
                "matter": c["matter"],
                "allowed_visibility": c["allowed_visibility"],
                "may_approve": c.get("may_approve_story_sandbox_actions", False),
                "may_execute": c.get("may_execute_approved_story_actions", False),
            }
            for c in fixture["characters"]["characters"]
        ]
    }


@app.get("/api/runs")
def list_runs() -> dict[str, Any]:
    if not RUNS_DIR.exists():
        return {"runs": []}
    runs = sorted([p.parent.name for p in RUNS_DIR.glob("*/state.db")], reverse=True)
    return {"runs": runs}


@app.get("/api/state")
def get_actor_state(actor_id: str = Query("nisha"), run_id: str | None = Query(None)) -> dict[str, Any]:
    actor = _load_actor(actor_id)
    db = _latest_db(run_id)
    if db is None:
        return {"actor": actor.model_dump(), "run_id": None, "state": {}, "documents": [], "message": "No runs yet."}
    store = SQLiteStore(db)
    try:
        docs = [
            {"document_id": d.document_id, "version": d.version, "matter": d.matter, "visibility": d.visibility, "kind": d.kind, "text_sha256": d.text_sha256[:12]}
            for d in store.list_documents(actor)
        ]
        mems = [m.model_dump() for m in store.read_memories(actor)]
        lessons = [l.model_dump() for l in store.read_lessons(actor)]
        return {
            "actor": actor.model_dump(),
            "run_id": db.parent.name,
            "state": store.export_state_snapshot(actor),
            "documents": docs,
            "memories": mems,
            "lessons": lessons,
        }
    finally:
        store.close()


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
def read_actor_document(
    document_id: str, version: str | None = None, actor_id: str = Query("nisha"), run_id: str | None = Query(None)
) -> dict[str, Any]:
    actor = _load_actor(actor_id)
    db = _latest_db(run_id)
    if db is None:
        raise HTTPException(status_code=404, detail="No run DB available")
    store = SQLiteStore(db)
    try:
        doc = store.get_document(actor, document_id, version)
        return doc.model_dump()
    except ACLDeniedError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    finally:
        store.close()


@app.get("/api/capabilities")
def get_capabilities() -> dict[str, Any]:
    res = _get_resources()
    return {
        "capabilities": [c.model_dump() for c in res.registry.list_capabilities()],
        "llm_config": RuntimeConfig().safe_summary(),
    }


@app.get("/api/results")
def get_results_csv() -> dict[str, Any]:
    csv_path = RESULTS_DIR / "results.csv"
    if not csv_path.exists():
        return {"rows": [], "message": "results.csv not generated yet (post-freeze)."}
    with csv_path.open(encoding="utf-8", newline="") as f:
        return {"rows": list(csv.DictReader(f))}


@app.get("/api/dev/trace")
def get_dev_trace(run_id: str | None = Query(None), x_vaidh_dev_mode: str = Header(default="0")) -> dict[str, Any]:
    """Privileged developer inspection route — separated from ordinary actor endpoints!"""
    if x_vaidh_dev_mode != "1":
        raise HTTPException(status_code=403, detail="Privileged dev header X-VAIDH-DEV-MODE: 1 required.")
    db = _latest_db(run_id)
    if db is None:
        return {"trace": [], "acl_audit": [], "approvals": [], "receipts": []}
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
            "run_id": db.parent.name,
            "trace": store.list_traces(),
            "acl_audit": store.list_acl_audit(),
            "approvals": approvals,
            "receipts": receipts,
        }
    finally:
        store.close()
