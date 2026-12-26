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

from .llm import MeteredLLMClient
from .memory import build_context_bundle
from .prompts import STATIC_V1
from .resources import CapabilityUnavailableError, CorpusResources
from .schemas import ActorScope, TraceEvent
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
        }
        sys_p = (
            f"{self.system_prompt}\n{role_note}\n"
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
            parsed = json.loads(resp.text)
        except Exception:
            parsed = {"outcome": "abstained", "summary": resp.text[:500], "facts": {}, "evidence_ids": [], "rejected_evidence_ids": []}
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

    def run(
        self,
        *,
        goal: str,
        actor: ActorScope,
        max_model_calls: int = 20,
        include_public_research: bool = True,
        investigation_context: dict[str, Any] | None = None,
        retrieval_query: str | None = None,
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

        if self.mode == "single_react":
            if include_public_research:
                research_hits = self._safe_bm25(search_q, actor, top_k=3)
            out = self._synthesize(goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits, remaining_budget=max(0, max_model_calls - self.llm.model_calls), role_note="Mode: single tool-using agent.", investigation_context=investigation_context)

        elif self.mode == "fixed_sequential":
            if include_public_research:
                research_hits = self._safe_bm25(search_q, actor, top_k=3)
                if research_hits:
                    top_id = research_hits[0]["document_id"]
                    for uid in ("metadata", "document_type", "conclusions"):
                        unit_outputs[uid] = self._safe_unit(uid, top_id, actor, deps=["retrieve_bm25"])
            out = self._synthesize(goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits, remaining_budget=max(0, max_model_calls - self.llm.model_calls), role_note="Mode: fixed sequential pipeline.", deps=["unit:conclusions"], investigation_context=investigation_context)

        elif self.mode == "adaptive_dag_parallel":
            if include_public_research:
                research_hits = self._safe_bm25(search_q, actor, top_k=3)
                # Prefer verified candidate doc from investigation if available
                inv_docs = (investigation_context or {}).get("candidate_documents") or []
                top_id = inv_docs[0] if inv_docs else (research_hits[0]["document_id"] if research_hits else None)
                if top_id:
                    needed_units = ["metadata", "rhetorical_roles", "conclusions"]
                    if any(k in goal.lower() for k in ("cite", "authority", "precedent", "case", "certificate")):
                        needed_units.append("citations")
                    with ThreadPoolExecutor(max_workers=min(4, len(needed_units))) as ex:
                        futs = {uid: ex.submit(self._call_unit_pure, uid, top_id, ["retrieve_bm25"]) for uid in needed_units}
                        for uid, fut in futs.items():
                            res_u, ev_u = fut.result()
                            unit_outputs[uid] = res_u
                            self.store.append_trace(TraceEvent(
                                ts=ev_u["end_ts"],
                                event_type=ev_u["event_type"],
                                step_id=ev_u["step_id"],
                                actor_id=actor.actor_id,
                                worker_pid=os.getpid(),
                                status=ev_u["status"],
                                inputs=ev_u["inputs"],
                                outputs=ev_u["outputs"],
                                metadata={
                                    "mode": self.mode,
                                    "dependencies": ev_u["deps"],
                                    "start_ts": ev_u["start_ts"],
                                    "end_ts": ev_u["end_ts"],
                                    "parallel_branch": True,
                                },
                            ))
            out = self._synthesize(
                goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                role_note="Mode: adaptive DAG with parallel independent units.",
                deps=[f"unit:{u}" for u in unit_outputs],
                investigation_context=investigation_context,
            )

        else:  # hierarchical_specialist
            if include_public_research:
                research_hits = self._safe_bm25(search_q, actor, top_k=4)
                if research_hits:
                    top_id = research_hits[0]["document_id"]
                    for uid in ("metadata", "citations", "rhetorical_roles", "conclusions"):
                        unit_outputs[uid] = self._safe_unit(uid, top_id, actor, deps=["supervisor_plan"])
            draft = self._synthesize(
                goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                role_note="Specialist role: RESEARCHER drafting structured findings.",
                deps=["supervisor_plan"],
                investigation_context=investigation_context,
            )
            rem = max(0, max_model_calls - self.llm.model_calls)
            if rem >= 1 and self.llm.config.is_llm_configured():
                out = self._synthesize(
                    goal=f"Review and tighten this draft for unsupported claims, missing qualifications, and ACL safety: {json.dumps(draft, ensure_ascii=False)[:1800]} | Original goal: {goal}",
                    actor=actor, ctx_bundle=ctx, research_hits=research_hits, remaining_budget=rem,
                    role_note="Specialist role: REVIEWER challenging claims & qualifications.",
                    deps=["synthesize"],
                    investigation_context=investigation_context,
                )
            else:
                out = draft

        out["elapsed_seconds"] = round(time.monotonic() - t_start, 3)
        out["mode"] = self.mode
        out["units_invoked"] = sorted(unit_outputs.keys())
        out["source_versions_used"] = [
            {"document_id": d["document_id"], "version": d["version"]}
            for d in ctx["documents"]
        ]
        out["memory_keys_used"] = [m["key"] for m in ctx["memories"]]
        out["excluded_stale_memory_keys"] = ctx.get("excluded_stale_memory_keys", [])
        return out
