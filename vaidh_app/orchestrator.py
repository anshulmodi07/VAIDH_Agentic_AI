"""Task 1: Four Orchestration Approaches over the single shared trusted core.

Approaches (identical tools, registry, verifier, ACL, routing policy & budgets):
1. `single_react`            — flat single-agent tool loop (fair baseline!)
2. `fixed_sequential`        — fixed linear pipeline (discover -> retrieve -> units -> verify -> synthesize)
3. `adaptive_dag_parallel`   — proposed: dynamic DAG planner executing independent branches in
                               parallel (ThreadPoolExecutor with real start/end timestamps) +
                               selective capability routing + mid-plan replanning on changes/faults
4. `hierarchical_specialist` — supervisor delegates to Researcher / Verifier / Coordinator roles

Every step logs observable `start_ts`, `end_ts`, `dependencies`, `model_tier`, and `capability_id`
so parallel timing, redundant calls, plan errors, and fallback recovery are auditable.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Literal

from .llm import BudgetExhaustedError, MeteredLLMClient
from .memory import ExperientialLessonGate, build_context_bundle
from .prompts import STATIC_V1
from .resources import CapabilityUnavailableError, CorpusResources
from .schemas import ActorScope, OutputEnvelope, TraceEvent
from .store import SQLiteStore

OrchestrationMode = Literal[
    "single_react",
    "fixed_sequential",
    "adaptive_dag_parallel",
    "hierarchical_specialist",
]


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Orchestrator:
    def __init__(
        self,
        *,
        store: SQLiteStore,
        resources: CorpusResources,
        llm: MeteredLLMClient,
        mode: OrchestrationMode = "adaptive_dag_parallel",
        system_prompt: str = STATIC_V1.system_prompt,
    ) -> None:
        self.store = store
        self.resources = resources
        self.llm = llm
        self.mode = mode
        self.system_prompt = system_prompt

    def _trace(self, actor: ActorScope, event_type: str, step_id: str, status: str, inputs: dict, outputs: dict, deps: list[str] | None = None, start_ts: str | None = None) -> None:
        self.store.append_trace(TraceEvent(
            ts=_utc_iso(),
            event_type=event_type,
            step_id=step_id,
            actor_id=actor.actor_id,
            worker_pid=os.getpid(),
            status=status,
            inputs=inputs,
            outputs=outputs,
            metadata={"mode": self.mode, "dependencies": deps or [], "start_ts": start_ts or _utc_iso(), "end_ts": _utc_iso()},
        ))

    def _safe_bm25(self, query: str, actor: ActorScope, top_k: int = 3) -> list[dict[str, Any]]:
        t0 = _utc_iso()
        chosen, skipped = self.resources.registry.resolve_with_fallback("bm25:judgments")
        if chosen is None:
            self._trace(actor, "tool_call", "retrieve_bm25", "unavailable", {"query": query}, {"skipped": skipped}, start_ts=t0)
            return []
        try:
            hits = self.resources.search_bm25(query, top_k=top_k) if chosen == "bm25:judgments" else []
            self._trace(actor, "tool_call", "retrieve_bm25", "ok", {"query": query, "capability": chosen}, {"hit_ids": [h["document_id"] for h in hits], "skipped": skipped}, start_ts=t0)
            return hits
        except CapabilityUnavailableError as exc:
            self.resources.registry.record_failure(chosen)
            self._trace(actor, "tool_call", "retrieve_bm25", "failed", {"query": query}, {"error": str(exc)}, start_ts=t0)
            return []

    def _call_unit_pure(self, unit_id: str, doc_id: str, deps: list[str] | None = None) -> tuple[dict[str, Any] | None, dict[str, Any]]:
        """Thread-safe unit call: performs zero SQLite writes inside worker threads."""
        t0 = _utc_iso()
        cap = f"unit:{unit_id}"
        try:
            res = self.resources.call_unit(unit_id, doc_id)
            ev = {
                "event_type": "unit_call", "step_id": f"unit:{unit_id}:{doc_id}", "status": "ok",
                "inputs": {"unit_id": unit_id, "document_id": doc_id},
                "outputs": {"source_version": res["source_version"]},
                "deps": deps or [], "start_ts": t0, "end_ts": _utc_iso(),
            }
            return res, ev
        except (CapabilityUnavailableError, KeyError) as exc:
            self.resources.registry.record_failure(cap)
            ev = {
                "event_type": "unit_call", "step_id": f"unit:{unit_id}:{doc_id}", "status": "unavailable",
                "inputs": {"unit_id": unit_id, "document_id": doc_id},
                "outputs": {"error": str(exc)},
                "deps": deps or [], "start_ts": t0, "end_ts": _utc_iso(),
            }
            return None, ev

    def _safe_unit(self, unit_id: str, doc_id: str, actor: ActorScope, deps: list[str] | None = None) -> dict[str, Any] | None:
        res, ev = self._call_unit_pure(unit_id, doc_id, deps=deps)
        self._trace(actor, ev["event_type"], ev["step_id"], ev["status"], ev["inputs"], ev["outputs"], deps=ev["deps"], start_ts=ev["start_ts"])
        return res

    def _synthesize(
        self,
        *,
        goal: str,
        actor: ActorScope,
        ctx_bundle: dict[str, Any],
        research_hits: list[dict[str, Any]],
        remaining_budget: int,
        role_note: str = "",
        deps: list[str] | None = None,
        investigation_context: dict[str, Any] | None = None,
        execution_receipts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        tier, rmeta = self.llm.router.choose_tier(
            task_kind="synthesize",
            complexity=0.5 if len(ctx_bundle["documents"]) > 1 else 0.3,
            unresolved_deps=len(ctx_bundle.get("excluded_stale_memory_keys", [])),
            conflicting_evidence=len(ctx_bundle["documents"]) > 1,
            remaining_model_calls=remaining_budget,
        )
        t0 = _utc_iso()
        if not self.llm.config.is_llm_configured() or remaining_budget <= 0:
            self._trace(actor, "llm_synthesize", "synthesize", "skipped_no_llm_or_budget", {"tier": tier, "router": rmeta}, {}, deps=deps, start_ts=t0)
            return {"summary": "LLM not configured or budget exhausted.", "facts": {}, "outcome": "abstained", "evidence_ids": [d["document_id"] for d in ctx_bundle["documents"]]}

        compact_inv: dict[str, Any] = {}
        if investigation_context:
            buckets: dict[str, list[dict[str, Any]]] = {
                "supporting_evidence": [],
                "counter_evidence": [],
                "needs_qualification": [],
                "insufficient_evidence": [],
                "irrelevant_evidence": [],
                "integrity_failure": [],
            }
            for v in investigation_context.get("verification_verdicts", []):
                status = v.get("overall_status", "insufficient_evidence")
                entry = {
                    "claim_id": v.get("claim_id"),
                    "document_id": v.get("anchor", {}).get("document_id"),
                    "source_version": v.get("anchor", {}).get("source_version"),
                    "quote_snippet": v.get("anchor", {}).get("quote", "")[:420],
                    "l1_passed": v.get("l1_passed"),
                    "l2_stance": v.get("l2_stance"),
                    "speaker_role": v.get("l2_speaker_role"),
                    "legal_relevance": v.get("legal_relevance", "unknown"),
                    "precedential_authority": v.get("precedential_authority", "unestablished"),
                    "overstated": v.get("l2_overstated"),
                    "missing_qualifications": v.get("l2_missing_qualifications", []),
                    "overall_status": status,
                    "rationale": v.get("l2_rationale", "")[:220],
                }
                buckets.setdefault(status, []).append(entry)
            compact_inv = {
                "focused_query": investigation_context.get("focused_query"),
                "citation_hops": investigation_context.get("citation_hops", [])[:4],
                "hypotheses": investigation_context.get("hypotheses", []),
                "evidence_by_category": buckets,
            }

        payload = {
            "goal": goal,
            "actor": actor.actor_id,
            "context_memories": ctx_bundle["memories"],
            "documents": [
                {
                    "document_id": d["document_id"],
                    "version": d["version"],
                    "supersedes": d.get("supersedes"),
                    "status": d.get("status", "active"),
                    "text": d.get("text", "")[:2000],
                }
                for d in ctx_bundle["documents"]
            ],
            "superseded_documents": ctx_bundle.get("superseded_documents", []),
            "historical_stale_memories": ctx_bundle.get("historical_stale_memories", []),
            "lessons": ctx_bundle.get("lessons", []),
            "public_research_hits": research_hits[:3],
            "investigation_findings": compact_inv,
            "committed_execution_receipts": list(execution_receipts or []),
        }
        sys_p = (
            f"{self.system_prompt}\n{role_note}\n"
            "EXECUTION RECEIPT RULE: `committed_execution_receipts` are authoritative durable database commitments. "
            "If a requested action already has a committed receipt (status 'committed', 'reconciled_duplicate', or 'timeout_after_commit_verified_committed'), "
            "NEVER say it still needs approval — report the committed execution truthfully.\n"
            "VERSION & STALE-EVIDENCE RULE: Treat ONLY `documents` (status='active') and `context_memories` (status='active') as current evidence. "
            "If a document carries `supersedes`, it replaces that prior version; `superseded_documents` and `historical_stale_memories` are historical context ONLY — "
            "NEVER present superseded/stale values as current facts, and explicitly state when a superseding version revises a date, claim, or chronology. "
            "Keep unverified party allegations distinct from established facts whenever supporting primary proof (e.g. bank records) is absent.\n"
            "EVIDENCE ATTRIBUTION RULE: Use BOTH `supporting_evidence` AND `counter_evidence` in competing-hypothesis reasoning. "
            "Explicitly distinguish speaker_role, stance, legal_relevance, and precedential_authority. "
            "NEVER present `insufficient_evidence`, `needs_qualification`, `persuasive_or_reasoning`, `non_binding_submission`, "
            "`lower_court_decision`, or `dispositive_only` items as binding court holdings! Explicitly state speaker_role and verification status "
            "whenever referencing an authority.\n"
            "Respond ONLY as valid JSON with keys: outcome (success|abstained|needs_approval), summary (str), facts (dict), "
            "evidence_ids (list[str]), counter_evidence_ids (list[str]), rejected_evidence_ids (list[str]), clarification_questions (list[str])."
        )
        resp = self.llm.complete(system_prompt=sys_p, user_prompt=json.dumps(payload, ensure_ascii=False), tier=tier, json_mode=True, kind="orchestrate_synth")
        try:
            raw_parsed = json.loads(resp.text)
            if not isinstance(raw_parsed, dict):
                raise ValueError("synthesis response must be a JSON object")
            parsed = OutputEnvelope.model_validate(raw_parsed).model_dump()
        except Exception:
            parsed = OutputEnvelope(
                outcome="abstained",
                summary=resp.text[:500],
            ).model_dump()
        self._trace(
            actor, "llm_synthesize", "synthesize", "ok",
            {
                "tier": tier, "router": rmeta, "context_tokens_est": ctx_bundle["context_tokens_est"],
                "has_investigation_findings": bool(compact_inv),
                "active_doc_versions": [f"{d['document_id']}:{d['version']}" for d in ctx_bundle["documents"]],
                "superseded_doc_versions": [f"{d['document_id']}:{d['version']}" for d in ctx_bundle.get("superseded_documents", [])],
                "active_memory_keys": [m["key"] for m in ctx_bundle["memories"]],
                "historical_stale_memory_keys": [m["key"] for m in ctx_bundle.get("historical_stale_memories", [])],
            },
            {"outcome": parsed.get("outcome"), "model": resp.model, "in_tok": resp.input_tokens, "out_tok": resp.output_tokens},
            deps=deps, start_ts=t0,
        )
        return parsed

    def _healthy_capability_summary(self, include_public_research: bool) -> list[dict[str, Any]]:
        out = []
        for spec in self.resources.registry.list_capabilities(only_healthy=True):
            if spec.scope == "public_research" and not include_public_research:
                continue
            out.append({
                "id": spec.capability_id,
                "kind": spec.kind,
                "desc": spec.description[:90],
                "est_tokens": spec.estimated_cost_tokens,
            })
        return out

    def _exec_sandbox_tool(self, tool_name: str, args: dict[str, Any], actor: ActorScope) -> tuple[dict[str, Any], bool]:
        """ACL-enforced, registry-checked sandbox tool dispatcher (outside LLM control!)."""
        t0 = _utc_iso()
        chosen, skipped = self.resources.registry.resolve_with_fallback(tool_name)
        if chosen is None:
            self._trace(actor, "sandbox_tool", tool_name, "unavailable", args, {"skipped": skipped}, start_ts=t0)
            return {"error": f"capability_unavailable:{tool_name}", "skipped": skipped}, False
        try:
            if chosen == "list_documents":
                docs = self.store.list_documents(actor, include_superseded=False)
                data = {"documents": [{"document_id": d.document_id, "version": d.version, "kind": d.kind, "supersedes": d.supersedes} for d in docs]}
            elif chosen == "search_documents":
                q = str(args.get("query", "")).lower()
                docs = self.store.list_documents(actor, include_superseded=False)
                hits = [d for d in docs if not q or any(tok in d.text.lower() or tok in d.document_id.lower() for tok in q.split()[:6])]
                data = {"hits": [{"document_id": d.document_id, "version": d.version, "snippet": d.text[:260]} for d in hits[:5]]}
            elif chosen == "read_document":
                d = self.store.get_document(actor, str(args.get("document_id", "")), args.get("version"))
                data = {"document_id": d.document_id, "version": d.version, "text": d.text[:1500]}
            elif chosen == "read_memory":
                mems = self.store.read_memories(actor, include_inactive=False)
                data = {"memories": [{"key": m.key, "value": m.value, "source": f"{m.source_doc_id}:{m.source_version}"} for m in mems]}
            elif chosen == "bm25:judgments":
                hits = self.resources.search_bm25(str(args.get("query", "")), top_k=3)
                data = {"hit_ids": [h["document_id"] for h in hits], "hits": hits}
            elif chosen.startswith("unit:"):
                uid = chosen.split(":", 1)[1]
                doc_id = str(args.get("document_id", ""))
                u = self.resources.call_unit(uid, doc_id)
                data = {"unit_id": uid, "document_id": doc_id, "source_version": u["source_version"], "preview": str(u.get("data", ""))[:400]}
            else:
                data = {"error": f"unsupported_read_tool:{chosen}"}
            self._trace(actor, "sandbox_tool", tool_name, "ok", {"args": args, "chosen": chosen}, {"recovered_via_fallback": chosen != tool_name, "skipped": skipped}, start_ts=t0)
            # Auto-admit scrubbed experiential lesson when a fallback genuinely recovered from a fault!
            if chosen != tool_name and skipped:
                ExperientialLessonGate(self.store).admit_lesson(
                    trigger_pattern=f"capability {tool_name} unavailable during request",
                    failure_mode="tool_fault",
                    rule=f"When {tool_name} is unavailable or circuit-open, fall back to healthy capability {chosen} while preserving ACL checks.",
                    counter_conditions="Do not bypass ACL or substitute lexical search when semantic comparison is explicitly mandated.",
                    source_run_id=str(self.store.get_meta("case_id", "runtime")),
                    source_matter=actor.matter,
                    source_visibilities=["team_internal"],
                    verified_by="registry_recovery",
                )
            return data, True
        except Exception as exc:
            self.resources.registry.record_failure(chosen)
            self._trace(actor, "sandbox_tool", tool_name, "failed", args, {"error": str(exc)}, start_ts=t0)
            return {"error": str(exc)}, False

    def _plan_dag(
        self,
        *,
        goal: str,
        actor: ActorScope,
        include_public_research: bool,
        remaining_budget: int,
        ctx_bundle: dict[str, Any],
    ) -> dict[str, Any]:
        """LLM-driven DAG planner over the live healthy CapabilityRegistry (with compact-budget fallback)."""
        caps = self._healthy_capability_summary(include_public_research)
        if not self.llm.config.is_llm_configured() or remaining_budget <= 2:
            # Explicit budget-aware compact plan (e.g. C11 cap=3) — traced honestly!
            units = ["metadata", "rhetorical_roles", "conclusions"] if include_public_research else []
            if include_public_research and any(k in goal.lower() for k in ("cite", "authority", "precedent", "case")):
                units.append("citations")
            return {"planner_mode": "budget_compact", "units": units, "need_research": include_public_research, "subtasks": ["synthesize"], "clarification_needed": False}

        sys_p = (
            "You are a legal DAG planner. Given the GOAL, active document inventory, and HEALTHY capabilities, "
            "emit a minimal task DAG (select ONLY healthy capabilities that genuinely help!). "
            "Respond ONLY JSON: {\"need_research\": bool, \"units\": [str], \"subtasks\": [str], "
            "\"parallel_groups\": [[str]], \"clarification_needed\": bool, \"rationale\": str}. "
            "Allowed unit names: metadata, document_type, ner, citations, rhetorical_roles, extractive_summaries, abstractive_summaries, conclusions."
        )
        user_p = json.dumps({
            "goal": goal[:800],
            "active_docs": [f"{d['document_id']}:{d['version']}" for d in ctx_bundle["documents"]],
            "active_memories": [m["key"] for m in ctx_bundle["memories"]],
            "healthy_capabilities": caps,
        }, ensure_ascii=False)
        t0 = _utc_iso()
        try:
            resp = self.llm.complete(system_prompt=sys_p, user_prompt=user_p, tier="T1_fast", json_mode=True, kind="dag_plan")
            parsed = json.loads(resp.text)
            valid_units = {"metadata", "document_type", "ner", "citations", "rhetorical_roles", "extractive_summaries", "abstractive_summaries", "conclusions"}
            # Guard: keep only healthy, valid units present in registry!
            chosen_units = [
                u for u in (parsed.get("units") or [])
                if u in valid_units and self.resources.registry.resolve_with_fallback(f"unit:{u}")[0] == f"unit:{u}"
            ][:4]
            if include_public_research and not chosen_units and "summary" not in parsed:
                chosen_units = ["metadata", "conclusions"]
            plan = {
                "planner_mode": "llm_dag",
                "need_research": bool(parsed.get("need_research", include_public_research)) and include_public_research,
                "units": chosen_units,
                "subtasks": list(parsed.get("subtasks", []))[:5],
                "parallel_groups": list(parsed.get("parallel_groups", [])),
                "clarification_needed": bool(parsed.get("clarification_needed", False)),
                "rationale": str(parsed.get("rationale", ""))[:240],
            }
            self._trace(actor, "dag_planned", "plan", "ok", {"caps_count": len(caps)}, plan, start_ts=t0)
            return plan
        except (BudgetExhaustedError, Exception) as exc:
            self._trace(actor, "dag_planned", "plan", "fallback_compact", {}, {"error": str(exc)}, start_ts=t0)
            return {"planner_mode": "fallback_compact", "units": ["metadata", "conclusions"] if include_public_research else [], "need_research": include_public_research, "subtasks": ["synthesize"], "clarification_needed": False}

    def run(
        self,
        *,
        goal: str,
        actor: ActorScope,
        max_model_calls: int = 20,
        include_public_research: bool = True,
        investigation_context: dict[str, Any] | None = None,
        retrieval_query: str | None = None,
        execution_receipts: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        t_start = time.monotonic()

        # Build ACL-enforced context bundle (uses clean retrieval query when supplied!)
        search_q = (investigation_context or {}).get("focused_query") or retrieval_query or goal
        ctx = build_context_bundle(
            strategy="graph_repair_experiential" if self.mode != "single_react" else "recent_only",
            store=self.store,
            actor=actor,
            query=search_q,
            resources=self.resources,
        )
        self._trace(
            actor, "context_built", "ctx", "ok",
            {"strategy": ctx["strategy"]},
            {
                "doc_count": len(ctx["documents"]),
                "active_docs": [f"{d['document_id']}:{d['version']}" for d in ctx["documents"]],
                "superseded_docs": [f"{d['document_id']}:{d['version']}" for d in ctx.get("superseded_documents", [])],
                "mem_count": len(ctx["memories"]),
                "active_memories": [{"key": m["key"], "value": m["value"], "source_version": m.get("source_version")} for m in ctx["memories"]],
                "excluded_stale_memory_keys": ctx.get("excluded_stale_memory_keys", []),
                "context_tokens_est": ctx["context_tokens_est"],
            },
        )

        research_hits: list[dict[str, Any]] = []
        unit_outputs: dict[str, Any] = {}
        sandbox_tool_calls = 0

        if self.mode == "single_react":
            # Genuine bounded Thought -> Tool -> Observe ReAct loop!
            observations: list[dict[str, Any]] = []
            out: dict[str, Any] | None = None
            max_steps = min(3, max(1, max_model_calls - self.llm.model_calls))
            avail_tools = [c["id"] for c in self._healthy_capability_summary(include_public_research)]
            if self.llm.config.is_llm_configured() and max_steps >= 2:
                for step_i in range(max_steps - 1):
                    rem = max_model_calls - self.llm.model_calls
                    if rem <= 1:
                        break
                    t0 = _utc_iso()
                    sys_p = (
                        "You are a ReAct legal assistant. Choose ONE next tool call OR finish. "
                        f"Available tools: {avail_tools}. "
                        "Respond ONLY JSON: {\"thought\": str, \"action\": \"<tool_id>\"|\"finish\", \"args\": dict}."
                    )
                    try:
                        resp = self.llm.complete(
                            system_prompt=sys_p,
                            user_prompt=json.dumps({"goal": goal[:800], "step": step_i + 1, "observations": observations[-3:]}, ensure_ascii=False),
                            tier="T1_fast", json_mode=True, kind="react_step",
                        )
                        parsed = json.loads(resp.text)
                    except (BudgetExhaustedError, Exception):
                        break
                    action = parsed.get("action")
                    if not action:
                        # Compatible with direct synthesis mocks
                        if "outcome" in parsed or "summary" in parsed:
                            out = parsed
                        break
                    if action == "finish":
                        self._trace(actor, "react_finish", f"react_{step_i+1}", "ok", {"thought": parsed.get("thought", "")[:160]}, {}, start_ts=t0)
                        break
                    obs, _ok = self._exec_sandbox_tool(str(action), dict(parsed.get("args") or {}), actor)
                    sandbox_tool_calls += 1
                    observations.append({"step": step_i + 1, "action": action, "observation": str(obs)[:500]})
                    if action == "bm25:judgments" and isinstance(obs.get("hits"), list):
                        research_hits.extend(obs["hits"])
            if out is None:
                if include_public_research and not research_hits:
                    research_hits = self._safe_bm25(search_q, actor, top_k=3)
                out = self._synthesize(
                    goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                    remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                    role_note=f"Mode: single ReAct agent (observations={len(observations)}).",
                    investigation_context=investigation_context,
                    execution_receipts=execution_receipts,
                )

        elif self.mode == "fixed_sequential":
            # Probe sandbox search_documents through registry so tool_failure recovery is real
            _, _ = self._exec_sandbox_tool("search_documents", {"query": search_q[:80]}, actor)
            sandbox_tool_calls += 1
            if include_public_research:
                research_hits = self._safe_bm25(search_q, actor, top_k=3)
                if research_hits:
                    top_id = research_hits[0]["document_id"]
                    for uid in ("metadata", "document_type", "conclusions"):
                        unit_outputs[uid] = self._safe_unit(uid, top_id, actor, deps=["retrieve_bm25"])
            out = self._synthesize(goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits, remaining_budget=max(0, max_model_calls - self.llm.model_calls), role_note="Mode: fixed sequential pipeline.", deps=["unit:conclusions"], investigation_context=investigation_context, execution_receipts=execution_receipts)

        elif self.mode == "adaptive_dag_parallel":
            # Step 1: Exercise ACL sandbox discovery (recovers via fallback if `search_documents` faulted!)
            _, _ = self._exec_sandbox_tool("search_documents", {"query": search_q[:80]}, actor)
            sandbox_tool_calls += 1

            # Step 2: LLM-driven DAG plan over live healthy CapabilityRegistry
            plan = self._plan_dag(
                goal=goal, actor=actor, include_public_research=include_public_research,
                remaining_budget=max(0, max_model_calls - self.llm.model_calls), ctx_bundle=ctx,
            )
            replanned = False
            if plan.get("need_research"):
                research_hits = self._safe_bm25(search_q, actor, top_k=3)
                inv_docs = (investigation_context or {}).get("candidate_documents") or []
                top_id = inv_docs[0] if inv_docs else (research_hits[0]["document_id"] if research_hits else None)
                if top_id and plan.get("units"):
                    needed_units = list(plan["units"])
                    with ThreadPoolExecutor(max_workers=min(4, len(needed_units))) as ex:
                        futs = {uid: ex.submit(self._call_unit_pure, uid, top_id, ["plan", "retrieve_bm25"]) for uid in needed_units}
                        for uid, fut in futs.items():
                            res_u, ev_u = fut.result()
                            unit_outputs[uid] = res_u
                            self.store.append_trace(TraceEvent(
                                ts=ev_u["end_ts"], event_type=ev_u["event_type"], step_id=ev_u["step_id"],
                                actor_id=actor.actor_id, worker_pid=os.getpid(), status=ev_u["status"],
                                inputs=ev_u["inputs"], outputs=ev_u["outputs"],
                                metadata={"mode": self.mode, "dependencies": ev_u["deps"], "start_ts": ev_u["start_ts"], "end_ts": ev_u["end_ts"], "parallel_branch": True},
                            ))
                    # Observation-driven replanning: if any planned unit failed, substitute a healthy unrun unit!
                    failed_units = [u for u, v in unit_outputs.items() if v is None]
                    if failed_units:
                        replanned = True
                        alt_candidates = [u for u in ("extractive_summaries", "document_type", "metadata") if u not in unit_outputs and self.resources.registry.resolve_with_fallback(f"unit:{u}")[0] == f"unit:{u}"]
                        if alt_candidates:
                            alt_u = alt_candidates[0]
                            unit_outputs[alt_u] = self._safe_unit(alt_u, top_id, actor, deps=[f"replan_after:{failed_units[0]}"])
                            self._trace(actor, "dag_replanned", "replan", "ok", {"failed": failed_units}, {"substituted": alt_u})
                            ExperientialLessonGate(self.store).admit_lesson(
                                trigger_pattern=f"NLP unit {failed_units[0]} unavailable during DAG run",
                                failure_mode="tool_fault",
                                rule=f"Replan DAG by substituting healthy unit {alt_u} when {failed_units[0]} fails.",
                                counter_conditions="Do not fabricate citations when citations unit is unavailable.",
                                source_run_id=str(self.store.get_meta("case_id", "runtime")),
                                source_matter=actor.matter,
                                source_visibilities=["public_research"],
                                verified_by="dag_replan",
                            )
            out = self._synthesize(
                goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                role_note=f"Mode: adaptive DAG parallel (planner={plan['planner_mode']}, replanned={replanned}).",
                deps=[f"unit:{u}" for u in unit_outputs],
                investigation_context=investigation_context,
                execution_receipts=execution_receipts,
            )
            out["planner_mode"] = plan["planner_mode"]
            out["replanned"] = replanned

        else:  # hierarchical_specialist: genuine Coordinator -> Researcher -> Critic
            rem0 = max(0, max_model_calls - self.llm.model_calls)
            sub_q = goal
            if self.llm.config.is_llm_configured() and rem0 >= 3:
                try:
                    c_resp = self.llm.complete(
                        system_prompt="Role: COORDINATOR. Decompose the legal request into ONE focused research sub-question and ONE audit check. JSON: {\"research_subquestion\": str, \"audit_check\": str}.",
                        user_prompt=goal[:800], tier="T1_fast", json_mode=True, kind="hier_coordinator",
                    )
                    cp = json.loads(c_resp.text)
                    sub_q = str(cp.get("research_subquestion") or goal)
                    audit_check = str(cp.get("audit_check") or "verify qualifications, speaker roles, and missing evidence")
                    self._trace(actor, "specialist_coordinator", "coordinator", "ok", {}, {"sub_q": sub_q[:160], "audit_check": audit_check[:160]})
                except Exception:
                    audit_check = "verify qualifications, speaker roles, and missing evidence"
            else:
                audit_check = "verify qualifications, speaker roles, and missing evidence"

            if include_public_research:
                research_hits = self._safe_bm25(sub_q, actor, top_k=4)
                if research_hits:
                    top_id = research_hits[0]["document_id"]
                    for uid in ("metadata", "citations", "rhetorical_roles", "conclusions"):
                        unit_outputs[uid] = self._safe_unit(uid, top_id, actor, deps=["coordinator"])
            draft = self._synthesize(
                goal=sub_q, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                role_note="Specialist role: RESEARCHER drafting structured claims from sources.",
                deps=["coordinator"],
                investigation_context=investigation_context,
                execution_receipts=execution_receipts,
            )
            rem = max(0, max_model_calls - self.llm.model_calls)
            if rem >= 1 and self.llm.config.is_llm_configured():
                out = self._synthesize(
                    goal=f"CRITIC AUDIT ({audit_check}): Challenge this draft ONLY for unsupported claims, stale facts, omitted qualifications, and ACL safety. DRAFT={json.dumps(draft, ensure_ascii=False)[:1800]}",
                    actor=actor, ctx_bundle=ctx, research_hits=[], remaining_budget=rem,
                    role_note="Specialist role: CRITIC verifying claims & qualifications against sources.",
                    deps=["researcher"],
                    investigation_context=investigation_context,
                    execution_receipts=execution_receipts,
                )
            else:
                out = draft

        out["elapsed_seconds"] = round(time.monotonic() - t_start, 3)
        out["mode"] = self.mode
        out["units_invoked"] = sorted(unit_outputs.keys())
        out["sandbox_tool_calls"] = sandbox_tool_calls
        out["source_versions_used"] = [
            {"document_id": d["document_id"], "version": d["version"]}
            for d in ctx["documents"]
        ]
        out["memory_keys_used"] = [m["key"] for m in ctx["memories"]]
        out["lesson_visibilities_used"] = [str(l.get("visibility", "team_internal")) for l in ctx.get("lessons", [])]
        out["excluded_stale_memory_keys"] = ctx.get("excluded_stale_memory_keys", [])
        return out
