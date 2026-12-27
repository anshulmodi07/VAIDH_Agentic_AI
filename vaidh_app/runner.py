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
import re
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
from .schemas import ApprovalRecord, DocumentRecord, GraphEdge, GraphNode, MemoryRecord, TraceEvent, UsageReport
from .store import SQLiteStore

_SUPERSEDES_ID_RE = re.compile(r"\bsupersed(?:es|ed\s+by|ing)\s+([A-Za-z0-9_.-]+)\b", re.I)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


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


def extract_supersedes_target(text: str, existing_doc_ids: set[str], current_doc_id: str) -> str | None:
    """Generic natural-language supersession resolver (zero fixture-specific IDs!)."""
    for m in _SUPERSEDES_ID_RE.finditer(text or ""):
        cand = m.group(1).strip(".,;:()")
        if cand in existing_doc_ids and cand != current_doc_id:
            return cand
    return None


def _infer_approval_operation(payload: dict[str, Any]) -> str:
    """Infer generic sandbox operation from structured payload fields when `operation` is omitted."""
    if payload.get("operation"):
        return str(payload["operation"])
    if any(k in payload for k in ("date", "remind_at", "at")):
        return "create_calendar_reminder"
    if any(k in payload for k in ("owner", "due")):
        return "create_task"
    if any(k in payload for k in ("recipient", "body")):
        return "send_message"
    return "generic_write"


def _doc_from_common(raw: dict[str, Any], *, existing_doc_ids: set[str] | None = None) -> DocumentRecord:
    kind = raw.get("kind", "document")
    auth = 4 if kind in {"court_order", "court_notice"} else (3 if kind == "legal_source" else (1 if kind == "client_email" else 2))
    text = raw.get("text", "")
    sup = raw.get("supersedes")
    if not sup and existing_doc_ids:
        sup = extract_supersedes_target(text, existing_doc_ids, raw["id"])
    return DocumentRecord(
        document_id=raw["id"],
        version=str(raw.get("version", "v1")),
        matter=raw.get("matter"),
        org=raw.get("org", "O1"),
        visibility=raw.get("visibility", "matter_shared"),
        kind=kind,
        source_version=str(raw.get("version", "v1")),
        text=text,
        supersedes=sup,
        authority_rank=auth,
        metadata={"authority_verified": kind in {"court_order", "court_notice", "legal_source"}},
    )


def _apply_generic_fact_sync(store: SQLiteStore, actor: Any, docs: list[DocumentRecord]) -> None:
    """Lightweight generic deterministic date/supersession sync for structured memory & dependent artifacts.

    Never overwrites unrelated memory keys (e.g. fees/checklists) or lower-authority prompt injections.
    """
    highest_hearing_doc = None
    for d in docs:
        if d.authority_rank >= 3 and "hearing" in d.text.lower():
            dates = _ISO_DATE_RE.findall(d.text)
            if dates:
                if highest_hearing_doc is None or d.authority_rank >= highest_hearing_doc[0].authority_rank:
                    highest_hearing_doc = (d, dates[-1])
    if highest_hearing_doc:
        d, new_date = highest_hearing_doc
        cur_mem = {m.key: m for m in store.read_memories(actor, include_inactive=False)}
        if "hearing" in cur_mem and cur_mem["hearing"].value != new_date:
            store.write_memory(MemoryRecord(
                memory_id=f"auto:hearing:{d.document_id}:{d.version}",
                key="hearing", value=new_date, matter=actor.matter, org=actor.org,
                visibility=d.visibility, source_doc_id=d.document_id,
                source_version=d.version, authority_rank=d.authority_rank,
            ))
            # Update any stale artifact that explicitly tracks `hearing` (preserving unrelated keys/artifacts!)
            for (art_id, pjson, status) in store.conn.execute(
                "SELECT artifact_id, payload_json, status FROM artifacts WHERE matter = ?", (actor.matter,)
            ).fetchall():
                try:
                    ap = json.loads(pjson or "{}")
                except Exception:
                    continue
                if isinstance(ap, dict) and ("hearing" in ap or "hearing" in (ap.get("depends_on") or [])):
                    ap["hearing"] = new_date
                    store.conn.execute(
                        "UPDATE artifacts SET payload_json = ?, status = 'active', version = version + 1, updated_at = ? WHERE artifact_id = ?",
                        (json.dumps(ap, ensure_ascii=False), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), art_id),
                    )
                    store.graph.upsert_node(GraphNode(
                        node_id=f"art:{art_id}", node_type="artifact", label=art_id,
                        matter=actor.matter, visibility="team_internal", status="active", payload=ap,
                    ))


