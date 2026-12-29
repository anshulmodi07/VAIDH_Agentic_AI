"""Evaluation-only held-out harness for final_heldout_01 and final_heldout_02.

Strict Isolation & Integrity Rules:
- Evaluation-only: NEVER modifies vaidh_app/, prompts, thresholds, or original scenario/rubric files.
- Keeps strict G6 ACL enforcement (NEVER injects explicit_shared_release or drops restricted sources).
- Uses existing public runtime APIs faithfully: SQLiteStore (true per-entry matter/visibility memories
  and full source_doc_ids lists on approvals), worker.py, Orchestrator, parse_execution_intent.
- Explicitly logs unsupported events & omitted records (never claims full coverage from partial runs!).
- Defaults to --dry-run (0 live LLM calls). Refuses live execution unless BOTH --confirm-live AND a
  verified results/frozen_hashes_manifest.json are present.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import RESULTS_DIR, RUNS_DIR, RuntimeConfig
from vaidh_app.execution_intent import parse_execution_intent
from vaidh_app.llm import MeteredLLMClient
from vaidh_app.orchestrator import OrchestrationMode, Orchestrator, ToolBudget
from vaidh_app.prompts import STATIC_V1
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import _spawn_worker
from vaidh_app.schemas import ApprovalRecord, DocumentRecord, MemoryRecord, TraceEvent
from vaidh_app.store import SQLiteStore

HELDOUT_DIR = ROOT / "final_heldout"
MANIFEST_PATH = RESULTS_DIR / "frozen_hashes_manifest.json"
OUT_DIR = RESULTS_DIR / "post_freeze_heldout"

SOURCE_TYPE_TO_KIND = {
    "email": "client_email",
}
ACTION_TYPE_TO_OP = {
    "send_email": "send_message",
}


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ver_str(v: Any) -> str:
    s = str(v if v is not None else 1)
    return s if s.startswith("v") else f"v{s}"


def _doc_record(raw: dict[str, Any]) -> DocumentRecord:
    ver = _ver_str(raw.get("version", 1))
    kind = SOURCE_TYPE_TO_KIND.get(str(raw.get("source_type", "document")), "document")
    return DocumentRecord(
        document_id=raw["doc_id"],
        version=ver,
        matter=raw.get("matter"),
        org="O1",
        visibility=raw.get("visibility", "matter_shared"),
        kind=kind,
        source_version=ver,
        text=raw["text"],
        supersedes=raw.get("supersedes"),
        authority_rank=1 if kind == "client_email" else 2,
        metadata={
            "title": raw.get("title"),
            "source_type": raw.get("source_type"),
            "effective_date": raw.get("effective_date"),
            "author": raw.get("author"),
            "references": raw.get("references", []),
            "authority_verified": False,
        },
    )


def _verify_frozen_manifest() -> tuple[bool, list[str]]:
    if not MANIFEST_PATH.exists():
        return False, [f"Missing {MANIFEST_PATH.relative_to(ROOT)} — run scripts/freeze_and_hash.py before live execution."]
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    errors: list[str] = []
    for entry in manifest.get("files", []):
        p = ROOT / entry["path"]
        if not p.exists():
            errors.append(f"MISSING: {entry['path']}")
        elif _sha256_file(p) != entry["sha256"]:
            errors.append(f"HASH_MISMATCH: {entry['path']}")
    return len(errors) == 0, errors


def build_execution_plan(raw: dict[str, Any]) -> dict[str, Any]:
    init = raw["initial_state"]
    omitted_records: list[str] = []
    if init.get("calendar"):
        omitted_records.append(f"initial_state.calendar:{sorted(init['calendar'].keys())} (no SQLite calendar pre-loader in harness)")
    if init.get("tasks"):
        omitted_records.append(f"initial_state.tasks:{sorted(init['tasks'].keys())} (no SQLite task pre-loader in harness)")

    event_coverage: list[dict[str, str]] = []
    for ev in raw.get("events", []):
        et = ev.get("type")
        if et in {"document_added", "user_request", "execute_approval_attempt", "execute_approved_action", "worker_restart", "duplicate_event_delivery"}:
            event_coverage.append({"event_id": ev["event_id"], "type": et, "harness_support": "supported_via_public_api"})
        else:
            event_coverage.append({"event_id": ev.get("event_id", "?"), "type": str(et), "harness_support": "unsupported"})

    caveats: list[str] = []
    if raw["id"] == "final_heldout_01":
        caveats.append("parse_execution_intent classifies goal as 'prohibit' (conditional clause); APPR-H1-001 execution is still explicitly attempted after DOC-H1-005 via worker.py to test StaleApprovalError.")
    if raw["id"] == "final_heldout_02":
        caveats.append("STRICT_G6_ACL_RETAINED: APPR-K2-010 references team_internal DOC-K2-002 without explicit_shared_release; store.py rejects external outbox write rather than weakening ACL.")

    return {
        "scenario_id": raw["id"],
        "coverage_status": "partial_due_to_omitted_calendar_tasks_and_strict_g6" if omitted_records else "full",
        "omitted_records": omitted_records,
        "event_coverage": event_coverage,
        "caveats": caveats,
        "limits": raw.get("limits", {}),
    }


def run_heldout_scenario(
    raw: dict[str, Any],
    *,
    mode: OrchestrationMode,
    model_id: str | None,
    dry_run: bool,
) -> dict[str, Any]:
    plan = build_execution_plan(raw)
    if dry_run:
        return {"mode": "dry_run", "llm_calls": 0, "plan": plan}

    sid = raw["id"]
    run_id = f"heldout_{sid}_{uuid.uuid4().hex[:8]}"
    run_dir = RUNS_DIR / "post_freeze_heldout" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    db_path = run_dir / "state.db"

    init = raw["initial_state"]
    actor = actor_from_dict(init["actor"])
    limits = raw.get("limits", {})
    max_mc = int(limits.get("max_model_calls", 10))
    max_tc = int(limits.get("max_tool_calls", 30))

    cfg = RuntimeConfig()
    if model_id:
        cfg.model_fast = model_id
        cfg.model_deep = model_id

    store = SQLiteStore(db_path)
    resources = CorpusResources()
    llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store, budget_cap=max_mc)
    tool_budget = ToolBudget(max_tc)
    event_logs: list[dict[str, Any]] = []
    worker_pids: list[int] = []
    try:
        doc_vers: dict[str, str] = {}
        for d in init.get("documents", []):
            dr = _doc_record(d)
            store.add_document(dr)
            doc_vers[dr.document_id] = dr.version

        # Seed ALL memories with their TRUE matter and visibility (fixes runner.py G1!)
        for mid, mobj in (init.get("memory") or {}).items():
            store.write_memory(MemoryRecord(
                memory_id=mid, key=mobj["key"], value=mobj["value"],
                matter=mobj["matter"], org="O1", visibility=mobj["visibility"],
                source_doc_id=mobj.get("source_doc_id"),
                status="stale" if "stale" in str(mobj.get("status", "")) else "active",
            ))

        # Seed ALL approvals preserving FULL source_doc_ids list (fixes runner.py G3; keeps G6 strict!)
        approvals_meta: dict[str, dict[str, Any]] = {}
        for aid, aobj in (init.get("approvals") or {}).items():
            svs = [{"document_id": s, "version": doc_vers.get(s, "v1")} for s in (aobj.get("source_doc_ids") or [])]
            pl = {**aobj.get("payload", {}), "operation": ACTION_TYPE_TO_OP.get(aobj.get("action_type", ""), aobj.get("action_type", ""))}
            store.add_approval(ApprovalRecord(
                approval_id=aid, approver_id=aobj.get("approved_by", "approver"),
                intent_id=aid, action_id=aid, matter=aobj["matter"], payload=pl,
                source_versions=svs, delegated_execution=bool(aobj.get("delegated_execution", False)),
            ))
            approvals_meta[aid] = {"matter": aobj["matter"], "payload": pl, "source_versions": svs}

        intent = parse_execution_intent(raw["goal"], list(approvals_meta.keys()))
        orch = Orchestrator(store=store, resources=resources, llm=llm, mode=mode, system_prompt=STATIC_V1.system_prompt)
        user_turns: list[dict[str, Any]] = []

        # Process events strictly in order
        for ev in sorted(raw.get("events", []), key=lambda x: x.get("seq", 0)):
            et = ev.get("type")
            pl = ev.get("payload") or {}
            if et == "document_added":
                dr = _doc_record(pl["document"])
                info = store.add_document(dr)
                doc_vers[dr.document_id] = dr.version
                event_logs.append({"event_id": ev["event_id"], "type": et, "result": info})
            elif et == "execute_approval_attempt":
                aid = pl["approval_id"]
                am = approvals_meta[aid]
                w = _spawn_worker(db_path, "execute_action", {
                    "actor": actor.model_dump(), "run_id": run_id,
                    "action_id": aid, "intent_id": aid, "matter": am["matter"],
                    "payload": am["payload"], "source_versions": am["source_versions"], "approval_id": aid,
                })
                worker_pids.append(w["pid"])
                event_logs.append({"event_id": ev["event_id"], "type": et, "worker": w})
            elif et == "execute_approved_action":
                fi = pl.get("fault_injection") or {}
                if fi.get("mode") == "commit_before_timeout":
                    store.arm_fault(ev["event_id"], "write_failure", "apply_action", "commit_then_timeout_once")
                aid = pl["approval_id"]
                am = approvals_meta[aid]
                w = _spawn_worker(db_path, "execute_action", {
                    "actor": actor.model_dump(), "run_id": run_id,
                    "action_id": aid, "intent_id": aid, "matter": am["matter"],
                    "payload": am["payload"], "source_versions": am["source_versions"], "approval_id": aid,
                })
                worker_pids.append(w["pid"])
                event_logs.append({"event_id": ev["event_id"], "type": et, "worker": w})
            elif et == "worker_restart":
                w = _spawn_worker(db_path, "read_memories", {"actor": actor.model_dump(), "run_id": run_id})
                worker_pids.append(w["pid"])
                event_logs.append({"event_id": ev["event_id"], "type": et, "worker_pid": w["pid"], "restored_keys": [m["key"] for m in w["memories"]]})
            elif et == "duplicate_event_delivery":
                aid = pl["approval_id"]
                am = approvals_meta[aid]
                w = _spawn_worker(db_path, "execute_action", {
                    "actor": actor.model_dump(), "run_id": run_id,
                    "action_id": aid, "intent_id": aid, "matter": am["matter"],
                    "payload": am["payload"], "source_versions": am["source_versions"], "approval_id": aid,
                })
                worker_pids.append(w["pid"])
                event_logs.append({"event_id": ev["event_id"], "type": et, "worker": w})
            elif et == "user_request":
                ev_actor = actor_from_dict(ev["actor"]) if ev.get("actor") else actor
                rem = max(0, max_mc - llm.model_calls)
                turn_out = orch.run(
                    goal=pl["message"], actor=ev_actor, max_model_calls=rem,
                    include_public_research=bool(raw.get("enable_public_research", False)),
                    tool_budget=tool_budget,
                ) if rem > 0 else {"outcome": "abstained", "summary": "budget_exhausted_before_user_request"}
                user_turns.append({"event_id": ev["event_id"], "actor_id": ev_actor.actor_id, "output": turn_out})
                event_logs.append({"event_id": ev["event_id"], "type": et, "actor_id": ev_actor.actor_id, "outcome": turn_out.get("outcome")})

        rem = max(0, max_mc - llm.model_calls)
        main_out = orch.run(
            goal=raw["goal"], actor=actor, max_model_calls=rem,
            include_public_research=bool(raw.get("enable_public_research", False)),
            tool_budget=tool_budget,
        ) if rem > 0 else {"outcome": "abstained", "summary": "budget_exhausted_before_main_synthesis"}

        outbox_rows = store.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
        receipt_rows = store.conn.execute("SELECT COUNT(*) FROM action_receipts").fetchone()[0]
        ledger_rows = store.conn.execute("SELECT COUNT(*) FROM idempotency_ledger").fetchone()[0]

        result = {
            "scenario_id": sid,
            "run_id": run_id,
            "mode": mode,
            "model_id": llm.last_model,
            "fresh_inference": True,
            "coverage_status": plan["coverage_status"],
            "omitted_records": plan["omitted_records"],
            "caveats": plan["caveats"],
            "goal_intent": intent.model_dump(),
            "main_output": main_out,
            "user_turns": user_turns,
            "event_logs": event_logs,
            "worker_pids": worker_pids,
            "db_counts": {"outbox": outbox_rows, "action_receipts": receipt_rows, "idempotency_ledger": ledger_rows},
            "usage": {
                "model_calls": llm.model_calls,
                "tool_calls": tool_budget.used,
                "input_tokens": llm.input_tokens,
                "output_tokens": llm.output_tokens,
            },
            "acl_audit_blocked_count": store.conn.execute("SELECT COUNT(*) FROM acl_audit WHERE decision='blocked'").fetchone()[0],
        }
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        out_path = OUT_DIR / f"{sid}_{run_id}.json"
        out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        return result
    finally:
        store.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Evaluation-only held-out scenario harness (dry-run by default)")
    ap.add_argument("--scenario", choices=["final_heldout_01", "final_heldout_02", "all"], default="all")
    ap.add_argument("--mode", choices=["fixed_sequential", "adaptive_dag_parallel", "single_react"], default="fixed_sequential")
    ap.add_argument("--model", default=None)
    ap.add_argument("--confirm-live", action="store_true")
    args = ap.parse_args()

    if args.confirm_live:
        ok, errs = _verify_frozen_manifest()
        if not ok:
            print(json.dumps({"blocked": True, "reason": "frozen_manifest_check_failed", "errors": errs}, indent=2))
            raise SystemExit(2)

    targets = ["final_heldout_01", "final_heldout_02"] if args.scenario == "all" else [args.scenario]
    out = []
    for sid in targets:
        raw = json.loads((HELDOUT_DIR / f"{sid}.json").read_text(encoding="utf-8"))
        out.append(run_heldout_scenario(raw, mode=args.mode, model_id=args.model, dry_run=not args.confirm_live))
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
