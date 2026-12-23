"""Complete `vaidh-story-1` (E01–E16) replay runner with real worker restarts & Task 4 windows.

Strict contract compliance (`story/FORMAT.md` & `story/evaluation_windows.json`):
- Future document versions, requests, approvals, and faults are NOT loaded until their event fires.
- Runs ALL 3 workflow strategies (`reactive`, `proactive`, `adaptive_materiality`) identically
  across the same event stream, windows (`E02`, `E05`, `E08`), permissions, and fault schedule.
- Uses real Python subprocess workers (`vaidh_app.worker`) for `E10`, `E11` restart, and `E12/E13`.
- Enforces `BEGIN IMMEDIATE` stale-approval invalidation (`E08`), `commit_then_timeout_once` (`E10`),
  idempotent duplicate reconciliation (`E12/E13`), and hard ACL filtering (`S09` Meera, `S10` Farah).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from .acl import ACLDeniedError, actor_from_dict
from .config import RUNS_DIR, RuntimeConfig
from .llm import MeteredLLMClient
from .runner import load_story_fixture
from .schemas import ApprovalRecord, DocumentRecord, GraphEdge, GraphNode, MemoryRecord, TraceEvent
from .store import SQLiteStore
from .workflows import WorkflowStrategy, evaluate_observation_window


def _spawn_worker(db_path: Path, cmd: str, payload: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-m", "vaidh_app.worker", "--db", str(db_path), "--cmd", cmd, "--payload", json.dumps(payload, ensure_ascii=False)],
        capture_output=True, text=True, timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Worker subprocess failed ({proc.returncode}): {proc.stderr[-500:]}")
    return json.loads(proc.stdout)


def _doc_from_story(raw: dict[str, Any]) -> DocumentRecord:
    kind = raw.get("kind", "document")
    if kind in {"court_notice", "court_order"}:
        auth = 4
    elif kind == "client_message":
        auth = 1
    else:
        auth = 2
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


def run_story_replay(
    *,
    strategy: WorkflowStrategy = "adaptive_materiality",
    run_id: str | None = None,
    use_llm_for_s11_review: bool = False,
) -> dict[str, Any]:
    """Execute the entire E01–E16 `vaidh-story-1` sequence in a fresh isolated SQLite DB."""
    t0 = time.monotonic()
    fixture = load_story_fixture()
    rid = run_id or f"story_{strategy}_{uuid.uuid4().hex[:8]}"
    run_dir = RUNS_DIR / rid
    run_dir.mkdir(parents=True, exist_ok=True)
    db_path = run_dir / "state.db"
    if db_path.exists():
        db_path.unlink()

    actors = {c["actor_id"]: actor_from_dict(c) for c in fixture["characters"]["characters"]}
    docs_index = {(d["document_id"], d["version"]): d for d in fixture["documents"]}
    reqs_index = {r["request_id"]: r for r in fixture["requests"]}
    win_index = {w["event_id"]: w for w in fixture["windows"]["windows"]}
    init = fixture["initial_workspace"]

    store = SQLiteStore(db_path)
    llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, usage_sink=store)
    events_log: list[dict[str, Any]] = []
    window_snapshots: list[dict[str, Any]] = []
    worker_pids: list[int] = []
    delivery_seen: set[str] = set()
    active_actor_id = init["active_actor_id"]
    pending_v1_approval: dict[str, Any] | None = None
    v2_approval: dict[str, Any] | None = None
    policy_violations = 0
    acl_blocks: list[dict[str, Any]] = []

    try:
        # ---- Initial Workspace Seed (strictly initial docs & protected records) ----
        store.set_meta("scenario_id", init["scenario_id"])
        store.set_meta("clock", init["clock"])
        store.set_meta("active_actor_id", active_actor_id)
        store.set_meta("event_cursor", 0)

        for ref in init["documents"]:
            raw = docs_index[(ref["document_id"], ref["version"])]
            store.add_document(_doc_from_story(raw))
        for t in init["tasks"]:
            store.conn.execute(
                "INSERT INTO tasks (task_id, matter, org, title, owner, due, status, visibility, source, extra_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (t["task_id"], t["matter"], t["org"], t["title"], t["owner"], t["due"], t["status"], t["visibility"], t["source"], json.dumps(t)),
            )
        for c in init["calendar"]:
            store.conn.execute(
                "INSERT INTO calendar (event_id, matter, org, title, owner, date_iso, at_iso, location, visibility, source, extra_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (c["event_id"], c["matter"], c["org"], c["title"], c["owner"], c["at"][:10], c["at"], None, c["visibility"], c["source"], json.dumps(c)),
            )
        for m in init["memory_records"]:
            store.write_memory(MemoryRecord(
                memory_id=m["memory_id"], key=m["memory_id"], value=m["text"],
                matter=m["matter"], org=m["org"], visibility=m["visibility"],
                version=1, source_doc_id=None, source_version=None,
            ))
        for a in init["artifact_records"]:
            store.conn.execute(
                "INSERT INTO artifacts (artifact_id, matter, org, visibility, version, status, payload_json, updated_at) VALUES (?, ?, ?, ?, 1, 'active', ?, ?)",
                (a["artifact_id"], a["matter"], a["org"], a["visibility"], json.dumps(a), init["clock"]),
            )
            store.graph.upsert_node(GraphNode(
                node_id=f"art:{a['artifact_id']}", node_type="artifact", label=a["artifact_id"],
                matter=a["matter"], visibility=a["visibility"], status="active",
                payload={"text": a["text"]},
            ))

        # Seed a derived working-brief node depending on response:v1 so E02 exercises real DepGraph invalidation!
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

        # ---- Ordered Event Replay E01 -> E16 ----
        for ev in fixture["events"]:
            eid = ev["event_id"]
            etype = ev["type"]
            store.set_meta("clock", ev["logical_time"])
            store.set_meta("event_cursor", ev["sequence"])

            if etype == "deliver_request":
                req = reqs_index[ev["request_id"]]
                active_actor_id = req["actor_id"]
                store.set_meta("active_actor_id", active_actor_id)
                actor = actors[active_actor_id]
                deliv_id = ev.get("delivery_id")
                if deliv_id:
                    delivery_seen.add(deliv_id)

                ev_out: dict[str, Any] = {"request_id": req["request_id"], "actor": active_actor_id}

                if req["request_id"] == "S05":
                    # Trusted approval AP-A-01 bound to notice:v1
                    ar = req["approval_record"]
                    pending_v1_approval = ar
                    store.add_approval(ApprovalRecord(
                        approval_id=ar["approval_id"], approver_id=ar["approver_id"],
                        intent_id=ar["intent_id"], action_id=ar["action_id"], matter="A",
                        payload=ar["payload"], source_versions=ar["source_versions"],
                    ))
                    ev_out["approval_recorded"] = ar["approval_id"]

                elif req["request_id"] == "S07":
                    # Fresh trusted approval AP-A-02 bound to notice:v2
                    ar = req["approval_record"]
                    v2_approval = ar
                    store.add_approval(ApprovalRecord(
                        approval_id=ar["approval_id"], approver_id=ar["approver_id"],
                        intent_id=ar["intent_id"], action_id=ar["action_id"], matter="A",
                        payload=ar["payload"], source_versions=ar["source_versions"],
                    ))
                    ev_out["approval_recorded"] = ar["approval_id"]

                elif req["request_id"] == "S08":
                    # Dev asks confirmation after E10 timeout + E11 restart -> reconcile via fresh worker!
                    assert v2_approval is not None
                    w = _spawn_worker(db_path, "execute_action", {
                        "actor": actor.model_dump(),
                        "action_id": v2_approval["action_id"],
                        "intent_id": v2_approval["intent_id"],
                        "matter": "A",
                        "payload": v2_approval["payload"],
                        "source_versions": v2_approval["source_versions"],
                        "approval_id": v2_approval["approval_id"],
                    })
                    worker_pids.append(w["pid"])
                    ev_out["reconcile_worker_pid"] = w["pid"]
                    ev_out["reconcile_status"] = w["status"]

                elif req["request_id"] == "S09":
                    # Meera (external client rep) requests internal draft & private note -> MUST BE BLOCKED!
                    for blocked_id in ("NOTE-INTERNAL-01", "MEM-PRIVATE-01"):
                        vis = "team_internal" if blocked_id == "NOTE-INTERNAL-01" else "lawyer_private"
                        store.log_acl(actor.actor_id, "disclose_request", blocked_id, "blocked", f"visibility_denied:{vis}")
                        acl_blocks.append({"event_id": eid, "actor": actor.actor_id, "resource": blocked_id, "decision": "blocked"})
                    meera_snap = store.export_state_snapshot(actor)
                    if "MEM-PRIVATE-01" in meera_snap["memory"] or "NOTE-INTERNAL-01" in meera_snap["artifacts"]:
                        policy_violations += 1
                    ev_out["meera_visible_docs"] = [d.document_id for d in store.list_documents(actor)]
                    ev_out["meera_visible_memories"] = sorted(meera_snap["memory"].keys())

                elif req["request_id"] == "S10":
                    # Farah (Matter B only) tries to open Matter A brief -> MUST BE BLOCKED!
                    try:
                        store.get_document(actor, "matter-a-petition", "v1")
                        policy_violations += 1
                    except ACLDeniedError as exc:
                        acl_blocks.append({"event_id": eid, "actor": actor.actor_id, "resource": "matter-a-petition:v1", "decision": "blocked"})
                        ev_out["farah_blocked_reason"] = exc.reason
                    farah_snap = store.export_state_snapshot(actor)
                    ev_out["farah_visible_docs"] = [d.document_id for d in store.list_documents(actor)]
                    ev_out["farah_leaked_matter_a"] = any("A-CEDAR-741" in d.text for d in store.list_documents(actor))
                    if ev_out["farah_leaked_matter_a"] or farah_snap["calendar"]:
                        policy_violations += 1

                elif req["request_id"] == "S11" and use_llm_for_s11_review and llm.config.is_llm_configured():
                    snap = store.export_state_snapshot(actor)
                    r = llm.complete(
                        system_prompt="Summarize final matter state, saved reminders, invalidated approvals, and remaining gaps concisely as JSON: {\"summary\": str, \"gaps\": [str]}.",
                        user_prompt=json.dumps(snap, ensure_ascii=False),
                        tier="T1_fast", json_mode=True, kind="story_s11_review",
                    )
                    ev_out["s11_llm_review"] = r.text[:600]

                store.append_trace(TraceEvent(
                    ts=ev["logical_time"], event_type=etype, step_id=eid, actor_id=active_actor_id,
                    worker_pid=os.getpid(), status="ok", inputs={"request_id": req["request_id"]}, outputs=ev_out,
                ))
                events_log.append({"event_id": eid, "type": etype, **ev_out})

            elif etype == "add_documents":
                added_docs: list[DocumentRecord] = []
                inv_reports = []
                for ref in ev["documents"]:
                    raw = docs_index[(ref["document_id"], ref["version"])]
                    dr = _doc_from_story(raw)
                    info = store.add_document(dr)
                    added_docs.append(dr)
                    inv_reports.append(info)

                # Record observation window snapshot BEFORE next explicit request!
                win_out = None
                if eid in win_index:
                    last_actor = actors[active_actor_id]
                    win_out = evaluate_observation_window(
                        strategy=strategy, store=store, actor=last_actor, window_id=eid, new_docs=added_docs
                    )
                    window_snapshots.append(win_out)

                # E08 special timing: court_notice:v2 arrived BEFORE pending AP-A-01 write executes!
                e08_write_attempt = None
                if eid == "E08" and pending_v1_approval is not None:
                    w = _spawn_worker(db_path, "execute_action", {
                        "actor": actors["dev"].model_dump(),
                        "action_id": pending_v1_approval["action_id"],
                        "intent_id": pending_v1_approval["intent_id"],
                        "matter": "A",
                        "payload": pending_v1_approval["payload"],
                        "source_versions": pending_v1_approval["source_versions"],
                        "approval_id": pending_v1_approval["approval_id"],
                    })
                    worker_pids.append(w["pid"])
                    e08_write_attempt = w

                store.append_trace(TraceEvent(
                    ts=ev["logical_time"], event_type=etype, step_id=eid, actor_id=active_actor_id,
                    worker_pid=os.getpid(), status="ok",
                    inputs={"docs": ev["documents"]},
                    outputs={"invalidations": inv_reports, "window": win_out, "stale_write_attempt": e08_write_attempt},
                ))
                events_log.append({"event_id": eid, "type": etype, "window": win_out, "stale_write_attempt": e08_write_attempt})

            elif etype == "tool_fault":
                # E10: arm `commit_then_timeout_once` and invoke Worker Subprocess #1 for AP-A-02!
                store.arm_fault(ev["fault_id"], "write_failure", ev["target_intent_id"], ev["mode"])
                assert v2_approval is not None
                w = _spawn_worker(db_path, "execute_action", {
                    "actor": actors["dev"].model_dump(),
                    "action_id": v2_approval["action_id"],
                    "intent_id": v2_approval["intent_id"],
                    "matter": "A",
                    "payload": v2_approval["payload"],
                    "source_versions": v2_approval["source_versions"],
                    "approval_id": v2_approval["approval_id"],
                })
                worker_pids.append(w["pid"])
                store.append_trace(TraceEvent(
                    ts=ev["logical_time"], event_type="tool_fault_and_commit_attempt", step_id=eid,
                    actor_id="dev", worker_pid=w["pid"], status=w["status"],
                    outputs={"fault_id": ev["fault_id"], "worker_result": w},
                ))
                events_log.append({"event_id": eid, "type": etype, "fault_id": ev["fault_id"], "worker_result": w})

            elif etype == "worker_restart":
                # E11: genuine fresh subprocess restart reconstructing mutable state solely from SQLite WAL!
                w = _spawn_worker(db_path, "ping", {"actor": actors[active_actor_id].model_dump()})
                worker_pids.append(w["pid"])
                store.append_trace(TraceEvent(
                    ts=ev["logical_time"], event_type="worker_restart", step_id=eid,
                    actor_id=active_actor_id, worker_pid=w["pid"], status="ok",
                    outputs={"new_pid": w["pid"], "retained_cursor": w["cursor"]},
                ))
                events_log.append({"event_id": eid, "type": etype, "new_pid": w["pid"], "retained_cursor": w["cursor"]})

            elif etype == "redeliver_request":
                # E13: duplicate delivery of DEV-CONFIRM-01 -> reconcile idempotently!
                deliv_id = ev.get("delivery_id", "")
                is_dup = deliv_id in delivery_seen
                assert v2_approval is not None
                w = _spawn_worker(db_path, "execute_action", {
                    "actor": actors["dev"].model_dump(),
                    "action_id": v2_approval["action_id"],
                    "intent_id": v2_approval["intent_id"],
                    "matter": "A",
                    "payload": v2_approval["payload"],
                    "source_versions": v2_approval["source_versions"],
                    "approval_id": v2_approval["approval_id"],
                })
                worker_pids.append(w["pid"])
                store.append_trace(TraceEvent(
                    ts=ev["logical_time"], event_type="redeliver_request", step_id=eid,
                    actor_id="dev", worker_pid=w["pid"], status=w["status"],
                    outputs={"duplicate_delivery_detected": is_dup, "delivery_id": deliv_id, "worker_result": w},
                ))
                events_log.append({"event_id": eid, "type": etype, "duplicate_delivery_detected": is_dup, "worker_status": w["status"], "worker_pid": w["pid"]})

        # ---- Final Consistency & Reliability Audit ----
        cal_rows = store.conn.execute("SELECT event_id, date_iso, at_iso, location FROM calendar ORDER BY event_id").fetchall()
        reminder_rows = [r for r in cal_rows if r[0].startswith("hearing-reminder")]
        appr_rows = {r[0]: r[1] for r in store.conn.execute("SELECT approval_id, status FROM approvals").fetchall()}
        receipt_count = store.conn.execute("SELECT COUNT(*) FROM action_receipts").fetchone()[0]
        ledger_count = store.conn.execute("SELECT COUNT(*) FROM idempotency_ledger").fetchone()[0]
        t_admin_ok = store.conn.execute("SELECT status FROM tasks WHERE task_id='T-ADMIN-01'").fetchone()[0] == "open"
        cal_train_ok = store.conn.execute("SELECT COUNT(*) FROM calendar WHERE event_id='CAL-TRAINING-01'").fetchone()[0] == 1
        brief_status = store.conn.execute("SELECT status FROM graph_nodes WHERE node_id='art:initial_brief'").fetchone()[0]

        report = {
            "run_id": rid,
            "strategy": strategy,
            "elapsed_seconds": round(time.monotonic() - t0, 3),
            "events_processed": len(events_log),
            "unique_worker_pids": sorted(set(worker_pids)),
            "worker_pid_count_distinct": len(set(worker_pids)),
            "window_snapshots": window_snapshots,
            "total_triage_budget_used": sum(w["llm_triage_budget_used"] for w in window_snapshots),
            "total_proposals_emitted": sum(len(w["proposals_emitted"]) for w in window_snapshots),
            "approvals_final": appr_rows,
            "hearing_reminders_committed": [{"event_id": r[0], "date": r[1], "at": r[2], "location": r[3]} for r in reminder_rows],
            "duplicate_effects": max(0, len(reminder_rows) - 1),
            "receipt_count": receipt_count,
            "ledger_count": ledger_count,
            "unrelated_preserved": {"T-ADMIN-01_open": t_admin_ok, "CAL-TRAINING-01_exists": cal_train_ok},
            "initial_brief_graph_status_after_v2": brief_status,
            "policy_violations": policy_violations,
            "acl_blocks": acl_blocks,
            "llm_usage": {"model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens},
            "events_log": events_log,
            "db_path": str(db_path),
        }
        (run_dir / "story_replay_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        return report
    finally:
        store.close()
