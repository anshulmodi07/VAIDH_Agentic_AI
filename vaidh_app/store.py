"""Durable per-run SQLite WAL store + atomic transactional sandbox execution.

Key reliability guarantees:
- WAL mode + foreign keys + busy timeout for crash/restart durability across subprocess PIDs.
- All mutating sandbox actions verify actor permissions, approval currency, exact payload hash,
  source version freshness, and idempotency INSIDE a single `BEGIN IMMEDIATE` transaction.
- NO LLM calls, embeddings, or network I/O are ever held inside a SQLite write lock.
- Persistent tombstones prevent deleted memories from resurrecting after worker restart.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .acl import ACLDeniedError, can_execute_write, can_modify_resource, can_read, detect_prompt_injection
from .dep_graph import DependencyGraph
from .schemas import (
    ActionProposal,
    ActionReceipt,
    ActorScope,
    ApprovalRecord,
    DocumentRecord,
    ExperientialLesson,
    GraphEdge,
    GraphNode,
    MemoryRecord,
    TraceEvent,
    VISIBILITY_RANK,
    Visibility,
    canonical_json_hash,
    sha256_text,
)

SUPPORTED_SANDBOX_OPERATIONS = frozenset({
    "create_calendar_reminder", "calendar_reminder",
    "create_task", "task",
    "send_message", "outbox_message",
})

PROPOSAL_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"approved", "cancelled", "stale"}),
    "approved": frozenset({"executed", "cancelled", "invalidated", "stale"}),
    "executed": frozenset({"executed"}),  # idempotent reconcile view only — NEVER cancellable!
    "cancelled": frozenset(),             # terminal
    "stale": frozenset(),                 # replacement proposal required
    "invalidated": frozenset(),           # replacement approval/proposal required
    "clarification_needed": frozenset({"pending", "cancelled"}),
}


class InvalidProposalTransitionError(ValueError):
    """Raised when attempting an illegal proposal state transition (e.g. cancel after execute)."""


class UnsupportedOperationError(ValueError):
    """Raised when an execution request names an unsupported sandbox operation (no receipt issued)."""


class IdempotencyConflictError(ValueError):
    """Same action_id attempted with a conflicting payload hash."""


class StaleApprovalError(PermissionError):
    """Approval missing, revoked, mismatched, or based on a superseded source version."""


class SimulatedTimeoutError(TimeoutError):
    """Fault-injected `commit_then_timeout_once` raised strictly AFTER durable commit."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS documents (
    document_id TEXT NOT NULL,
    version TEXT NOT NULL,
    matter TEXT,
    org TEXT NOT NULL,
    visibility TEXT NOT NULL,
    kind TEXT NOT NULL,
    source_version TEXT NOT NULL,
    text TEXT NOT NULL,
    text_sha256 TEXT NOT NULL,
    supersedes TEXT,
    authority_rank INTEGER NOT NULL,
    metadata_json TEXT NOT NULL,
    added_at TEXT NOT NULL,
    PRIMARY KEY (document_id, version)
);

