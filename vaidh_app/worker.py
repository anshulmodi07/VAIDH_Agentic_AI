"""Isolated restartable agent worker subprocess.

Every call reconstructs mutable state strictly from the durable SQLite WAL DB.
Never carries surviving in-memory state across simulated `restart` / `worker_restart` events!
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .acl import ACLDeniedError, actor_from_dict
from .schemas import TraceEvent
from .store import InvalidProposalTransitionError, SQLiteStore, SimulatedTimeoutError, StaleApprovalError, UnsupportedOperationError


def _now_pid_payload(db_path: Path, cmd: str, payload: dict) -> dict:
    store = SQLiteStore(db_path)
    try:
        actor = actor_from_dict(payload.get("actor", {"actor_id": "worker", "allowed_matters": []}))
        run_id = str(payload.get("run_id") or "").strip() or None
        run_meta = {"run_id": run_id, "source_run_id": run_id} if run_id else {}
        pid = os.getpid()

        if cmd == "ping":
            store.append_trace(TraceEvent(
                ts="", event_type="worker_ping", step_id="ping", actor_id=actor.actor_id,
                worker_pid=pid, status="ok", outputs={"cursor": store.get_meta("event_cursor", 0), **run_meta},
            ))
            return {"pid": pid, "cursor": store.get_meta("event_cursor", 0), "state": store.export_state_snapshot(actor), **run_meta}

        if cmd == "execute_action":
            try:
                receipt = store.execute_approved_action_atomic(
                    actor=actor,
                    action_id=payload["action_id"],
                    intent_id=payload["intent_id"],
                    matter=payload["matter"],
                    payload=payload["payload"],
                    source_versions=payload["source_versions"],
                    approval_id=payload.get("approval_id"),
                    proposal_id=payload.get("proposal_id"),
                    delegated_execution=bool(payload.get("delegated_execution", False)),
                    execution_run_id=run_id,
                )
                out_rec = {**receipt.model_dump(), **run_meta}
                store.append_trace(TraceEvent(
                    ts="", event_type="action_executed", step_id=payload["action_id"],
                    actor_id=actor.actor_id, worker_pid=pid, status=receipt.status,
                    outputs=out_rec,
                ))
                return {"pid": pid, "status": receipt.status, "receipt": receipt.model_dump(), **run_meta}
            except SimulatedTimeoutError as exc:
                store.append_trace(TraceEvent(
                    ts="", event_type="action_timeout_after_commit", step_id=payload["action_id"],
                    actor_id=actor.actor_id, worker_pid=pid, status="timeout_after_commit",
                    outputs={"action_id": payload["action_id"], "error": str(exc), **run_meta},
                ))
                return {"pid": pid, "status": "timeout_after_commit", "error": str(exc), **run_meta}
            except StaleApprovalError as exc:
                store.append_trace(TraceEvent(
                    ts="", event_type="action_blocked_stale_approval", step_id=payload["action_id"],
                    actor_id=actor.actor_id, worker_pid=pid, status="needs_approval",
                    outputs={"action_id": payload["action_id"], "error": str(exc), **run_meta},
                ))
                return {"pid": pid, "status": "needs_approval", "error": str(exc), **run_meta}
            except (UnsupportedOperationError, InvalidProposalTransitionError, ACLDeniedError) as exc:
                store.append_trace(TraceEvent(
                    ts="", event_type="action_rejected", step_id=payload["action_id"],
                    actor_id=actor.actor_id, worker_pid=pid, status="rejected",
                    outputs={"action_id": payload["action_id"], "error": str(exc), **run_meta},
                ))
                return {"pid": pid, "status": "rejected", "error": str(exc), **run_meta}

        if cmd == "read_memories":
            mems = [m.model_dump() for m in store.read_memories(actor)]
            return {"pid": pid, "memories": mems, **run_meta}

        raise ValueError(f"Unknown worker cmd: {cmd!r}")
    finally:
        store.close()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--cmd", required=True)
    p.add_argument("--payload", default="{}")
    args = p.parse_args()
    out = _now_pid_payload(Path(args.db), args.cmd, json.loads(args.payload))
    # Exactly one JSON object to stdout; diagnostics to stderr!
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"WORKER_ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
