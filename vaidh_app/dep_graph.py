"""Generic Evidence & Provenance Dependency Graph backed by SQLite.

Key properties:
- Zero hardcoded fixture IDs, invoice numbers, or fact names.
- Cycle-safe BFS invalidation: marks ONLY transitive derived dependents `stale` (or `revoked`
  for approvals) while leaving immutable `source_version` nodes historical and unrelated subgraphs intact.
- Strictest-visibility inheritance along incoming provenance edges.
- Blast-radius scoring to power materiality-aware proactive interventions (Task 4).
"""

from __future__ import annotations

import json
import sqlite3
from collections import deque
from datetime import datetime, timezone
from typing import Any

from .acl import can_read, strictest_visibility
from .schemas import ActorScope, EdgeType, GraphEdge, GraphNode, NodeStatus, NodeType, Visibility


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DependencyGraph:
    """Thin transactional view over `graph_nodes` and `graph_edges` tables in SQLite."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def upsert_node(self, node: GraphNode) -> None:
        now = _now_iso()
        self.conn.execute(
            """
            INSERT INTO graph_nodes (node_id, node_type, label, matter, visibility, status, payload_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(node_id) DO UPDATE SET
                node_type = excluded.node_type,
                label = excluded.label,
                matter = excluded.matter,
                visibility = excluded.visibility,
                status = excluded.status,
                payload_json = excluded.payload_json,
                updated_at = excluded.updated_at
            """,
            (
                node.node_id,
                node.node_type,
                node.label,
                node.matter,
                node.visibility,
                node.status,
                json.dumps(node.payload, ensure_ascii=False),
                node.created_at or now,
                now,
            ),
        )

    def add_edge(self, edge: GraphEdge) -> None:
        """Add edge `src_id -> dst_id` (meaning dst depends on / is derived from src)."""
        self.conn.execute(
            """
            INSERT OR IGNORE INTO graph_edges (src_id, dst_id, edge_type, metadata_json)
            VALUES (?, ?, ?, ?)
            """,
            (edge.src_id, edge.dst_id, edge.edge_type, json.dumps(edge.metadata, ensure_ascii=False)),
        )
        self._propagate_visibility_from(edge.src_id)

    def _propagate_visibility_from(self, root_id: str) -> None:
        """Cycle-safe propagation ensuring derived nodes inherit strictest parent visibility."""
        visited: set[str] = set()
        queue: deque[str] = deque([root_id])
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            row = self.conn.execute(
                "SELECT visibility FROM graph_nodes WHERE node_id = ?", (cur,)
            ).fetchone()
            if not row:
                continue
            cur_vis = row[0]
            children = self.conn.execute(
                "SELECT dst_id, edge_type FROM graph_edges WHERE src_id = ?", (cur,)
            ).fetchall()
            for dst_id, etype in children:
                if etype == "supersedes":
                    continue
                child = self.conn.execute(
                    "SELECT visibility FROM graph_nodes WHERE node_id = ?", (dst_id,)
                ).fetchone()
                if not child:
                    continue
                merged = strictest_visibility([cur_vis, child[0]])
                if merged != child[0]:
                    self.conn.execute(
                        "UPDATE graph_nodes SET visibility = ?, updated_at = ? WHERE node_id = ?",
                        (merged, _now_iso(), dst_id),
                    )
                    queue.append(dst_id)

    def invalidate_downstream(
        self,
        changed_node_id: str,
        reason: str,
        *,
        mark_root_superseded: bool = False,
    ) -> dict[str, Any]:
        """Cycle-safe BFS invalidation of derived downstream nodes.

        `source_version` nodes stay immutable historical records (optionally marked `superseded`
        only if `mark_root_superseded=True`). Unrelated subgraphs are untouched.
        """
        now = _now_iso()
        if mark_root_superseded:
            self.conn.execute(
                "UPDATE graph_nodes SET status = 'superseded', updated_at = ? WHERE node_id = ?",
                (now, changed_node_id),
            )

        visited: set[str] = {changed_node_id}
        queue: deque[str] = deque([changed_node_id])
        affected: list[dict[str, str]] = []

        while queue:
            cur = queue.popleft()
            rows = self.conn.execute(
                "SELECT dst_id, edge_type FROM graph_edges WHERE src_id = ?", (cur,)
            ).fetchall()
            for dst_id, edge_type in rows:
                if dst_id in visited:
                    continue
                # Do NOT invalidate the newer version across a `supersedes` edge!
                if edge_type not in {"derived_from", "depends_on", "approved_for", "supported_by"}:
                    continue
                visited.add(dst_id)
                dst_row = self.conn.execute(
                    "SELECT node_type, status, payload_json FROM graph_nodes WHERE node_id = ?",
                    (dst_id,),
                ).fetchone()
                if not dst_row:
                    continue
                dst_type, dst_status, payload_json = dst_row
                # Historical source versions & already-deleted tombstones are never overwritten to stale
                if dst_type in {"source_version", "action_effect"} or dst_status == "deleted":
                    continue
                new_status: NodeStatus = "revoked" if dst_type == "approval" else "stale"
                payload = json.loads(payload_json or "{}")
                payload["invalidated_by"] = changed_node_id
                payload["invalidation_reason"] = reason
                self.conn.execute(
                    "UPDATE graph_nodes SET status = ?, payload_json = ?, updated_at = ? WHERE node_id = ?",
                    (new_status, json.dumps(payload, ensure_ascii=False), now, dst_id),
                )
                affected.append({"node_id": dst_id, "node_type": dst_type, "new_status": new_status})
                queue.append(dst_id)

        return {"root": changed_node_id, "reason": reason, "affected": affected, "affected_count": len(affected)}

    def compute_blast_radius(self, node_id: str) -> dict[str, Any]:
        """Non-mutating traversal reporting downstream dependents by type (for Task 4 materiality gate)."""
        visited: set[str] = {node_id}
        queue: deque[str] = deque([node_id])
        by_type: dict[str, int] = {}
        nodes: list[dict[str, str]] = []
        while queue:
            cur = queue.popleft()
            for dst_id, etype in self.conn.execute(
                "SELECT dst_id, edge_type FROM graph_edges WHERE src_id = ?", (cur,)
            ).fetchall():
                if dst_id in visited or etype not in {"derived_from", "depends_on", "approved_for", "supported_by"}:
                    continue
                visited.add(dst_id)
                row = self.conn.execute(
                    "SELECT node_type, status, label FROM graph_nodes WHERE node_id = ?", (dst_id,)
                ).fetchone()
                if not row:
                    continue
                ntype, nstatus, label = row
                if nstatus == "deleted":
                    continue
                by_type[ntype] = by_type.get(ntype, 0) + 1
                nodes.append({"node_id": dst_id, "node_type": ntype, "status": nstatus, "label": label})
                queue.append(dst_id)
        return {"root": node_id, "total_downstream": len(nodes), "by_type": by_type, "nodes": nodes}

    def export_subgraph_for_actor(self, actor: ActorScope) -> dict[str, Any]:
        """ACL-filtered graph snapshot (never leaks restricted node labels or edges to unauthorized actors)."""
        all_nodes = self.conn.execute(
            "SELECT node_id, node_type, label, matter, visibility, status, payload_json, created_at, updated_at FROM graph_nodes"
        ).fetchall()
        visible_ids: set[str] = set()
        nodes_out: list[dict[str, Any]] = []
        for nid, ntype, label, matter, vis, status, pjson, cat, uat in all_nodes:
            ok, _ = can_read(actor, matter, vis)
            if not ok and not actor.is_privileged_dev:
                continue
            visible_ids.add(nid)
            nodes_out.append({
                "node_id": nid,
                "node_type": ntype,
                "label": label,
                "matter": matter,
                "visibility": vis,
                "status": status,
                "payload": json.loads(pjson or "{}"),
                "created_at": cat,
                "updated_at": uat,
            })

        edges_out: list[dict[str, Any]] = []
        for src, dst, etype, mjson in self.conn.execute(
            "SELECT src_id, dst_id, edge_type, metadata_json FROM graph_edges"
        ).fetchall():
            if src in visible_ids and dst in visible_ids:
                edges_out.append({
                    "src_id": src,
                    "dst_id": dst,
                    "edge_type": etype,
                    "metadata": json.loads(mjson or "{}"),
                })
        return {"nodes": nodes_out, "edges": edges_out}