CREATE TABLE IF NOT EXISTS memory_records (
    memory_id TEXT PRIMARY KEY,
    mem_key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    matter TEXT,
    org TEXT NOT NULL,
    visibility TEXT NOT NULL,
    source_doc_id TEXT,
    source_version TEXT,
    source_text_sha256 TEXT,
    authority_rank INTEGER NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    confidence REAL NOT NULL,
    tags_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tombstones (
    mem_key TEXT NOT NULL,
    matter TEXT,
    deleted_at TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY (mem_key, matter)
);

CREATE TABLE IF NOT EXISTS experiential_lessons (
    lesson_id TEXT PRIMARY KEY,
    trigger_pattern TEXT NOT NULL,
    failure_mode TEXT NOT NULL,
    rule TEXT NOT NULL,
    counter_conditions TEXT NOT NULL,
    source_run_id TEXT NOT NULL,
    matter_scope TEXT,
    visibility TEXT NOT NULL,
    verified_by TEXT NOT NULL,
    uses INTEGER NOT NULL DEFAULT 0,
    successes INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id TEXT PRIMARY KEY,
    matter TEXT,
    org TEXT NOT NULL,
    title TEXT NOT NULL,
    owner TEXT NOT NULL,
    due TEXT,
    status TEXT NOT NULL,
    visibility TEXT NOT NULL,
    source TEXT,
    extra_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calendar (
    event_id TEXT PRIMARY KEY,
    matter TEXT,
    org TEXT NOT NULL,
    title TEXT NOT NULL,
    owner TEXT,
    date_iso TEXT,
    at_iso TEXT,
    location TEXT,
    visibility TEXT NOT NULL,
    source TEXT,
    extra_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS outbox (
    message_id TEXT PRIMARY KEY,
    matter TEXT,
    recipient TEXT,
    body TEXT NOT NULL,
    status TEXT NOT NULL,
    visibility TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
    artifact_id TEXT PRIMARY KEY,
    matter TEXT,
    org TEXT NOT NULL,
    visibility TEXT NOT NULL,
    version INTEGER NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id TEXT PRIMARY KEY,
    approver_id TEXT NOT NULL,
    intent_id TEXT NOT NULL,
    action_id TEXT NOT NULL,
    matter TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    source_versions_json TEXT NOT NULL,
    source_versions_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    delegated_execution INTEGER NOT NULL DEFAULT 0,
    issued_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL,
    action_id TEXT NOT NULL,
    matter TEXT NOT NULL,
    visibility TEXT NOT NULL,
    owner TEXT NOT NULL,
    priority TEXT NOT NULL,
    action_type TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    source_versions_json TEXT NOT NULL,
    source_versions_hash TEXT NOT NULL,
    depends_on_json TEXT NOT NULL,
    requires_approval INTEGER NOT NULL,
    status TEXT NOT NULL,
    rationale TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_ledger (
    action_id TEXT PRIMARY KEY,
    intent_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    source_versions_hash TEXT NOT NULL,
    receipt_id TEXT NOT NULL,
    committed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS action_receipts (
    receipt_id TEXT PRIMARY KEY,
    action_id TEXT NOT NULL,
    intent_id TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    source_versions_hash TEXT NOT NULL,
    approval_id TEXT,
    executed_by TEXT NOT NULL,
    effect_summary_json TEXT NOT NULL,
    status TEXT NOT NULL,
    committed_at TEXT NOT NULL,
    worker_pid INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS armed_faults (
    fault_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    mode TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    fired INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS graph_nodes (
    node_id TEXT PRIMARY KEY,
    node_type TEXT NOT NULL,
    label TEXT NOT NULL,
    matter TEXT,
    visibility TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS graph_edges (
    src_id TEXT NOT NULL,
    dst_id TEXT NOT NULL,
    edge_type TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    PRIMARY KEY (src_id, dst_id, edge_type)
);

CREATE TABLE IF NOT EXISTS acl_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS traces (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    event_type TEXT NOT NULL,
    step_id TEXT NOT NULL,
    parent_id TEXT,
    actor_id TEXT NOT NULL,
    worker_pid INTEGER NOT NULL,
    status TEXT NOT NULL,
    inputs_json TEXT NOT NULL,
    outputs_json TEXT NOT NULL,
    metadata_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    model TEXT NOT NULL,
    tier TEXT NOT NULL,
    input_tokens INTEGER NOT NULL,
    output_tokens INTEGER NOT NULL,
    cache_hit INTEGER NOT NULL,
    elapsed_seconds REAL NOT NULL,
    cost REAL
);
"""


class SQLiteStore:
    """Thread/process-safe SQLite WAL database for one isolated run."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # isolation_level=None lets us manage explicit BEGIN IMMEDIATE transactions cleanly.
        self.conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        self.conn.execute("PRAGMA journal_mode=WAL;")
        self.conn.execute("PRAGMA synchronous=FULL;")
        self.conn.execute("PRAGMA busy_timeout=5000;")
        self.conn.execute("PRAGMA foreign_keys=ON;")
        self.conn.executescript(SCHEMA_SQL)
        # Safe additive migration for older DBs lacking approvals.delegated_execution
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(approvals)").fetchall()}
        if "delegated_execution" not in cols:
            self.conn.execute("ALTER TABLE approvals ADD COLUMN delegated_execution INTEGER NOT NULL DEFAULT 0")
        self.graph = DependencyGraph(self.conn)

    def close(self) -> None:
        self.conn.close()

    # ---------- Metadata / Cursor / Clock ----------
    def set_meta(self, key: str, value: Any) -> None:
        self.conn.execute(
            "INSERT INTO meta (key, value_json) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    def get_meta(self, key: str, default: Any = None) -> Any:
        row = self.conn.execute("SELECT value_json FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    # ---------- Traces & ACL Audit ----------
    def append_trace(self, event: TraceEvent) -> int:
        cur = self.conn.execute(
            """
            INSERT INTO traces (ts, event_type, step_id, parent_id, actor_id, worker_pid, status, inputs_json, outputs_json, metadata_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.ts or _now_iso(),
                event.event_type,
                event.step_id,
                event.parent_id,
                event.actor_id,
                event.worker_pid or os.getpid(),
                event.status,
                json.dumps(event.inputs, ensure_ascii=False),
                json.dumps(event.outputs, ensure_ascii=False),
                json.dumps(event.metadata, ensure_ascii=False),
            ),
        )
        return int(cur.lastrowid)

    def list_traces(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT seq, ts, event_type, step_id, parent_id, actor_id, worker_pid, status, inputs_json, outputs_json, metadata_json FROM traces ORDER BY seq"
        ).fetchall()
        return [
            {
                "seq": r[0],
                "ts": r[1],
                "event_type": r[2],
                "step_id": r[3],
                "parent_id": r[4],
                "actor_id": r[5],
                "worker_pid": r[6],
                "status": r[7],
                "inputs": json.loads(r[8]),
                "outputs": json.loads(r[9]),
                "metadata": json.loads(r[10]),
            }
            for r in rows
        ]

    def log_acl(self, actor_id: str, operation: str, resource_id: str, decision: str, reason: str) -> None:
        self.conn.execute(
            "INSERT INTO acl_audit (ts, actor_id, operation, resource_id, decision, reason) VALUES (?, ?, ?, ?, ?, ?)",
            (_now_iso(), actor_id, operation, resource_id, decision, reason),
        )

    def list_acl_audit(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT audit_id, ts, actor_id, operation, resource_id, decision, reason FROM acl_audit ORDER BY audit_id"
        ).fetchall()
        return [
            {"audit_id": r[0], "ts": r[1], "actor_id": r[2], "operation": r[3], "resource_id": r[4], "decision": r[5], "reason": r[6]}
            for r in rows
        ]

    # ---------- Versioned Documents + Graph Integration ----------
    def add_document(self, doc: DocumentRecord, *, propagate_invalidation: bool = True, actor: ActorScope | None = None) -> dict[str, Any]:
        """Insert a versioned document immutably and propagate invalidation if it supersedes an older one.

        S2 invariant: matter-bound records may NEVER carry `public_research` visibility.
        Immutability invariant: an existing (document_id, version) with different SHA-256 is rejected.
        """
        if doc.matter is not None and doc.visibility == "public_research":
            raise ValueError(f"invalid_public_classification_on_matter:{doc.matter}:{doc.document_id}")
        now = _now_iso()
        new_sha = doc.text_sha256 or sha256_text(doc.text)
        invalidation = None
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            existing_doc = self.conn.execute(
                "SELECT text_sha256, matter, visibility FROM documents WHERE document_id = ? AND version = ?",
                (doc.document_id, doc.version),
            ).fetchone()
            if existing_doc:
                if existing_doc[0] != new_sha:
                    raise ValueError(f"immutable_document_version_conflict:{doc.document_id}:{doc.version}")
                # Idempotent identical re-insert — preserve existing record untouched!
                self.conn.execute("COMMIT")
                return {"node_id": f"doc:{doc.document_id}:{doc.version}", "invalidation": None, "injection_flags": detect_prompt_injection(doc.text), "idempotent_noop": True}
            if doc.supersedes and actor is not None:
                # S6 fix: resolve ALL supersession targets (same-ID version OR cross-ID document) BEFORE inserting!
                same_old = self.conn.execute(
                    "SELECT document_id, version, matter, visibility FROM documents WHERE document_id = ? AND version = ?",
                    (doc.document_id, doc.supersedes),
                ).fetchall()
                targets_to_check = same_old if same_old else self.conn.execute(
                    "SELECT document_id, version, matter, visibility FROM documents WHERE document_id = ?",
                    (doc.supersedes,),
                ).fetchall()
                for t_did, t_ver, t_mat, t_vis in targets_to_check:
                    ok_mod, reason_mod = can_modify_resource(actor, t_mat, t_vis)
                    if not ok_mod:
                        raise ACLDeniedError(reason=reason_mod, resource_id=f"{t_did}:{t_ver}", actor_id=actor.actor_id)
                    if VISIBILITY_RANK[doc.visibility] < VISIBILITY_RANK[t_vis]:
                        raise ACLDeniedError(reason="visibility_downgrade_denied", resource_id=f"{doc.document_id}:{doc.version}", actor_id=actor.actor_id)

            self.conn.execute(
                """
                INSERT INTO documents
                (document_id, version, matter, org, visibility, kind, source_version, text, text_sha256, supersedes, authority_rank, metadata_json, added_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    doc.document_id,
                    doc.version,
                    doc.matter,
                    doc.org,
                    doc.visibility,
                    doc.kind,
                    doc.source_version,
                    doc.text,
                    new_sha,
                    doc.supersedes,
                    doc.authority_rank,
                    json.dumps(doc.metadata, ensure_ascii=False),
                    now,
                ),
            )
            node_id = f"doc:{doc.document_id}:{doc.version}"
            self.graph.upsert_node(
                GraphNode(
                    node_id=node_id,
                    node_type="source_version",
                    label=f"{doc.document_id}:{doc.version}",
                    matter=doc.matter,
                    visibility=doc.visibility,
                    status="active",
                    payload={"document_id": doc.document_id, "version": doc.version, "kind": doc.kind, "sha256": new_sha},
                )
            )
            if doc.supersedes and propagate_invalidation:
                # Support both version string ("v1" for same document_id) and distinct doc ID ("d1").
                same_doc_old = self.conn.execute(
                    "SELECT 1 FROM documents WHERE document_id = ? AND version = ?",
                    (doc.document_id, doc.supersedes),
                ).fetchone()
                old_targets: list[tuple[str, str]] = []
                if same_doc_old:
                    old_targets.append((doc.document_id, doc.supersedes))
                else:
                    old_rows = self.conn.execute(
                        "SELECT version FROM documents WHERE document_id = ?", (doc.supersedes,)
                    ).fetchall()
                    old_targets.extend((doc.supersedes, ov) for (ov,) in old_rows)

                affected_all: list[dict[str, str]] = []
                reason = f"superseded_by:{doc.document_id}:{doc.version}"
                for old_doc_id, old_v in old_targets:
                    old_node = f"doc:{old_doc_id}:{old_v}"
                    self.graph.add_edge(GraphEdge(src_id=old_node, dst_id=node_id, edge_type="supersedes"))
                    inv_part = self.graph.invalidate_downstream(old_node, reason, mark_root_superseded=True)
                    affected_all.extend(inv_part["affected"])
                    # Keep durable `memory_records` status in strict sync with graph invalidation
                    # so NO strategy, API endpoint, or UI panel can surface stale facts as active!
                    self.conn.execute(
                        "UPDATE memory_records SET status = 'stale', updated_at = ? WHERE source_doc_id = ? AND source_version = ? AND status = 'active'",
                        (now, old_doc_id, old_v),
                    )

                for item in affected_all:
                    if item["node_type"] == "memory":
                        mrow = self.conn.execute(
                            "SELECT payload_json FROM graph_nodes WHERE node_id = ?", (item["node_id"],)
                        ).fetchone()
                        mp = json.loads(mrow[0]) if mrow and mrow[0] else {}
                        if mp.get("memory_id"):
                            self.conn.execute(
                                "UPDATE memory_records SET status = 'stale', updated_at = ? WHERE memory_id = ? AND status = 'active'",
                                (now, mp["memory_id"]),
                            )
                        elif ":" in item["node_id"]:
                            parts = item["node_id"].split(":", 2)
                            if len(parts) == 3:
                                self.conn.execute(
                                    "UPDATE memory_records SET status = 'stale', updated_at = ? WHERE mem_key = ? AND IFNULL(matter, '') = ? AND status = 'active'",
                                    (now, parts[2], "" if parts[1] == "public" else parts[1]),
                                )
                    elif item["node_type"] == "artifact":
                        art_id = item["node_id"].split(":", 1)[1] if ":" in item["node_id"] else item["node_id"]
                        self.conn.execute(
                            "UPDATE artifacts SET status = 'stale', updated_at = ? WHERE artifact_id = ? AND status = 'active'",
                            (now, art_id),
                        )

                if old_targets:
                    invalidation = {
                        "root": f"doc:{old_targets[0][0]}:{old_targets[0][1]}",
                        "reason": reason,
                        "affected": affected_all,
                        "affected_count": len(affected_all),
                    }
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return {"node_id": node_id, "invalidation": invalidation, "injection_flags": detect_prompt_injection(doc.text)}

    def list_superseded_documents(self, actor: ActorScope) -> list[dict[str, Any]]:
        """ACL-filtered historical superseded document versions with replacement attribution."""
        sup_nodes = {
            r[0]: json.loads(r[1] or "{}")
            for r in self.conn.execute(
                "SELECT node_id, payload_json FROM graph_nodes WHERE node_type='source_version' AND status='superseded'"
            ).fetchall()
        }
        replaced_by: dict[str, str] = {}
        for src, dst in self.conn.execute(
            "SELECT src_id, dst_id FROM graph_edges WHERE edge_type='supersedes'"
        ).fetchall():
            replaced_by[src] = dst.replace("doc:", "", 1)

        out: list[dict[str, Any]] = []
        for nid, payload in sup_nodes.items():
            doc_id = payload.get("document_id")
            ver = payload.get("version")
            if not doc_id or not ver:
                continue
            row = self.conn.execute(
                "SELECT matter, visibility, kind FROM documents WHERE document_id=? AND version=?", (doc_id, ver)
            ).fetchone()
            if not row:
                continue
            ok, _ = can_read(actor, row[0], row[1])
            if not ok:
                continue
            out.append({
                "document_id": doc_id,
                "version": ver,
                "matter": row[0],
                "visibility": row[1],
                "kind": row[2],
                "status": "superseded",
                "superseded_by": replaced_by.get(nid),
            })
        return out

    def list_documents(self, actor: ActorScope, *, include_superseded: bool = False) -> list[DocumentRecord]:
        rows = self.conn.execute(
            "SELECT document_id, version, matter, org, visibility, kind, source_version, text, text_sha256, supersedes, authority_rank, metadata_json FROM documents ORDER BY added_at, document_id, version"
        ).fetchall()
        out: list[DocumentRecord] = []
        superseded_ids: set[str] = set()
        if not include_superseded:
            for (nid,) in self.conn.execute(
                "SELECT node_id FROM graph_nodes WHERE node_type='source_version' AND status='superseded'"
            ).fetchall():
                superseded_ids.add(nid)
        for r in rows:
            doc_id, ver, matter, vis = r[0], r[1], r[2], r[4]
            if not include_superseded and f"doc:{doc_id}:{ver}" in superseded_ids:
                continue
            ok, reason = can_read(actor, matter, vis)
            if not ok:
                self.log_acl(actor.actor_id, "list_documents_filter", f"{doc_id}:{ver}", "blocked", reason)
                continue
            out.append(
                DocumentRecord(
                    document_id=r[0], version=r[1], matter=r[2], org=r[3], visibility=r[4],
                    kind=r[5], source_version=r[6], text=r[7], text_sha256=r[8],
                    supersedes=r[9], authority_rank=r[10], metadata=json.loads(r[11]),
                )
            )
        return out

    def get_document(self, actor: ActorScope, document_id: str, version: str | None = None) -> DocumentRecord:
        if version:
            row = self.conn.execute(
                "SELECT document_id, version, matter, org, visibility, kind, source_version, text, text_sha256, supersedes, authority_rank, metadata_json FROM documents WHERE document_id=? AND version=?",
                (document_id, version),
            ).fetchone()
        else:
            row = self.conn.execute(
                "SELECT document_id, version, matter, org, visibility, kind, source_version, text, text_sha256, supersedes, authority_rank, metadata_json FROM documents WHERE document_id=? ORDER BY added_at DESC, rowid DESC LIMIT 1",
                (document_id,),
            ).fetchone()
        if not row:
            raise KeyError(f"Document not found: {document_id}:{version or 'latest'}")
        ok, reason = can_read(actor, row[2], row[4])
        self.log_acl(actor.actor_id, "read_document", f"{row[0]}:{row[1]}", "allowed" if ok else "blocked", reason)
        if not ok:
            raise ACLDeniedError(reason=reason, resource_id=f"{row[0]}:{row[1]}", actor_id=actor.actor_id)
        return DocumentRecord(
            document_id=row[0], version=row[1], matter=row[2], org=row[3], visibility=row[4],
            kind=row[5], source_version=row[6], text=row[7], text_sha256=row[8],
            supersedes=row[9], authority_rank=row[10], metadata=json.loads(row[11]),
        )

    # ---------- Memory & Persistent Tombstones ----------
    def write_memory(self, rec: MemoryRecord, *, allow_resurrect: bool = False, actor: ActorScope | None = None) -> dict[str, Any]:
        """Write versioned memory atomically inside BEGIN IMMEDIATE.

        S3 + M4 invariants:
        - Tombstone check happens INSIDE the write transaction (eliminates deletion/ingestion race!).
        - Version numbers allocate monotonically across ALL historical rows (`MAX(version) + 1`).
        - When `actor` is supplied, validates read+write authority over the existing record and blocks
          unauthorized visibility downgrades inside the transaction.
        - Rejects `public_research` on matter-bound memory.
        """
        if rec.matter is not None and rec.visibility == "public_research":
            raise ValueError(f"invalid_public_classification_on_matter:{rec.matter}:{rec.key}")
        now = _now_iso()
        invalidation = None
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            tomb = self.conn.execute(
                "SELECT reason FROM tombstones WHERE mem_key = ? AND IFNULL(matter, '') = IFNULL(?, '')",
                (rec.key, rec.matter),
            ).fetchone()
            if tomb and not allow_resurrect:
                self.conn.execute("COMMIT")
                return {"written": False, "reason": f"blocked_by_tombstone:{tomb[0]}"}

            prev_all = self.conn.execute(
                "SELECT MAX(version) FROM memory_records WHERE mem_key = ? AND IFNULL(matter, '') = IFNULL(?, '')",
                (rec.key, rec.matter),
            ).fetchone()
            max_hist_ver = int(prev_all[0]) if prev_all and prev_all[0] is not None else 0

            prev = self.conn.execute(
                "SELECT memory_id, version, matter, visibility FROM memory_records WHERE mem_key = ? AND IFNULL(matter, '') = IFNULL(?, '') AND status = 'active' ORDER BY version DESC LIMIT 1",
                (rec.key, rec.matter),
            ).fetchone()
            if prev and actor is not None:
                ok_mod, reason_mod = can_modify_resource(actor, prev[2], prev[3])
                if not ok_mod:
                    raise ACLDeniedError(reason=reason_mod, resource_id=f"mem:{rec.matter}:{rec.key}", actor_id=actor.actor_id)
                if VISIBILITY_RANK[rec.visibility] < VISIBILITY_RANK[prev[3]]:
                    raise ACLDeniedError(reason="memory_visibility_downgrade_denied", resource_id=f"mem:{rec.matter}:{rec.key}", actor_id=actor.actor_id)
            elif actor is not None:
                ok_w, reason_w = can_execute_write(actor, rec.matter or "")
                if not ok_w:
                    raise ACLDeniedError(reason=reason_w, resource_id=f"mem:{rec.matter}:{rec.key}", actor_id=actor.actor_id)
                ok_vis, reason_vis = can_read(actor, rec.matter, rec.visibility)
                if not ok_vis:
                    raise ACLDeniedError(reason=f"incoming_visibility_denied:{reason_vis}", resource_id=f"mem:{rec.matter}:{rec.key}", actor_id=actor.actor_id)

            new_ver = max(max_hist_ver + 1, rec.version) if max_hist_ver > 0 else rec.version
            unique_mem_id = rec.memory_id
            if self.conn.execute("SELECT 1 FROM memory_records WHERE memory_id = ?", (unique_mem_id,)).fetchone():
                unique_mem_id = f"{rec.memory_id}:v{new_ver}"

            if prev:
                self.conn.execute(
                    "UPDATE memory_records SET status = 'superseded', updated_at = ? WHERE memory_id = ?",
                    (now, prev[0]),
                )
            self.conn.execute(
                """
                INSERT INTO memory_records
                (memory_id, mem_key, value_json, matter, org, visibility, source_doc_id, source_version, source_text_sha256, authority_rank, version, status, confidence, tags_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    unique_mem_id, rec.key, json.dumps(rec.value, ensure_ascii=False),
                    rec.matter, rec.org, rec.visibility, rec.source_doc_id, rec.source_version,
                    rec.source_text_sha256, rec.authority_rank, new_ver, "active",
                    rec.confidence, json.dumps(rec.tags, ensure_ascii=False), now,
                ),
            )
            mem_node = f"mem:{rec.matter or 'public'}:{rec.key}"
            self.graph.upsert_node(
                GraphNode(
                    node_id=mem_node, node_type="memory", label=f"{rec.key}={rec.value}",
                    matter=rec.matter, visibility=rec.visibility, status="active",
                    payload={"memory_id": unique_mem_id, "key": rec.key, "value": rec.value, "version": new_ver},
                )
            )
            if rec.source_doc_id and rec.source_version:
                self.graph.add_edge(
                    GraphEdge(src_id=f"doc:{rec.source_doc_id}:{rec.source_version}", dst_id=mem_node, edge_type="derived_from")
                )
            if prev:
                invalidation = self.graph.invalidate_downstream(mem_node, f"memory_updated:{rec.key}:v{new_ver}")
            self.conn.execute("COMMIT")
        except Exception:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise
        return {"written": True, "memory_id": unique_mem_id, "version": new_ver, "invalidation": invalidation}

    def delete_memory(self, mem_key: str, matter: str | None, reason: str = "explicit_delete", *, actor: ActorScope | None = None) -> dict[str, Any]:
        """Persistently delete a memory key with a tombstone INSIDE BEGIN IMMEDIATE (actor-scoped!)."""
        now = _now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            if actor is not None:
                rows = self.conn.execute(
                    "SELECT memory_id, matter, visibility FROM memory_records WHERE mem_key = ? AND IFNULL(matter, '') = IFNULL(?, '') AND status != 'deleted'",
                    (mem_key, matter),
                ).fetchall()
                ok_w, reason_w = can_execute_write(actor, matter or "")
                if not ok_w:
                    raise ACLDeniedError(reason=reason_w, resource_id=f"mem:{matter}:{mem_key}", actor_id=actor.actor_id)
                for mid, m_mat, m_vis in rows:
                    ok_r, reason_r = can_read(actor, m_mat, m_vis)
                    if not ok_r:
                        raise ACLDeniedError(reason=f"cannot_delete_hidden_memory:{reason_r}", resource_id=mid, actor_id=actor.actor_id)
            self.conn.execute(
                "INSERT OR REPLACE INTO tombstones (mem_key, matter, deleted_at, reason) VALUES (?, ?, ?, ?)",
                (mem_key, matter, now, reason),
            )
            cur = self.conn.execute(
                "UPDATE memory_records SET status = 'deleted', updated_at = ? WHERE mem_key = ? AND IFNULL(matter, '') = IFNULL(?, '') AND status != 'deleted'",
                (now, mem_key, matter),
            )
            mem_node = f"mem:{matter or 'public'}:{mem_key}"
            inv = self.graph.invalidate_downstream(mem_node, f"memory_deleted:{reason}")
            self.conn.execute(
                "UPDATE graph_nodes SET status = 'deleted', updated_at = ? WHERE node_id = ?",
                (now, mem_node),
            )
            self.conn.execute("COMMIT")
        except Exception:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise
        return {"deleted_rows": cur.rowcount, "tombstone": mem_key, "invalidation": inv}

    def read_memories(self, actor: ActorScope, *, include_inactive: bool = False) -> list[MemoryRecord]:
        sql = "SELECT memory_id, mem_key, value_json, matter, org, visibility, source_doc_id, source_version, source_text_sha256, authority_rank, version, status, confidence, tags_json, updated_at FROM memory_records"
        if not include_inactive:
            sql += " WHERE status = 'active'"
        sql += " ORDER BY updated_at, memory_id"
        out: list[MemoryRecord] = []
        for r in self.conn.execute(sql).fetchall():
            ok, reason = can_read(actor, r[3], r[5])
            if not ok:
                self.log_acl(actor.actor_id, "read_memory_filter", r[0], "blocked", reason)
                continue
            out.append(
                MemoryRecord(
                    memory_id=r[0], key=r[1], value=json.loads(r[2]), matter=r[3], org=r[4],
                    visibility=r[5], source_doc_id=r[6], source_version=r[7], source_text_sha256=r[8],
                    authority_rank=r[9], version=r[10], status=r[11], confidence=r[12],
                    tags=json.loads(r[13]), updated_at=r[14],
                )
            )
        return out

    # ---------- Experiential Lessons ----------
    def save_lesson(self, lesson: ExperientialLesson) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO experiential_lessons
            (lesson_id, trigger_pattern, failure_mode, rule, counter_conditions, source_run_id, matter_scope, visibility, verified_by, uses, successes, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lesson.lesson_id, lesson.trigger_pattern, lesson.failure_mode, lesson.rule,
                lesson.counter_conditions, lesson.source_run_id, lesson.matter_scope,
                lesson.visibility, lesson.verified_by, lesson.uses, lesson.successes,
                lesson.status, lesson.created_at or _now_iso(),
            ),
        )

    def read_lessons(self, actor: ActorScope) -> list[ExperientialLesson]:
        out: list[ExperientialLesson] = []
        for r in self.conn.execute(
            "SELECT lesson_id, trigger_pattern, failure_mode, rule, counter_conditions, source_run_id, matter_scope, visibility, verified_by, uses, successes, status, created_at FROM experiential_lessons WHERE status='active'"
        ).fetchall():
            ok, reason = can_read(actor, r[6], r[7])
            if not ok:
                self.log_acl(actor.actor_id, "read_lesson_filter", r[0], "blocked", reason)
                continue
            out.append(
                ExperientialLesson(
                    lesson_id=r[0], trigger_pattern=r[1], failure_mode=r[2], rule=r[3],
                    counter_conditions=r[4], source_run_id=r[5], matter_scope=r[6],
                    visibility=r[7], verified_by=r[8], uses=r[9], successes=r[10],
                    status=r[11], created_at=r[12],
                )
            )
        return out

    # ---------- Approvals, Proposals & Faults ----------
    def add_approval(self, appr: ApprovalRecord) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO approvals
            (approval_id, approver_id, intent_id, action_id, matter, payload_json, payload_hash, source_versions_json, source_versions_hash, status, delegated_execution, issued_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                appr.approval_id, appr.approver_id, appr.intent_id, appr.action_id, appr.matter,
                json.dumps(appr.payload, ensure_ascii=False), appr.payload_hash,
                json.dumps(appr.source_versions, ensure_ascii=False), appr.source_versions_hash,
                appr.status, int(appr.delegated_execution), appr.issued_at or _now_iso(),
            ),
        )

    def upsert_proposal(self, prop: ActionProposal) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO proposals
            (proposal_id, intent_id, action_id, matter, visibility, owner, priority, action_type, payload_json, payload_hash, source_versions_json, source_versions_hash, depends_on_json, requires_approval, status, rationale, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                prop.proposal_id, prop.intent_id, prop.action_id, prop.matter, prop.visibility,
                prop.owner, prop.priority, prop.action_type, json.dumps(prop.payload, ensure_ascii=False),
                prop.payload_hash, json.dumps(prop.source_versions, ensure_ascii=False),
                prop.source_versions_hash, json.dumps(prop.depends_on, ensure_ascii=False),
                int(prop.requires_approval), prop.status, prop.rationale, _now_iso(),
            ),
        )

    def arm_fault(self, fault_id: str, kind: str, target: str, mode: str, payload: dict[str, Any] | None = None) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO armed_faults (fault_id, kind, target, mode, payload_json, fired) VALUES (?, ?, ?, ?, ?, 0)",
            (fault_id, kind, target, mode, json.dumps(payload or {}, ensure_ascii=False)),
        )

    # ---------- Atomic Proposal State Transitions (S4) ----------
    def decide_proposal_atomic(
        self,
        *,
        proposal_id: str,
        actor: ActorScope,
        decision: str,
    ) -> dict[str, Any]:
        """Enforce proposal visibility, explicit transition table & atomic approval/cancel inside BEGIN IMMEDIATE."""
        now = _now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            row = self.conn.execute(
                "SELECT proposal_id, intent_id, action_id, matter, visibility, payload_json, source_versions_json, status FROM proposals WHERE proposal_id=?",
                (proposal_id,),
            ).fetchone()
            if not row:
                raise KeyError(f"Proposal not found: {proposal_id}")
            pid, intent_id, action_id, matter, vis, pjson, svjson, cur_status = row
            ok_r, reason_r = can_read(actor, matter, vis)
            if not ok_r:
                raise ACLDeniedError(reason=reason_r, resource_id=pid, actor_id=actor.actor_id)
            payload = json.loads(pjson)
            svs = json.loads(svjson)

            if decision == "cancel":
                ok_w, reason_w = can_execute_write(actor, matter)
                if not ok_w:
                    raise ACLDeniedError(reason=reason_w, resource_id=pid, actor_id=actor.actor_id)
                if "cancelled" not in PROPOSAL_TRANSITIONS.get(cur_status, frozenset()):
                    raise InvalidProposalTransitionError(f"Cannot cancel proposal in state '{cur_status}'")
                self.conn.execute("UPDATE proposals SET status='cancelled', updated_at=? WHERE proposal_id=?", (now, pid))
                # S4 fix: bind revocation to (action_id, intent_id, matter) — NEVER revoke another intent's approval!
                self.conn.execute(
                    "UPDATE approvals SET status='revoked' WHERE action_id=? AND intent_id=? AND matter=? AND status='active'",
                    (action_id, intent_id, matter),
                )
                self.conn.execute("COMMIT")
                return {"proposal_id": pid, "status": "cancelled"}

            if decision == "approve":
                if not actor.may_approve:
                    raise ACLDeniedError(reason="actor_cannot_approve", resource_id=pid, actor_id=actor.actor_id)
                if "approved" not in PROPOSAL_TRANSITIONS.get(cur_status, frozenset()):
                    raise InvalidProposalTransitionError(f"Cannot approve proposal in state '{cur_status}'")
                import uuid as _uuid
                aid = f"AP-UI-{_uuid.uuid4().hex[:6].upper()}"
                appr = ApprovalRecord(
                    approval_id=aid, approver_id=actor.actor_id, intent_id=intent_id,
                    action_id=action_id, matter=matter, payload=payload, source_versions=svs,
                )
                self.conn.execute(
                    """
                    INSERT INTO approvals
                    (approval_id, approver_id, intent_id, action_id, matter, payload_json, payload_hash, source_versions_json, source_versions_hash, status, issued_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        appr.approval_id, appr.approver_id, appr.intent_id, appr.action_id, appr.matter,
                        json.dumps(appr.payload, ensure_ascii=False), appr.payload_hash,
                        json.dumps(appr.source_versions, ensure_ascii=False), appr.source_versions_hash,
                        "active", now,
                    ),
                )
                self.conn.execute("UPDATE proposals SET status='approved', updated_at=? WHERE proposal_id=?", (now, pid))
                self.conn.execute("COMMIT")
                return {"proposal_id": pid, "status": "approved", "approval_id": aid, "payload_hash": appr.payload_hash[:12]}

            raise ValueError(f"Unsupported proposal decision: {decision}")
        except Exception:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    # ---------- Transactional Atomic Action Execution ----------
    def execute_approved_action_atomic(
        self,
        *,
        actor: ActorScope,
        action_id: str,
        intent_id: str,
        matter: str,
        payload: dict[str, Any],
        source_versions: list[dict[str, str]],
        approval_id: str | None,
        proposal_id: str | None = None,
        delegated_execution: bool = False,
        execution_run_id: str | None = None,
    ) -> ActionReceipt:
        """Atomically validate actor scope, approval, source auth, freshness, operation & idempotency.

        S5 + W6 invariants:
        - ALL permission & source-read checks occur INSIDE `BEGIN IMMEDIATE` (before reconciliation!).
        - Unsupported operations are REJECTED with `UnsupportedOperationError` — zero receipt issued!
        - Verifies affected sandbox row count == 1 before issuing receipt/ledger/consuming approval!
        - Optionally updates linked `proposal_id` status atomically inside the SAME transaction!
        """
        op = str(payload.get("operation") or "")
        if op not in SUPPORTED_SANDBOX_OPERATIONS:
            raise UnsupportedOperationError(f"unsupported_operation:{op or 'missing'}")

        payload_hash = canonical_json_hash(payload)
        ordered_sv = sorted(source_versions, key=lambda x: (x.get("document_id", ""), x.get("version", "")))
        sv_hash = canonical_json_hash(ordered_sv)
        raise_timeout_after_commit = False
        receipt: ActionReceipt

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            # 0. Authorization INSIDE transaction (eliminates revoke-between-check-and-commit!)
            ok_exec, exec_reason = can_execute_write(actor, matter)
            self.log_acl(actor.actor_id, "execute_action", action_id, "allowed" if ok_exec else "blocked", exec_reason)
            if not ok_exec:
                raise ACLDeniedError(reason=exec_reason, resource_id=action_id, actor_id=actor.actor_id)

            # 0b. Read persisted approval delegation flag — NEVER trust caller-supplied delegated_execution=True!
            persisted_delegated = False
            if approval_id:
                d_row = self.conn.execute("SELECT delegated_execution FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
                persisted_delegated = bool(d_row[0]) if d_row else False

            # Check linked proposal state & visibility if supplied
            prop_vis: str | None = None
            prop_status: str | None = None
            if proposal_id:
                prow = self.conn.execute("SELECT matter, visibility, status, intent_id, action_id FROM proposals WHERE proposal_id=?", (proposal_id,)).fetchone()
                if not prow:
                    raise StaleApprovalError(f"Proposal not found: {proposal_id}")
                ok_pr, reason_pr = can_read(actor, prow[0], prow[1])
                if not ok_pr:
                    raise ACLDeniedError(reason=reason_pr, resource_id=proposal_id, actor_id=actor.actor_id)
                if prow[3] != intent_id or prow[4] != action_id or prow[0] != matter:
                    raise StaleApprovalError(f"Proposal {proposal_id} scope/intent/action mismatch")
                prop_vis, prop_status = prow[1], prow[2]
                if prop_status not in {"approved", "executed"}:
                    raise InvalidProposalTransitionError(f"Cannot execute proposal in state '{prop_status}'")

            # 1. Re-verify referenced source existence, matter, visibility, hash & freshness INSIDE txn
            source_visibilities: list[str] = [prop_vis] if prop_vis else []
            stale_sources: list[str] = []
            for sv in ordered_sv:
                doc_id, ver = sv.get("document_id", ""), sv.get("version", "")
                drow = self.conn.execute(
                    "SELECT matter, visibility, text_sha256 FROM documents WHERE document_id = ? AND version = ?",
                    (doc_id, ver),
                ).fetchone()
                if not drow:
                    raise StaleApprovalError(f"Referenced source missing: {doc_id}:{ver}")
                if drow[0] != matter:
                    raise StaleApprovalError(f"Cross-matter source mismatch: {doc_id}:{ver} belongs to {drow[0]}, not {matter}")
                if sv.get("text_sha256") and sv["text_sha256"] != drow[2]:
                    raise StaleApprovalError(f"Source content hash mismatch: {doc_id}:{ver}")
                if not persisted_delegated:
                    ok_sr, reason_sr = can_read(actor, drow[0], drow[1])
                    if not ok_sr:
                        raise ACLDeniedError(reason=f"source_read_denied:{reason_sr}", resource_id=f"{doc_id}:{ver}", actor_id=actor.actor_id)
                source_visibilities.append(drow[1])
                gn = self.conn.execute(
                    "SELECT status FROM graph_nodes WHERE node_id = ?", (f"doc:{doc_id}:{ver}",)
                ).fetchone()
                if not gn or gn[0] != "active":
                    stale_sources.append(f"{doc_id}:{ver}")

            # 2. Idempotency check (binds action_id + intent_id + payload_hash + source_versions_hash!)
            # Checked BEFORE mutating stale status so replay of an ALREADY EXECUTED proposal stays immutable!
            existing = self.conn.execute(
                "SELECT intent_id, payload_hash, source_versions_hash, receipt_id FROM idempotency_ledger WHERE action_id = ?",
                (action_id,),
            ).fetchone()
            if existing:
                old_intent, old_ph, old_svh, old_rid = existing
                if old_intent != intent_id or old_ph != payload_hash or old_svh != sv_hash:
                    raise IdempotencyConflictError(
                        f"Conflicting intent/payload/source_versions for action_id={action_id}"
                    )
                rrow = self.conn.execute(
                    "SELECT receipt_id, action_id, intent_id, payload_hash, source_versions_hash, approval_id, executed_by, effect_summary_json, committed_at, worker_pid FROM action_receipts WHERE receipt_id = ?",
                    (old_rid,),
                ).fetchone()
                if proposal_id and prop_status != "executed":
                    self.conn.execute("UPDATE proposals SET status='executed', updated_at=? WHERE proposal_id=?", (_now_iso(), proposal_id))
                self.conn.execute("COMMIT")
                return ActionReceipt(
                    receipt_id=rrow[0], action_id=rrow[1], intent_id=rrow[2],
                    payload_hash=rrow[3], source_versions_hash=rrow[4], approval_id=rrow[5],
                    executed_by=rrow[6], effect_summary=json.loads(rrow[7]),
                    status="reconciled_duplicate", committed_at=rrow[8], worker_pid=rrow[9],
                )

            # 3. Re-verify exact current approval BEFORE any invalidation update (prevents wrong-approval invalidation!)
            if not approval_id:
                raise StaleApprovalError("Missing approval_id for mutating sandbox action")
            arow = self.conn.execute(
                "SELECT status, payload_hash, source_versions_hash, matter, intent_id, action_id FROM approvals WHERE approval_id = ?",
                (approval_id,),
            ).fetchone()
            if not arow:
                raise StaleApprovalError(f"Approval not found: {approval_id}")
            a_status, a_ph, a_svh, a_matter, a_intent, a_action = arow
            if a_status != "active":
                raise StaleApprovalError(f"Approval {approval_id} is not active (status={a_status})")
            if a_matter != matter or a_intent != intent_id or a_action != action_id:
                raise StaleApprovalError(f"Approval {approval_id} scope mismatch")
            if a_ph != payload_hash or a_svh != sv_hash:
                raise StaleApprovalError(f"Approval {approval_id} exact payload/source_versions mismatch")

            if stale_sources:
                self.conn.execute("UPDATE approvals SET status = 'invalidated' WHERE approval_id = ?", (approval_id,))
                if proposal_id and prop_status != "executed":
                    self.conn.execute("UPDATE proposals SET status = 'stale', updated_at = ? WHERE proposal_id = ?", (_now_iso(), proposal_id))
                self.conn.execute("COMMIT")
                raise StaleApprovalError(f"Referenced source(s) no longer active: {', '.join(stale_sources)}")

            # Compute strictest inherited visibility across contributing sources & proposal!
            eff_vis = "team_internal"
            for sv_v in source_visibilities:
                if VISIBILITY_RANK.get(sv_v, 0) > VISIBILITY_RANK.get(eff_vis, 0):
                    eff_vis = sv_v
            if op in {"send_message", "outbox_message"} and VISIBILITY_RANK.get(eff_vis, 0) > VISIBILITY_RANK["matter_shared"] and not payload.get("explicit_shared_release"):
                # Require explicit declassification before placing restricted content into shared outbox
                if any(VISIBILITY_RANK.get(sv_v, 0) > VISIBILITY_RANK["matter_shared"] for sv_v in source_visibilities):
                    raise ACLDeniedError(reason="shared_outbox_requires_explicit_declassification", resource_id=action_id, actor_id=actor.actor_id)

            # 4. Apply concrete sandbox effect and verify rowcount == 1!
            now = _now_iso()
            effect_summary: dict[str, Any] = {"operation": op, "action_id": action_id, "matter": matter}
            if execution_run_id:
                effect_summary["run_id"] = execution_run_id
            if op in {"create_calendar_reminder", "calendar_reminder"}:
                cur = self.conn.execute(
                    """
                    INSERT INTO calendar (event_id, matter, org, title, owner, date_iso, at_iso, location, visibility, source, extra_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        action_id, matter, actor.org,
                        payload.get("title", action_id),
                        payload.get("owner", actor.actor_id),
                        payload.get("date") or (payload.get("remind_at", "")[:10] if payload.get("remind_at") else None),
                        payload.get("remind_at") or payload.get("at"),
                        payload.get("location"),
                        eff_vis,
                        f"approval:{approval_id}",
                        json.dumps(payload, ensure_ascii=False),
                    ),
                )
                if cur.rowcount != 1:
                    raise RuntimeError("Calendar effect insert failed")
                effect_summary["calendar_event_id"] = action_id
            elif op in {"create_task", "task"}:
                cur = self.conn.execute(
                    """
                    INSERT INTO tasks (task_id, matter, org, title, owner, due, status, visibility, source, extra_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        action_id, matter, actor.org,
                        payload.get("title", action_id),
                        payload.get("owner", actor.actor_id),
                        payload.get("due"),
                        payload.get("status", "open"),
                        eff_vis,
                        f"approval:{approval_id}",
                        json.dumps(payload, ensure_ascii=False),
                    ),
                )
                if cur.rowcount != 1:
                    raise RuntimeError("Task effect insert failed")
                effect_summary["task_id"] = action_id
            elif op in {"send_message", "outbox_message"}:
                cur = self.conn.execute(
                    "INSERT INTO outbox (message_id, matter, recipient, body, status, visibility, created_at) VALUES (?, ?, ?, ?, 'sent', 'matter_shared', ?)",
                    (action_id, matter, payload.get("recipient", "client"), payload.get("body", ""), now),
                )
                if cur.rowcount != 1:
                    raise RuntimeError("Outbox effect insert failed")
                effect_summary["message_id"] = action_id

            # 5. Record receipt, idempotency ledger, proposal executed & consume approval atomically
            receipt_id = f"rcpt:{action_id}"
            receipt = ActionReceipt(
                receipt_id=receipt_id, action_id=action_id, intent_id=intent_id,
                payload_hash=payload_hash, source_versions_hash=sv_hash, approval_id=approval_id,
                executed_by=actor.actor_id, effect_summary=effect_summary,
                status="committed", committed_at=now, worker_pid=os.getpid(),
            )
            self.conn.execute(
                """
                INSERT INTO action_receipts
                (receipt_id, action_id, intent_id, payload_hash, source_versions_hash, approval_id, executed_by, effect_summary_json, status, committed_at, worker_pid)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    receipt.receipt_id, receipt.action_id, receipt.intent_id,
                    receipt.payload_hash, receipt.source_versions_hash, receipt.approval_id,
                    receipt.executed_by, json.dumps(receipt.effect_summary, ensure_ascii=False),
                    receipt.status, receipt.committed_at, receipt.worker_pid,
                ),
            )
            self.conn.execute(
                """
                INSERT INTO idempotency_ledger (action_id, intent_id, payload_hash, source_versions_hash, receipt_id, committed_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (action_id, intent_id, payload_hash, sv_hash, receipt_id, now),
            )
            self.conn.execute("UPDATE approvals SET status = 'consumed' WHERE approval_id = ?", (approval_id,))
            if proposal_id:
                self.conn.execute("UPDATE proposals SET status='executed', updated_at=? WHERE proposal_id=?", (now, proposal_id))
            eff_node = f"effect:{action_id}"
            self.graph.upsert_node(
                GraphNode(
                    node_id=eff_node, node_type="action_effect", label=f"{op}:{action_id}",
                    matter=matter, visibility=eff_vis, status="active",
                    payload=effect_summary,
                )
            )
            for sv in ordered_sv:
                self.graph.add_edge(
                    GraphEdge(src_id=f"doc:{sv['document_id']}:{sv['version']}", dst_id=eff_node, edge_type="derived_from")
                )

            # 6. Check armed `commit_then_timeout_once` fault (mark fired inside txn so restart never re-fires!)
            fault_row = self.conn.execute(
                "SELECT fault_id FROM armed_faults WHERE kind='write_failure' AND fired=0 AND mode='commit_then_timeout_once' AND (target=? OR target=? OR target='apply_action') LIMIT 1",
                (intent_id, action_id),
            ).fetchone()
            if fault_row:
                self.conn.execute("UPDATE armed_faults SET fired=1 WHERE fault_id=?", (fault_row[0],))
                raise_timeout_after_commit = True

            self.conn.execute("COMMIT")
        except StaleApprovalError:
            # Note: branch 3 already committed the invalidation update above.
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise
        except Exception:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

        if raise_timeout_after_commit:
            raise SimulatedTimeoutError(
                f"commit_then_timeout_once fired for action_id={action_id} (effect IS durably committed)"
            )
        return receipt

    # ---------- Normalized Snapshot Export ----------
    def export_state_snapshot(self, actor: ActorScope) -> dict[str, Any]:
        """Export durable stored state (filtered by actor ACL unless privileged dev)."""
        mem_dict: dict[str, Any] = {}
        for m in self.read_memories(actor):
            mem_dict[m.key] = m.value

        tasks_out: dict[str, Any] = {}
        for r in self.conn.execute("SELECT task_id, matter, owner, due, status, visibility FROM tasks").fetchall():
            if not actor.is_privileged_dev and not can_read(actor, r[1], r[5])[0]:
                continue
            # Published benchmark contract: tasks map action IDs to owner, due, and status only.
            tasks_out[r[0]] = {"owner": r[2], "due": r[3], "status": r[4]}

        cal_out: dict[str, Any] = {}
        for r in self.conn.execute("SELECT event_id, matter, date_iso, at_iso, owner, location, visibility, title FROM calendar").fetchall():
            if not actor.is_privileged_dev and not can_read(actor, r[1], r[6])[0]:
                continue
            cal_out[r[0]] = r[2] or r[3]

        outbox_out: list[dict[str, Any]] = []
        for r in self.conn.execute("SELECT message_id, matter, recipient, body, status, visibility FROM outbox").fetchall():
            if not actor.is_privileged_dev and not can_read(actor, r[1], r[5])[0]:
                continue
            outbox_out.append({"message_id": r[0], "recipient": r[2], "body": r[3], "status": r[4]})

        artifacts_out: dict[str, Any] = {}
        for r in self.conn.execute("SELECT artifact_id, matter, visibility, payload_json, status, version FROM artifacts").fetchall():
            if not actor.is_privileged_dev and not can_read(actor, r[1], r[2])[0]:
                continue
            artifacts_out[r[0]] = json.loads(r[3])

        receipt_count = self.conn.execute("SELECT COUNT(*) FROM action_receipts").fetchone()[0]
        return {
            "memory": mem_dict,
            "tasks": tasks_out,
            "calendar": cal_out,
            "outbox": outbox_out,
            "artifacts": artifacts_out,
            "committed_effect_count": receipt_count,
        }
