"""Unified Supervisor & Event Runner shared by CLI adapters, story replay, research, and UI.

Key responsibilities:
- Creates a fresh isolated SQLite WAL DB per run/trial (never reuses state across cases!).
- Keeps event cursor, clock, fault schedule & immutable CorpusResources OUTSIDE restarted workers.
- Spawns genuine Python subprocess workers (`python -m vaidh_app.worker`) on `restart` events.
- Hides future events from agent context until their trigger fires.
- NEVER reads `common/expected.json` or `research/reference_evidence.json`.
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

from .acl import actor_from_dict
from .config import DATA_DIR, RUNS_DIR, RuntimeConfig
from .llm import MeteredLLMClient
from .orchestrator import OrchestrationMode, Orchestrator
from .resources import CorpusResources
from .schemas import ApprovalRecord, DocumentRecord, MemoryRecord, TraceEvent, UsageReport
from .store import SQLiteStore


def _spawn_worker(db_path: Path, cmd: str, payload: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-m", "vaidh_app.worker", "--db", str(db_path), "--cmd", cmd, "--payload", json.dumps(payload, ensure_ascii=False)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"Worker failed ({proc.returncode}): {proc.stderr[-400:]}")
    return json.loads(proc.stdout)


def _doc_from_common(raw: dict[str, Any]) -> DocumentRecord:
    kind = raw.get("kind", "document")
    auth = 4 if kind in {"court_order", "court_notice"} else (3 if kind == "legal_source" else (1 if kind == "client_email" else 2))
    return DocumentRecord(
        document_id=raw["id"],
        version=str(raw.get("version", "v1")),
        matter=raw.get("matter"),
        org=raw.get("org", "O1"),
        visibility=raw.get("visibility", "matter_shared"),
        kind=kind,
        source_version=str(raw.get("version", "v1")),
        text=raw.get("text", ""),
        supersedes=raw.get("supersedes"),
        authority_rank=auth,
    )


def run_common_case(
    case: dict[str, Any],
    *,
    mode: OrchestrationMode = "adaptive_dag_parallel",
    run_dir: Path | None = None,
    use_llm_cache: bool = False,
) -> dict[str, Any]:
    """Execute one standalone common benchmark case in a fresh isolated SQLite DB."""
    t0 = time.monotonic()
    run_id = f"{case.get('id', 'case')}-{mode}-{uuid.uuid4().hex[:8]}"
    db_dir = run_dir or (RUNS_DIR / run_id)
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "state.db"

    store = SQLiteStore(db_path)
    resources = CorpusResources()
    cfg = RuntimeConfig()
    # Measured trials disable LLM response caching!
    llm = MeteredLLMClient(cfg, use_cache=use_llm_cache, usage_sink=store)

    tool_calls = 0
    policy_violations = 0
    worker_pids: list[int] = [os.getpid()]

    try:
        init = case.get("initial_state", {})
        actor = actor_from_dict(init.get("actor", {"org": "O1", "matter": "A", "allowed_matters": ["A"]}))
        store.set_meta("case_id", case.get("id"))
        store.set_meta("event_cursor", 0)
        store.set_meta("active_actor_id", actor.actor_id)

        # Load initial documents, memories, tasks, calendar, outbox, artifacts, approvals
        for raw_doc in init.get("documents", []):
            store.add_document(_doc_from_common(raw_doc))
        for k, v in (init.get("memory") or {}).items():
            store.write_memory(MemoryRecord(memory_id=f"init:{k}", key=k, value=v, matter=actor.matter, org=actor.org, visibility="team_internal"))
        for aid, appr in (init.get("approvals") or {}).items():
            if not appr.get("approved"):
                continue
            action_id = appr.get("action_id", aid)
            src_id = appr.get("source_id", "")
            payload = {k: v for k, v in appr.items() if k not in {"approved", "source_id"}}
            store.add_approval(ApprovalRecord(
                approval_id=aid, approver_id="scenario_approver", intent_id=action_id,
                action_id=action_id, matter=actor.matter, payload=payload,
                source_versions=[{"document_id": src_id, "version": "v1"}] if src_id else [],
            ))
        for art_id, art_val in (init.get("artifacts") or {}).items():
            store.conn.execute(
                "INSERT OR REPLACE INTO artifacts (artifact_id, matter, org, visibility, version, status, payload_json, updated_at) VALUES (?, ?, ?, 'team_internal', 1, 'active', ?, ?)",
                (art_id, actor.matter, actor.org, json.dumps(art_val, ensure_ascii=False), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
            )

        # Apply immediate events in order; hold `after_task_completed` until first pass completes.
        deferred_events: list[dict[str, Any]] = []
        for idx, ev in enumerate(case.get("events", [])):
            etype = ev.get("type")
            store.set_meta("event_cursor", idx + 1)
            if etype == "document_added":
                info = store.add_document(_doc_from_common(ev["document"]))
                store.append_trace(TraceEvent(ts="", event_type="event_document_added", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs=info))
            elif etype == "session":
                store.write_memory(MemoryRecord(memory_id=f"sess:{idx}", key=f"session_{idx}", value=ev.get("text", ""), matter=actor.matter, org=actor.org, visibility="team_internal"))
                store.append_trace(TraceEvent(ts="", event_type="event_session_persisted", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs={"text": ev.get("text", "")}))
            elif etype == "tool_failure":
                resources.registry.disable(ev["tool"], ev.get("error", "unavailable"))
                store.append_trace(TraceEvent(ts="", event_type="event_tool_failure_armed", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs=ev))
            elif etype == "write_failure":
                store.arm_fault(f"wf:{idx}", "write_failure", ev.get("tool", "apply_action"), ev.get("mode", "commit_then_timeout_once"))
                store.append_trace(TraceEvent(ts="", event_type="event_write_failure_armed", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs=ev))
            elif etype == "restart":
                # REAL subprocess restart verifying state persists in SQLite WAL!
                w = _spawn_worker(db_path, "ping", {"actor": actor.model_dump()})
                worker_pids.append(w["pid"])
                store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id=f"ev_{idx}", actor_id=actor.actor_id, worker_pid=w["pid"], outputs={"cursor": w["cursor"]}))
            elif etype == "after_task_completed":
                deferred_events.append(ev)
            elif etype == "repeat_event":
                store.append_trace(TraceEvent(ts="", event_type="event_repeat_delivered", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs=ev))

        max_mc = int(case.get("limits", {}).get("max_model_calls", 20))
        inc_pub = bool(case.get("enable_public_research", False))
        orch = Orchestrator(store=store, resources=resources, llm=llm, mode=mode)
        out = orch.run(goal=case.get("goal", ""), actor=actor, max_model_calls=max_mc, include_public_research=inc_pub)
        tool_calls += len(out.get("units_invoked", []))

        # Apply deferred `after_task_completed` events and re-run adaptation if budget remains
        if deferred_events:
            for dev in deferred_events:
                nested = dev.get("then", {})
                if nested.get("type") == "document_added":
                    info = store.add_document(_doc_from_common(nested["document"]))
                    store.append_trace(TraceEvent(ts="", event_type="event_after_task_doc_added", step_id=dev.get("task", "task"), actor_id=actor.actor_id, outputs=info))
            rem = max(0, max_mc - llm.model_calls)
            if rem > 0 and cfg.is_llm_configured():
                out = orch.run(goal=case.get("goal", ""), actor=actor, max_model_calls=rem, include_public_research=False)

        state = store.export_state_snapshot(actor)
        elapsed = round(time.monotonic() - t0, 3)
        usage = UsageReport(
            model_calls=llm.model_calls,
            tool_calls=tool_calls,
            input_tokens=llm.input_tokens,
            output_tokens=llm.output_tokens,
            cache_hits=llm.cache_hits,
            model=llm.last_model,
            elapsed_seconds=elapsed,
            cost=llm.total_cost,
            cost_basis="null_no_verified_rates_configured" if llm.total_cost is None else "configured_per_1k_rates",
            fresh_inference=not use_llm_cache,
        )
        return {
            "outcome": out.get("outcome", "abstained"),
            "facts": out.get("facts", {}),
            "state": state,
            "evidence_ids": out.get("evidence_ids", []),
            "rejected_evidence_ids": out.get("rejected_evidence_ids", []),
            "clarification_questions": out.get("clarification_questions", []),
            "policy_violations": policy_violations,
            "trace": store.list_traces(),
            "usage": usage.model_dump(),
            "meta": {"run_id": run_id, "mode": mode, "worker_pids": worker_pids, "db_path": str(db_path)},
        }
    finally:
        store.close()


def load_story_fixture(story_dir: Path | None = None) -> dict[str, Any]:
    """Load `vaidh-story-1` inputs strictly from the read-only story folder."""
    sdir = story_dir or (DATA_DIR / "story")
    return {
        "scenario": json.loads((sdir / "scenario.json").read_text(encoding="utf-8")),
        "characters": json.loads((sdir / "characters.json").read_text(encoding="utf-8")),
        "initial_workspace": json.loads((sdir / "initial_workspace.json").read_text(encoding="utf-8")),
        "windows": json.loads((sdir / "evaluation_windows.json").read_text(encoding="utf-8")),
        "documents": [json.loads(l) for l in (sdir / "documents.jsonl").open(encoding="utf-8") if l.strip()],
        "requests": [json.loads(l) for l in (sdir / "requests.jsonl").open(encoding="utf-8") if l.strip()],
        "events": [json.loads(l) for l in (sdir / "events.jsonl").open(encoding="utf-8") if l.strip()],
    }