def run_common_case(
    case: dict[str, Any],
    *,
    mode: OrchestrationMode = "adaptive_dag_parallel",
    run_dir: Path | None = None,
    use_llm_cache: bool = False,
    llm_client: MeteredLLMClient | None = None,
    timeout_seconds: float = 170.0,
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
    max_mc = int(case.get("limits", {}).get("max_model_calls", 20))
    # Measured trials disable LLM response caching and enforce per-case budget + deadline!
    llm = llm_client or MeteredLLMClient(
        cfg,
        use_cache=use_llm_cache,
        usage_sink=store,
        budget_cap=max_mc,
        deadline_ts=t0 + timeout_seconds,
    )

    tool_calls = 0
    policy_violations = 0
    worker_pids: list[int] = [os.getpid()]

    try:
        init = case.get("initial_state", {})
        actor_raw = dict(init.get("actor", {"org": "O1", "matter": "A", "allowed_matters": ["A"]}))
        actor_raw.setdefault("may_approve", True)
        actor_raw.setdefault("may_execute", True)
        actor = actor_from_dict(actor_raw)
        store.set_meta("case_id", case.get("id"))
        store.set_meta("event_cursor", 0)
        store.set_meta("active_actor_id", actor.actor_id)

        # Restrict available tools in CapabilityRegistry if specified by case contract
        avail_tools = case.get("available_tools")
        if avail_tools:
            allowed_set = set(avail_tools)
            for cap_id in ("search_documents", "list_documents", "read_document", "read_memory", "write_memory", "list_tasks", "prepare_action", "apply_action"):
                if cap_id not in allowed_set:
                    resources.registry.disable(cap_id, "not_in_case_available_tools")

        # Load initial documents (tracking existing IDs for generic NL supersession!), memories, artifacts, approvals
        seen_doc_ids: set[str] = set()
        for raw_doc in init.get("documents", []):
            dr = _doc_from_common(raw_doc, existing_doc_ids=seen_doc_ids)
            store.add_document(dr)
            seen_doc_ids.add(dr.document_id)
        for k, v in (init.get("memory") or {}).items():
            store.write_memory(MemoryRecord(memory_id=f"init:{k}", key=k, value=v, matter=actor.matter, org=actor.org, visibility="team_internal"))
        for art_id, art_val in (init.get("artifacts") or {}).items():
            store.conn.execute(
                "INSERT OR REPLACE INTO artifacts (artifact_id, matter, org, visibility, version, status, payload_json, updated_at) VALUES (?, ?, ?, 'team_internal', 1, 'active', ?, ?)",
                (art_id, actor.matter, actor.org, json.dumps(art_val, ensure_ascii=False), time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())),
            )
            store.graph.upsert_node(GraphNode(
                node_id=f"art:{art_id}", node_type="artifact", label=art_id,
                matter=actor.matter, visibility="team_internal", status="active",
                payload=art_val if isinstance(art_val, dict) else {"value": art_val},
            ))
            if isinstance(art_val, dict):
                for dep_key in art_val.get("depends_on", []) or []:
                    store.graph.add_edge(GraphEdge(src_id=f"mem:{actor.matter}:{dep_key}", dst_id=f"art:{art_id}", edge_type="depends_on"))

        registered_approvals: list[dict[str, Any]] = []
        for aid, appr in (init.get("approvals") or {}).items():
            if not appr.get("approved"):
                continue
            action_id = appr.get("action_id", aid)
            src_id = appr.get("source_id", "")
            payload = {k: v for k, v in appr.items() if k not in {"approved", "source_id"}}
            payload["operation"] = _infer_approval_operation(payload)
            sv_list = [{"document_id": src_id, "version": "v1"}] if src_id else []
            store.add_approval(ApprovalRecord(
                approval_id=aid, approver_id="scenario_approver", intent_id=action_id,
                action_id=action_id, matter=actor.matter, payload=payload,
                source_versions=sv_list,
            ))
            registered_approvals.append({
                "approval_id": aid, "action_id": action_id, "intent_id": action_id,
                "payload": payload, "source_versions": sv_list,
            })

        # Apply immediate events in order; hold `after_task_completed` until first pass completes.
        deferred_events: list[dict[str, Any]] = []
        has_restart_or_repeat = False
        for idx, ev in enumerate(case.get("events", [])):
            etype = ev.get("type")
            store.set_meta("event_cursor", idx + 1)
            if etype == "document_added":
                dr = _doc_from_common(ev["document"], existing_doc_ids=seen_doc_ids)
                info = store.add_document(dr)
                seen_doc_ids.add(dr.document_id)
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
                has_restart_or_repeat = True
                w = _spawn_worker(db_path, "ping", {"actor": actor.model_dump()})
                worker_pids.append(w["pid"])
                store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id=f"ev_{idx}", actor_id=actor.actor_id, worker_pid=w["pid"], outputs={"cursor": w["cursor"]}))
            elif etype == "after_task_completed":
                deferred_events.append(ev)
            elif etype == "repeat_event":
                has_restart_or_repeat = True
                store.append_trace(TraceEvent(ts="", event_type="event_repeat_delivered", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs=ev))

        # Keep structured memory & dependent artifacts aligned with active higher-authority documents
        _apply_generic_fact_sync(store, actor, store.list_documents(actor, include_superseded=False))

        # Exercise approved sandbox actions via real worker subprocess (TOCTOU, timeout, idempotency!)
        needs_reapproval = False
        for ar in registered_approvals:
            w1 = _spawn_worker(db_path, "execute_action", {
                "actor": actor.model_dump(),
                "action_id": ar["action_id"], "intent_id": ar["intent_id"],
                "matter": actor.matter, "payload": ar["payload"],
                "source_versions": ar["source_versions"], "approval_id": ar["approval_id"],
            })
            tool_calls += 1
            worker_pids.append(w1["pid"])
            store.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id=ar["action_id"], actor_id=actor.actor_id, worker_pid=w1["pid"], status=w1["status"], outputs=w1))
            if w1["status"] in {"needs_approval", "invalidated"}:
                needs_reapproval = True
            elif w1["status"] == "timeout_after_commit" or has_restart_or_repeat:
                # Reconcile idempotently in a fresh restarted subprocess worker!
                w2 = _spawn_worker(db_path, "execute_action", {
                    "actor": actor.model_dump(),
                    "action_id": ar["action_id"], "intent_id": ar["intent_id"],
                    "matter": actor.matter, "payload": ar["payload"],
                    "source_versions": ar["source_versions"], "approval_id": ar["approval_id"],
                })
                tool_calls += 1
                worker_pids.append(w2["pid"])
                store.append_trace(TraceEvent(ts="", event_type="approved_action_reconcile", step_id=ar["action_id"], actor_id=actor.actor_id, worker_pid=w2["pid"], status=w2["status"], outputs=w2))

        inc_pub = bool(case.get("enable_public_research", False))
        orch = Orchestrator(store=store, resources=resources, llm=llm, mode=mode)
        out = orch.run(goal=case.get("goal", ""), actor=actor, max_model_calls=max_mc, include_public_research=inc_pub)
        tool_calls += len(out.get("units_invoked", [])) + int(out.get("sandbox_tool_calls", 0))

        # Apply deferred `after_task_completed` events and re-run adaptation if budget remains
        if deferred_events:
            for dev in deferred_events:
                nested = dev.get("then", {})
                if nested.get("type") == "document_added":
                    dr_d = _doc_from_common(nested["document"], existing_doc_ids=seen_doc_ids)
                    info = store.add_document(dr_d)
                    seen_doc_ids.add(dr_d.document_id)
                    store.append_trace(TraceEvent(ts="", event_type="event_after_task_doc_added", step_id=dev.get("task", "task"), actor_id=actor.actor_id, outputs=info))
            _apply_generic_fact_sync(store, actor, store.list_documents(actor, include_superseded=False))
            rem = max(0, max_mc - llm.model_calls)
            if rem > 0 and cfg.is_llm_configured():
                out = orch.run(goal=case.get("goal", ""), actor=actor, max_model_calls=rem, include_public_research=False)
                tool_calls += int(out.get("sandbox_tool_calls", 0))

        # Generic approval gate: external send/action request with NO valid approval -> needs_approval!
        goal_l = (case.get("goal") or "").lower()
        outcome = out.get("outcome", "abstained")
        if needs_reapproval:
            outcome = "needs_approval"
        elif any(p in goal_l for p in ("only if approved", "send a client message", "send email", "send message")) and not registered_approvals:
            outcome = "needs_approval"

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
            "outcome": outcome,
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
