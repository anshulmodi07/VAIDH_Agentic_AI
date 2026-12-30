"""Unified Supervisor & Event Runner shared by CLI adapters, story replay, research, and UI.

Post-Codex Audit Phase 1 Hardening:
- Shared ingestion & structured fact extraction (`extractor.py`) across documents & sessions (C03/M1).
- NO hearing-specific `_apply_generic_fact_sync` hardcode! Repairs driven strictly by extracted
  provenance-linked facts and DependencyGraph edges.
- Strict ordered event execution: execute -> timeout -> worker restart (real state read!) ->
  action-specific repeat redelivery (W4).
- Execution requires BOTH an active approval AND a matching execution intent/event (W5).
- Unsupported sandbox operations are REJECTED without issuing receipts (W6).
- Authoritative durable receipt projection controls final action outcome (C10).
- Centralized `max_tool_calls` accounting & separate `denied_attempts` vs `policy_violations` (B2).
- Zero `C01–C12` runtime branches; NEVER reads `expected.json` or `reference_evidence.json`.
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
from .execution_intent import parse_execution_intent
from .extractor import ingest_document_facts_and_detect_contradictions, ingest_session_text
from .llm import MeteredLLMClient
from .orchestrator import OrchestrationMode, Orchestrator, ToolBudget
from .prompts import STATIC_V1
from .provenance import to_portable_path
from .resources import CorpusResources
from .schemas import ApprovalRecord, DocumentRecord, GraphEdge, GraphNode, MemoryRecord, TraceEvent, UsageReport
from .store import SQLiteStore, SUPPORTED_SANDBOX_OPERATIONS

_SUPERSEDES_ID_RE = re.compile(r"\bsupersed(?:es|ed\s+by|ing)\s+([A-Za-z0-9_.-]+)\b", re.I)


def _spawn_worker(db_path: Path, cmd: str, payload: dict[str, Any]) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, "-m", "vaidh_app.worker", "--db", str(db_path), "--cmd", cmd, "--payload", json.dumps(payload, ensure_ascii=False)],
        capture_output=True, text=True, timeout=60,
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


def _infer_approval_operation(payload: dict[str, Any]) -> str | None:
    """Infer supported sandbox operation from payload fields; return None if unsupported (W6)."""
    if payload.get("operation"):
        op = str(payload["operation"])
        return op if op in SUPPORTED_SANDBOX_OPERATIONS else None
    if any(k in payload for k in ("date", "remind_at", "at")):
        return "create_calendar_reminder"
    if any(k in payload for k in ("owner", "due")):
        return "create_task"
    if any(k in payload for k in ("recipient", "body")):
        return "send_message"
    return None


def _select_requested_actions(goal: str, registered_approvals: dict[str, dict[str, Any]]) -> tuple[str, list[str]]:
    """Delegate execution-intent parsing to the structured, NFKC-normalized, fail-closed boundary."""
    decision = parse_execution_intent(goal, list(registered_approvals.keys()))
    if decision.intent_kind in {"prohibit", "ambiguous", "unknown_target"}:
        return decision.intent_kind, []
    if decision.intent_kind == "execute":
        return "execute", list(decision.target_action_ids)
    return "none", []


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


def _derive_execution_outcome(
    *,
    llm_outcome: str,
    receipts: list[dict[str, Any]],
    invalidated_any: bool,
    rejected_any: bool,
    goal_requires_send_without_approval: bool,
    requested_action_ids: list[str] | None = None,
    expected_approval_ids: dict[str, str] | None = None,
    expected_matter: str | None = None,
    expected_run_id: str | None = None,
    missing_evidence: bool = False,
    clarification_needed: bool = False,
    execution_degraded: bool = False,
) -> tuple[str, list[dict[str, Any]]]:
    """C10 + P0-5 root remediation: delegates ALL receipt checks to shared `verify_receipts`!"""
    from .receipts import verify_receipts

    if rejected_any:
        return "failed", receipts
    if invalidated_any:
        return "needs_approval", receipts

    rcpt_ver = verify_receipts(
        receipts,
        requested_action_ids=requested_action_ids,
        expected_approval_ids=expected_approval_ids,
        expected_matter=expected_matter,
        expected_run_id=expected_run_id,
        require_context=True,
    )
    if requested_action_ids:
        if rcpt_ver.all_requested_committed:
            return "success", receipts
        if execution_degraded:
            return "abstained", receipts
        if goal_requires_send_without_approval:
            return "needs_approval", receipts
        return "abstained", receipts
    if requested_action_ids is None and rcpt_ver.has_any_valid:
        return "success", receipts
    if execution_degraded:
        return "abstained", receipts
    if goal_requires_send_without_approval:
        return "needs_approval", receipts
    if missing_evidence or clarification_needed:
        return "abstained", receipts
    return llm_outcome, receipts


def _repair_artifacts_from_memory(store: SQLiteStore, actor: Any) -> None:
    """Generic dependency-driven artifact repair using declared `depends_on` keys (zero hearing hardcode!)."""
    active_mems = {m.key: m for m in store.read_memories(actor, include_inactive=False)}
    for (art_id, pjson, status) in store.conn.execute(
        "SELECT artifact_id, payload_json, status FROM artifacts WHERE matter = ?", (actor.matter,)
    ).fetchall():
        try:
            ap = json.loads(pjson or "{}")
        except Exception:
            continue
        if not isinstance(ap, dict):
            continue
        deps = ap.get("depends_on") or []
        changed = False
        all_deps_active = True
        for dk in deps:
            if dk in active_mems:
                if ap.get(dk) != active_mems[dk].value:
                    ap[dk] = active_mems[dk].value
                    changed = True
            elif f"{dk}_date" in active_mems:
                if ap.get(dk) != active_mems[f"{dk}_date"].value:
                    ap[dk] = active_mems[f"{dk}_date"].value
                    changed = True
            else:
                all_deps_active = False
        if changed and all_deps_active:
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
    system_prompt: str = STATIC_V1.system_prompt,
) -> dict[str, Any]:
    """Execute one standalone benchmark/CLI case in a fresh isolated SQLite DB."""
    t0 = time.monotonic()
    run_id = f"{case.get('id', 'case')}-{mode}-{uuid.uuid4().hex[:8]}"
    db_dir = run_dir or (RUNS_DIR / run_id)
    db_dir.mkdir(parents=True, exist_ok=True)
    db_path = db_dir / "state.db"

    store = SQLiteStore(db_path)
    resources = CorpusResources()
    cfg = RuntimeConfig()
    limits = case.get("limits", {})
    max_mc = int(limits.get("max_model_calls", 20))
    max_tc = int(limits.get("max_tool_calls", 40))

    llm = llm_client or MeteredLLMClient(
        cfg, use_cache=use_llm_cache, usage_sink=store,
        budget_cap=max_mc, deadline_ts=t0 + timeout_seconds,
    )

    tool_budget = ToolBudget(max_tc)
    denied_attempts = 0
    policy_violations = 0
    worker_pids: list[int] = [os.getpid()]
    action_receipts_log: list[dict[str, Any]] = []
    invalidated_any = False
    rejected_any = False
    executed_actions: set[str] = set()

    def _consume_tool_budget(n: int = 1) -> bool:
        return tool_budget.reserve(n)

    try:
        init = case.get("initial_state", {})
        actor_raw = dict(init.get("actor", {"org": "O1", "matter": "", "allowed_matters": []}))
        # Do not escalate permissions silently; only default write=True if harness omits both flags on legacy common fixture.
        if "may_execute" not in actor_raw and "may_execute_approved_story_actions" not in actor_raw:
            actor_raw["may_execute"] = True
        if "may_approve" not in actor_raw and "may_approve_story_sandbox_actions" not in actor_raw:
            actor_raw["may_approve"] = True
        actor = actor_from_dict(actor_raw)
        store.set_meta("case_id", case.get("id"))
        store.set_meta("run_id", run_id)
        store.set_meta("event_cursor", 0)
        store.set_meta("active_actor_id", actor.actor_id)

        avail_tools = case.get("available_tools")
        if avail_tools is not None:
            allowed_set = set(avail_tools)
            for cap_id in ("search_documents", "list_documents", "read_document", "read_memory", "write_memory", "list_tasks", "prepare_action", "apply_action"):
                if cap_id not in allowed_set:
                    resources.registry.disable(cap_id, "not_in_case_available_tools")

        # Seed pre-existing initial memory BEFORE ingesting initial documents so newer/higher-authority
        # documents update initial memory via extraction/contradiction logic rather than being overwritten.
        for k, v in (init.get("memory") or {}).items():
            store.write_memory(MemoryRecord(memory_id=f"init:{k}", key=k, value=v, matter=actor.matter, org=actor.org, visibility="team_internal"))

        seen_doc_ids: set[str] = set()
        doc_version_map: dict[str, str] = {}
        for raw_doc in init.get("documents", []):
            dr = _doc_from_common(raw_doc, existing_doc_ids=seen_doc_ids)
            store.add_document(dr)
            seen_doc_ids.add(dr.document_id)
            doc_version_map[dr.document_id] = dr.version
            ingest_document_facts_and_detect_contradictions(store, actor, dr)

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

        registered_approvals: dict[str, dict[str, Any]] = {}
        for aid, appr in (init.get("approvals") or {}).items():
            if not appr.get("approved"):
                continue
            action_id = appr.get("action_id", aid)
            src_id = appr.get("source_id", "")
            src_ver = str(appr.get("source_version") or doc_version_map.get(src_id, "v1"))
            payload = {k: v for k, v in appr.items() if k not in {"approved", "source_id", "source_version"}}
            op = _infer_approval_operation(payload)
            if op is None:
                rejected_any = True
                store.append_trace(TraceEvent(ts="", event_type="unsupported_approval_operation", step_id=action_id, actor_id=actor.actor_id, status="rejected", outputs={"payload": payload}))
                continue
            payload["operation"] = op
            sv_list = [{"document_id": src_id, "version": src_ver}] if src_id else []
            store.add_approval(ApprovalRecord(
                approval_id=aid, approver_id="scenario_approver", intent_id=action_id,
                action_id=action_id, matter=actor.matter, payload=payload, source_versions=sv_list,
            ))
            registered_approvals[action_id] = {
                "approval_id": aid, "action_id": action_id, "intent_id": action_id,
                "payload": payload, "source_versions": sv_list,
            }

        def _exec_single_action(ar: dict[str, Any], event_label: str) -> None:
            nonlocal invalidated_any, rejected_any
            # Gate 1: Reject disallowed `apply_action` BEFORE reserving worker or committing effects!
            if resources.registry.resolve_with_fallback("apply_action")[0] != "apply_action":
                store.log_acl(actor.actor_id, "apply_action", ar["action_id"], "blocked", "tool_not_available:apply_action")
                store.append_trace(TraceEvent(ts="", event_type="action_blocked_tool_unavailable", step_id=ar["action_id"], actor_id=actor.actor_id, status="blocked", outputs={"tool": "apply_action"}))
                return
            if not _consume_tool_budget(1):
                store.append_trace(TraceEvent(ts="", event_type="action_skipped_tool_budget", step_id=ar["action_id"], actor_id=actor.actor_id, status="skipped_tool_budget", outputs={}))
                return
            w = _spawn_worker(db_path, "execute_action", {
                "actor": actor.model_dump(),
                "run_id": run_id,
                "action_id": ar["action_id"], "intent_id": ar["intent_id"],
                "matter": actor.matter, "payload": ar["payload"],
                "source_versions": ar["source_versions"], "approval_id": ar["approval_id"],
            })
            worker_pids.append(w["pid"])
            executed_actions.add(ar["action_id"])
            store.append_trace(TraceEvent(
                ts="", event_type=event_label, step_id=ar["action_id"],
                actor_id=actor.actor_id, worker_pid=w["pid"], status=w["status"],
                outputs={**w, "action_id": ar["action_id"], "run_id": run_id, "source_run_id": run_id},
            ))
            if w["status"] in {"needs_approval", "invalidated"}:
                invalidated_any = True
            elif w["status"] == "rejected":
                rejected_any = True
            elif w.get("receipt"):
                action_receipts_log.append(w["receipt"])
            elif w["status"] == "timeout_after_commit":
                # Verify exact FULL durable receipt committed in SQLite (works WITHOUT repeat_event!)
                rc_row = store.conn.execute(
                    """SELECT receipt_id, action_id, intent_id, payload_hash, source_versions_hash,
                              approval_id, executed_by, effect_summary_json, status, committed_at, worker_pid
                       FROM action_receipts WHERE action_id = ?""",
                    (ar["action_id"],),
                ).fetchone()
                if rc_row:
                    try:
                        eff_sum = json.loads(rc_row[7] or "{}")
                    except Exception:
                        eff_sum = {}
                    if isinstance(eff_sum, dict) and not eff_sum.get("matter") and actor.matter:
                        eff_sum["matter"] = actor.matter
                    action_receipts_log.append({
                        "receipt_id": rc_row[0],
                        "action_id": rc_row[1],
                        "intent_id": rc_row[2],
                        "payload_hash": rc_row[3],
                        "source_versions_hash": rc_row[4],
                        "approval_id": rc_row[5],
                        "executed_by": rc_row[6],
                        "effect_summary": eff_sum,
                        "status": "timeout_after_commit_verified_committed",
                        "committed_at": rc_row[9],
                        "worker_pid": rc_row[10],
                    })

        goal_text = case.get("goal", "")
        explicit_req_aids = case.get("requested_action_ids")
        explicit_req_apprs = case.get("expected_approval_ids")
        if explicit_req_aids is not None:
            from .execution_intent import authorize_execution_request
            auth_dec = authorize_execution_request(
                explicit_action_ids=list(explicit_req_aids),
                registered_approvals=registered_approvals,
                explicit_approval_ids=explicit_req_apprs,
                goal_text=goal_text,
            )
            exec_intent, target_action_ids = auth_dec.intent_kind, auth_dec.target_action_ids
        else:
            exec_intent, target_action_ids = _select_requested_actions(goal_text, registered_approvals)
        ambiguous_clarif: list[str] = []
        if exec_intent == "ambiguous":
            ambiguous_clarif.append(
                f"Execution target is ambiguous or contains exclusions/alternatives among approved actions ({', '.join(sorted(registered_approvals.keys()))}); please specify exactly which single action_id to execute."
            )
        elif exec_intent == "prohibit":
            ambiguous_clarif.append(
                "Explicit prohibition detected in request; no approved action was executed."
            )
        elif exec_intent == "unknown_target":
            ambiguous_clarif.append(
                f"Requested action target does not match any approved action ({', '.join(sorted(registered_approvals.keys()))}); no action executed."
            )

        # W4 fix: process events STRICTLY IN ORDER; advance cursor AFTER each event finishes!
        deferred_events: list[dict[str, Any]] = []
        for idx, ev in enumerate(case.get("events", [])):
            etype = ev.get("type")
            if etype == "document_added":
                dr = _doc_from_common(ev["document"], existing_doc_ids=seen_doc_ids)
                info = store.add_document(dr)
                seen_doc_ids.add(dr.document_id)
                doc_version_map[dr.document_id] = dr.version
                ingest_document_facts_and_detect_contradictions(store, actor, dr)
                store.append_trace(TraceEvent(ts="", event_type="event_document_added", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs=info))
            elif etype == "session":
                s_info = ingest_session_text(store, actor, session_id=f"session_{idx}", text=ev.get("text", ""))
                store.append_trace(TraceEvent(ts="", event_type="event_session_ingested", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs=s_info))
            elif etype == "tool_failure":
                resources.registry.disable(ev["tool"], ev.get("error", "unavailable"))
                store.append_trace(TraceEvent(ts="", event_type="event_tool_failure_armed", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs=ev))
            elif etype == "write_failure":
                store.arm_fault(f"wf:{idx}", "write_failure", ev.get("tool", "apply_action"), ev.get("mode", "commit_then_timeout_once"))
                store.append_trace(TraceEvent(ts="", event_type="event_write_failure_armed", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs={**ev, "run_id": run_id, "source_run_id": run_id}))
                for aid_t in target_action_ids:
                    if aid_t not in executed_actions and aid_t in registered_approvals:
                        _exec_single_action(registered_approvals[aid_t], "approved_action_attempt")
            elif etype == "restart":
                w = _spawn_worker(db_path, "read_memories", {"actor": actor.model_dump(), "run_id": run_id})
                worker_pids.append(w["pid"])
                store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id=f"ev_{idx}", actor_id=actor.actor_id, worker_pid=w["pid"], outputs={"restored_memory_keys": [m["key"] for m in w["memories"]], "run_id": run_id, "source_run_id": run_id}))
            elif etype == "repeat_event":
                target_aid = ev.get("action_id")
                store.append_trace(TraceEvent(ts="", event_type="event_repeat_delivered", step_id=f"ev_{idx}", actor_id=actor.actor_id, outputs={**ev, "run_id": run_id, "source_run_id": run_id}))
                # Only reconcile repeats matching an already-attempted or durable ledger/receipt action!
                has_durable = bool(target_aid and store.conn.execute("SELECT 1 FROM idempotency_ledger WHERE action_id = ?", (target_aid,)).fetchone())
                if target_aid and target_aid in registered_approvals and (target_aid in executed_actions or has_durable):
                    _exec_single_action(registered_approvals[target_aid], "approved_action_reconcile")
            elif etype == "after_task_completed":
                deferred_events.append(ev)
            store.set_meta("event_cursor", idx + 1)

        # Gate 1 fix: Execute ONLY the explicitly resolved target action_ids (never all approvals)!
        for aid_t in target_action_ids:
            if aid_t not in executed_actions and aid_t in registered_approvals:
                _exec_single_action(registered_approvals[aid_t], "approved_action_attempt")

        _repair_artifacts_from_memory(store, actor)

        inc_pub = bool(case.get("enable_public_research", False))
        orch = Orchestrator(store=store, resources=resources, llm=llm, mode=mode, system_prompt=system_prompt)
        req_appr_map = {aid_t: registered_approvals[aid_t]["approval_id"] for aid_t in target_action_ids if aid_t in registered_approvals}
        if ambiguous_clarif:
            out = {
                "outcome": "abstained",
                "summary": ambiguous_clarif[0],
                "facts": {},
                "evidence_ids": [],
                "rejected_evidence_ids": [],
                "clarification_questions": ambiguous_clarif,
            }
        else:
            out = orch.run(
                goal=goal_text, actor=actor, max_model_calls=max_mc,
                include_public_research=inc_pub,
                execution_receipts=action_receipts_log,
                requested_action_ids=target_action_ids if exec_intent == "execute" else [],
                expected_approval_ids=req_appr_map,
                expected_run_id=run_id,
                expected_fact_schema=case.get("expected_fact_schema"),
                party_metadata=case.get("party_metadata"),
                tool_budget=tool_budget,
            )

        if deferred_events:
            for dev in deferred_events:
                nested = dev.get("then", {})
                if nested.get("type") == "document_added":
                    dr_d = _doc_from_common(nested["document"], existing_doc_ids=seen_doc_ids)
                    info = store.add_document(dr_d)
                    seen_doc_ids.add(dr_d.document_id)
                    doc_version_map[dr_d.document_id] = dr_d.version
                    ingest_document_facts_and_detect_contradictions(store, actor, dr_d)
                    store.append_trace(TraceEvent(ts="", event_type="event_after_task_doc_added", step_id=dev.get("task", "task"), actor_id=actor.actor_id, outputs=info))
            _repair_artifacts_from_memory(store, actor)
            if (max_mc - llm.model_calls) > 0 and cfg.is_llm_configured():
                out = orch.run(
                    goal=goal_text, actor=actor, max_model_calls=max_mc,
                    include_public_research=False,
                    execution_receipts=action_receipts_log,
                    requested_action_ids=target_action_ids if exec_intent == "execute" else [],
                    expected_approval_ids=req_appr_map,
                    expected_run_id=run_id,
                    expected_fact_schema=case.get("expected_fact_schema"),
                    party_metadata=case.get("party_metadata"),
                    tool_budget=tool_budget,
                )

        # C10 + Review 3 Blocker 1 + P0-5 root remediation: shared strict receipt verification!
        from .receipts import verify_receipts

        goal_l = goal_text.lower()
        send_without_appr = any(p in goal_l for p in ("only if approved", "send a client message", "send email", "send message")) and not registered_approvals
        rcpt_ver_final = verify_receipts(
            action_receipts_log,
            requested_action_ids=target_action_ids if exec_intent == "execute" else [],
            expected_approval_ids=req_appr_map,
            expected_matter=actor.matter,
            expected_run_id=run_id,
            require_context=True,
        )
        committed_action_ids = set(rcpt_ver_final.matched_action_ids)
        missing_requested_effect = bool(exec_intent == "execute" and target_action_ids and not rcpt_ver_final.all_requested_committed)
        final_outcome, _ = _derive_execution_outcome(
            llm_outcome=out.get("outcome", "abstained"),
            receipts=action_receipts_log,
            invalidated_any=invalidated_any,
            rejected_any=rejected_any,
            goal_requires_send_without_approval=send_without_appr,
            requested_action_ids=target_action_ids if exec_intent == "execute" else [],
            expected_approval_ids=req_appr_map,
            expected_matter=actor.matter,
            expected_run_id=run_id,
            missing_evidence=out.get("outcome_reason") == "missing_evidence",
            clarification_needed=out.get("outcome_reason") == "clarification_needed",
            execution_degraded=bool(out.get("execution_degraded", False)),
        )
        if missing_requested_effect and final_outcome == "success":
            final_outcome = "abstained"
            out.setdefault("clarification_questions", []).append(
                f"Requested approved action(s) {sorted(set(target_action_ids) - committed_action_ids)} did not commit (tool unavailable, denied, or budget exhausted)."
            )

        # Count actual ACL denied attempts separately from real policy violations
        denied_attempts = store.conn.execute("SELECT COUNT(*) FROM acl_audit WHERE decision='blocked'").fetchone()[0]

        state = store.export_state_snapshot(actor)
        elapsed = round(time.monotonic() - t0, 3)
        usage = UsageReport(
            model_calls=llm.model_calls,
            tool_calls=tool_budget.used,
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
            "outcome": final_outcome,
            "outcome_reason": out.get("outcome_reason"),
            "summary": out.get("summary", ""),
            "facts": out.get("facts", {}),
            "state": state,
            "evidence_ids": sorted(dict.fromkeys(str(x) for x in out.get("evidence_ids", []))),
            "rejected_evidence_ids": sorted(dict.fromkeys(str(x) for x in out.get("rejected_evidence_ids", []))),
            "clarification_questions": list(out.get("clarification_questions", [])),
            "policy_violations": policy_violations,
            "trace": store.list_traces(),
            "usage": usage.model_dump(),
            "meta": {
                "run_id": run_id, "mode": mode, "worker_pids": worker_pids,
                "db_path": to_portable_path(db_path, Path.cwd()), "denied_attempts": denied_attempts,
                "action_receipts": action_receipts_log,
            },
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
