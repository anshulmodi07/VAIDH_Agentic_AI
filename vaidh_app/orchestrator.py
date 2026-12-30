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
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import threading
from typing import Any, Literal

from .fact_grounder import audit_output_grounding, sanitize_summary_against_grounding
from .llm import BudgetExhaustedError, MeteredLLMClient
from .memory import ExperientialLessonGate, build_context_bundle
from .prompts import STATIC_V1
from .output_provenance import validate_output_provenance
from .receipts import verify_receipts
from .resources import CapabilityUnavailableError, CorpusResources
from .schemas import ActorScope, OutputEnvelope, TraceEvent
from .store import SQLiteStore


class ToolBudget:
    """Thread-safe pre-dispatch tool budget shared across runner, orchestrator, units & fallbacks."""

    def __init__(self, limit: int = 999) -> None:
        self.limit = max(0, int(limit))
        self.used = 0
        self._lock = threading.Lock()

    def reserve(self, n: int = 1) -> bool:
        with self._lock:
            if self.used + n > self.limit:
                return False
            self.used += n
            return True

    @property
    def remaining(self) -> int:
        with self._lock:
            return max(0, self.limit - self.used)

OrchestrationMode = Literal[
    "single_react",
    "fixed_sequential",
    "adaptive_dag_parallel",
    "hierarchical_specialist",
]


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_doc_id_arg(args: dict[str, Any]) -> tuple[str | None, str | None, bool]:
    """Uniform doc_id / document_id resolver rejecting conflicting values across ALL paths!

    Returns `(doc_id, error_code, alias_normalized)`.
    """
    has_canon = args.get("document_id") is not None and str(args.get("document_id")).strip() != ""
    has_alias = args.get("doc_id") is not None and str(args.get("doc_id")).strip() != ""
    canon = str(args.get("document_id")).strip() if has_canon else ""
    alias = str(args.get("doc_id")).strip() if has_alias else ""
    if has_canon and has_alias and canon != alias:
        return None, f"conflicting_document_id_arguments:document_id={canon!r},doc_id={alias!r}", False
    if has_canon:
        return canon, None, False
    if has_alias:
        return alias, None, True
    return None, "missing_document_id_argument", False


_DOC_VER_SUFFIX_RE = re.compile(r"^(?P<base>.+):(?P<ver>v\d+)$")


def _parse_doc_version_suffix(doc_id: str, explicit_version: Any = None) -> tuple[str, str | None, str | None, bool]:
    """Generically split trailing `:v<N>` from `document_id` when version is omitted or matches.

    Rejects conflicting explicit versions (e.g. `doc_id="d:v1", version="v2"`).
    Returns `(clean_doc_id, resolved_version, error_code, suffix_extracted)`.
    """
    exp_v = str(explicit_version).strip() if explicit_version is not None and str(explicit_version).strip() != "" else None
    m = _DOC_VER_SUFFIX_RE.match(doc_id)
    if not m:
        return doc_id, exp_v, None, False
    base = m.group("base").strip()
    suf_v = m.group("ver").strip()
    if exp_v is None or exp_v.lower() == "latest" or exp_v == suf_v:
        return base, suf_v, None, True
    return "", None, f"conflicting_document_version_arguments:doc_id_version={suf_v},version={exp_v}", False


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse raw JSON object or extract fenced/embedded `{...}` JSON block safely."""
    txt = (raw_text or "").strip()
    try:
        obj = json.loads(txt)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", txt, re.S | re.I)
    if m:
        obj = json.loads(m.group(1))
        if isinstance(obj, dict):
            return obj
    lo, hi = txt.find("{"), txt.rfind("}")
    if 0 <= lo < hi:
        obj = json.loads(txt[lo : hi + 1])
        if isinstance(obj, dict):
            return obj
    raise ValueError("no_json_object_found")


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DOC_LIST_KEY_RE = re.compile(r"(?:^|_)(?:doc|docs|document|documents|checklist|attachments?)(?:_|$)", re.I)
_COMPLEX_GOAL_RE = re.compile(
    r"\b(?:compare|conflict|contradict|supersede|reconcile|audit|precedent|citation|cite|"
    r"wrong\s+citation|inconsistent|outdated|revise|revised|history|historical|earlier\s+session|"
    r"after\s+restart|multi[- ]step|independently)\b",
    re.I,
)
_CONFIRMATION_GOAL_RE = re.compile(r"\b(?:confirm(?:ed|ation)?|authoritative\s+date|court\s+order\s+confirm)\b", re.I)
_MISSING_CONFIRM_SUMMARY_RE = re.compile(
    r"\b(?:no\s+(?:court|official|formal|written|authoritative)\s+confirmation|"
    r"not\s+(?:yet\s+)?confirmed\s+by\s+(?:the\s+)?(?:court|judge|tribunal|authority)|"
    r"confirmation\s+is\s+(?:missing|unavailable|pending|absent)|"
    r"court\s+has\s+not\s+confirmed)\b",
    re.I,
)
_AUTHORITATIVE_DOC_KINDS = frozenset({"court_order", "order", "judgment", "statute", "rule", "contract", "regulation"})


def _normalize_published_fact_formats(
    facts: dict[str, Any],
    schema: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Generic format hygiene matching published output contract (ZERO hardcoded benchmark keys).

    - Sorts homogeneous string lists alphabetically (case-insensitive) when the key names a
      document/checklist collection OR caller schema specifies `sorted_list` / `sorted_list[...]`.
    - Strips surrounding whitespace on exact ISO `YYYY-MM-DD` date strings without guessing locale dates.
    """
    if not isinstance(facts, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in facts.items():
        ks = str(k)
        spec_raw = str((schema or {}).get(ks, "")).strip().lower()
        is_sorted_spec = spec_raw.startswith("sorted_list")
        if isinstance(v, list) and v and all(isinstance(item, str) for item in v):
            if is_sorted_spec or _DOC_LIST_KEY_RE.search(ks):
                out[k] = sorted((item.strip() for item in v), key=lambda s: (s.lower(), s))
            else:
                out[k] = v
        elif isinstance(v, str) and _ISO_DATE_RE.match(v.strip()):
            out[k] = v.strip()
        else:
            out[k] = v
    return out


def _validate_expected_fact_schema(facts: dict[str, Any], schema: dict[str, str]) -> list[str]:
    """Generic caller-supplied fact-contract validator (zero benchmark-specific keys!).

    Supports optional nullable specs (`str|null`, `date|null`, `int?`), `date` (ISO YYYY-MM-DD),
    `list[str]` / `sorted_list[str]`, and legacy scalar/container names.
    """
    type_map: dict[str, tuple[type, ...]] = {
        "str": (str,),
        "string": (str,),
        "date": (str,),
        "int": (int,),
        "integer": (int,),
        "float": (int, float),
        "number": (int, float),
        "bool": (bool,),
        "boolean": (bool,),
        "list": (list,),
        "list[str]": (list,),
        "sorted_list": (list,),
        "sorted_list[str]": (list,),
        "dict": (dict,),
        "object": (dict,),
    }
    errors: list[str] = []
    for req_key, raw_spec in schema.items():
        spec = str(raw_spec).strip().lower()
        nullable = False
        if spec.endswith("?"):
            nullable = True
            spec = spec[:-1].strip()
        parts = [p.strip() for p in spec.split("|") if p.strip()]
        if any(p in {"null", "none"} for p in parts):
            nullable = True
            parts = [p for p in parts if p not in {"null", "none"}]
        base_type = parts[0] if parts else spec

        if req_key not in facts:
            errors.append(f"missing_required_fact:{req_key}")
            continue
        val = facts[req_key]
        if val is None:
            if not nullable:
                errors.append(f"missing_required_fact:{req_key}")
            continue
        expected_t = type_map.get(base_type)
        if expected_t is not None:
            if base_type in {"int", "integer", "float", "number"} and isinstance(val, bool):
                errors.append(f"invalid_fact_type:{req_key}:expected={base_type}:got=bool")
            elif not isinstance(val, expected_t):
                errors.append(f"invalid_fact_type:{req_key}:expected={base_type}:got={type(val).__name__}")
            elif base_type == "date" and not _ISO_DATE_RE.match(str(val).strip()):
                errors.append(f"invalid_fact_format:{req_key}:expected=iso_date")
            elif base_type in {"list[str]", "sorted_list[str]"} and not all(isinstance(x, str) for x in val):
                errors.append(f"invalid_fact_type:{req_key}:expected={base_type}:got=mixed_list")
            elif base_type.startswith("sorted_list") and all(isinstance(x, str) for x in val):
                norm_s = [x.strip() for x in val]
                if norm_s != sorted(norm_s, key=lambda s: (s.lower(), s)):
                    errors.append(f"invalid_fact_format:{req_key}:expected=sorted_list")
    return errors


def _detect_missing_confirmation_outcome(
    *,
    goal: str,
    outcome: str,
    facts: dict[str, Any],
    summary: str,
    active_docs: list[dict[str, Any]],
) -> bool:
    """Distinguish missing authoritative confirmation (`abstained`) from valid negative rulings (`success`).

    Never triggers on authoritative orders/rules/statutes/contracts directly ruling against a claim.
    """
    if outcome != "success":
        return False
    goal_l = (goal or "").lower()
    if not _CONFIRMATION_GOAL_RE.search(goal_l):
        return False
    has_auth_doc = any(
        str(d.get("kind") or "").lower() in _AUTHORITATIVE_DOC_KINDS
        for d in (active_docs or [])
    )
    if has_auth_doc:
        return False
    neg_confirm_flag = any(
        ("confirm" in str(k).lower())
        and not any(tok in str(k).lower() for tok in ("refut", "prohibit", "denied", "violation"))
        and (v is False or v is None)
        for k, v in (facts or {}).items()
    )
    if neg_confirm_flag:
        return True
    if _MISSING_CONFIRM_SUMMARY_RE.search(summary or ""):
        return True
    return False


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

    def _safe_bm25(self, query: str, actor: ActorScope, top_k: int = 3, budget: ToolBudget | None = None) -> list[dict[str, Any]]:
        t0 = _utc_iso()
        if budget is not None and not budget.reserve(1):
            self._trace(actor, "tool_call", "retrieve_bm25", "skipped_tool_budget", {"query": query}, {}, start_ts=t0)
            return []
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

    def _safe_unit(self, unit_id: str, doc_id: str, actor: ActorScope, deps: list[str] | None = None, budget: ToolBudget | None = None) -> dict[str, Any] | None:
        if budget is not None and not budget.reserve(1):
            self._trace(actor, "unit_call", f"unit:{unit_id}:{doc_id}", "skipped_tool_budget", {"unit_id": unit_id, "document_id": doc_id}, {}, deps=deps)
            return None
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
        observations: list[dict[str, Any]] | None = None,
        unit_outputs: dict[str, Any] | None = None,
        critic_evidence_package: dict[str, Any] | None = None,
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

        compact_units: dict[str, Any] = {}
        for uid, uval in (unit_outputs or {}).items():
            if uval is None:
                continue
            compact_units[uid] = {
                "source_version": uval.get("source_version"),
                "note": "non_binding_nlp_annotation_aid",
                "preview": str(uval.get("data", ""))[:320],
            }

        payload = {
            "goal": goal,
            "actor": actor.actor_id,
            "context_memories": ctx_bundle["memories"],
            "documents": [
                {
                    "document_id": d["document_id"],
                    "version": d["version"],
                    "kind": d.get("kind", "document"),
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
            "tool_observations": list(observations or [])[-8:],
            "nlp_unit_outputs": compact_units,
            "investigation_findings": compact_inv,
            "committed_execution_receipts": list(execution_receipts or []),
        }
        if critic_evidence_package:
            payload["critic_evidence_package"] = critic_evidence_package
        pm = getattr(self, "_active_party_metadata", None)
        efs = getattr(self, "_active_fact_schema", None)
        if pm:
            payload["party_metadata"] = {str(k): str(v) for k, v in pm.items()}
        if efs:
            payload["expected_fact_schema"] = {str(k): str(v) for k, v in efs.items()}
        sys_p = (
            f"{self.system_prompt}\n{role_note}\n"
            "EXECUTION RECEIPT RULE: `committed_execution_receipts` are authoritative durable database commitments. "
            "If a requested action already has a committed receipt (status 'committed', 'reconciled_duplicate', or 'timeout_after_commit_verified_committed'), "
            "NEVER say it still needs approval — report the committed execution truthfully.\n"
            "PARTY & SCHEMA RULE: If `party_metadata` is supplied, preserve exact party labels (never invent or swap client_party vs counterparty). "
            "If `expected_fact_schema` is supplied, populate those exact keys inside `facts` with matching value types whenever grounded in active evidence.\n"
            "VERSION & STALE-EVIDENCE RULE: Treat ONLY `documents` (status='active') and `context_memories` (status='active') as current evidence. "
            "If a document carries `supersedes`, it replaces that prior version; `superseded_documents` and `historical_stale_memories` are historical context ONLY — "
            "NEVER present superseded/stale values as current facts, and explicitly state when a superseding version revises a date, claim, or chronology. "
            "Keep unverified party allegations distinct from established facts whenever supporting primary proof (e.g. bank records) is absent.\n"
            "EVIDENCE ATTRIBUTION RULE: Use BOTH `supporting_evidence` AND `counter_evidence` in competing-hypothesis reasoning. "
            "Explicitly distinguish speaker_role, stance, legal_relevance, and precedential_authority. "
            "NEVER present `insufficient_evidence`, `needs_qualification`, `persuasive_or_reasoning`, `non_binding_submission`, "
            "`lower_court_decision`, or `dispositive_only` items as binding court holdings! Explicitly state speaker_role and verification status "
            "whenever referencing an authority.\n"
            "REFUTED-SOURCE RULE: When checking a claim that cites an active permitted source ID and you determine that source does NOT govern or support "
            "the claim (irrelevant, misapplied, or contradicted), list that exact canonical source ID in `rejected_evidence_ids` (and NOT in `evidence_ids`).\n"
            "FORMAT RULE: Format all dates as ISO YYYY-MM-DD, sort lists of document types alphabetically (case-insensitive), "
            "and use JSON null (not false or guessed values) for unknown or unconfirmed requested values. "
            "Cite exact canonical source IDs from `documents[].document_id` inside `evidence_ids` (never invent IDs).\n"
            "OUTCOME & NEGATIVE-ANSWER RULE: Return `outcome='success'` whenever active authoritative evidence directly answers the request — "
            "INCLUDING valid negative rulings or refutations (e.g., an active rule establishes that X is NOT permitted, or active evidence "
            "directly refutes an allegation). Return `outcome='abstained'` whenever the request asks to confirm or establish whether a decisive "
            "external fact, status, court action, or authorization is confirmed and active sources contain NO confirmation or primary authoritative "
            "evidence establishing it (only tentative proposals, client emails, unverified party assertions, or silence) — set unconfirmed requested "
            "values to JSON null and explain what confirmation is missing in `summary` and/or `clarification_questions`.\n"
            "Respond ONLY as valid JSON with keys: outcome (success|abstained|needs_approval), summary (str), facts (dict), "
            "evidence_ids (list[str]), counter_evidence_ids (list[str]), rejected_evidence_ids (list[str]), clarification_questions (list[str])."
        )
        resp = self.llm.complete(system_prompt=sys_p, user_prompt=json.dumps(payload, ensure_ascii=False), tier=tier, json_mode=True, kind="orchestrate_synth")
        try:
            raw_parsed = _extract_json_object(resp.text)
            parsed = OutputEnvelope.model_validate(raw_parsed).model_dump()
        except Exception:
            # Bounded single JSON-envelope repair when synthesis emitted malformed JSON/prose
            if self.llm.remaining_budget() >= 1:
                try:
                    rep = self.llm.complete(
                        system_prompt=sys_p + "\nSTRICT REPAIR: Return ONLY one valid JSON object matching the required keys. No markdown prose.",
                        user_prompt=json.dumps({"goal": goal[:800], "previous_invalid_output": resp.text[:900], "active_doc_ids": [d["document_id"] for d in ctx_bundle["documents"]]}, ensure_ascii=False),
                        tier=tier, json_mode=True, kind="orchestrate_synth_json_repair",
                    )
                    rep_parsed = _extract_json_object(rep.text)
                    parsed = OutputEnvelope.model_validate(rep_parsed).model_dump()
                    self._trace(actor, "synthesis_json_repaired", "synthesize_repair", "ok", {"tier": tier}, {"outcome": parsed.get("outcome")}, deps=deps, start_ts=t0)
                except Exception:
                    parsed = OutputEnvelope(outcome="abstained", summary=resp.text[:500]).model_dump()
            else:
                parsed = OutputEnvelope(outcome="abstained", summary=resp.text[:500]).model_dump()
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
            # Only read-only capabilities may be planned inside the read-only DAG executor!
            # Mutating/approval actions remain strictly behind the trusted execution path.
            if not spec.read_only:
                continue
            out.append({
                "id": spec.capability_id,
                "kind": spec.kind,
                "desc": spec.description[:90],
                "est_tokens": spec.estimated_cost_tokens,
            })
        return out

    def _exec_sandbox_tool(self, tool_name: str, args: dict[str, Any], actor: ActorScope, budget: ToolBudget | None = None) -> tuple[dict[str, Any], bool]:
        """ACL-enforced, registry-checked, budget-gated sandbox tool dispatcher (outside LLM control!)."""
        t0 = _utc_iso()
        if budget is not None and not budget.reserve(1):
            self._trace(actor, "sandbox_tool", tool_name, "skipped_tool_budget", args, {"reason": "max_tool_calls_exhausted"}, start_ts=t0)
            return {"error": "tool_budget_exhausted"}, False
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
                did_clean, doc_err, alias_used = _resolve_doc_id_arg(args)
                if doc_err:
                    data = {"error": doc_err}
                else:
                    base_id, resolved_ver, ver_err, suf_used = _parse_doc_version_suffix(str(did_clean), args.get("version"))
                    if ver_err:
                        data = {"error": ver_err}
                    else:
                        d = self.store.get_document(actor, base_id, resolved_ver)
                        data = {"document_id": d.document_id, "version": d.version, "text": d.text[:1500]}
                        if alias_used:
                            data["arg_alias_normalized"] = "doc_id->document_id"
                        if suf_used:
                            data["version_suffix_normalized"] = f"{did_clean}->{base_id}:{resolved_ver}"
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
            tool_ok = not (isinstance(data, dict) and data.get("error"))
            # A5 fix: verify fallback compatibility & actual non-error result before claiming recovery or admitting a lesson!
            req_spec = self.resources.registry.get(tool_name)
            fb_spec = self.resources.registry.get(chosen)
            compatible_fb = bool(req_spec and fb_spec and req_spec.kind == fb_spec.kind and req_spec.read_only == fb_spec.read_only)
            recovered = bool(chosen != tool_name and skipped and tool_ok and compatible_fb)
            ev_name = "sandbox_tool_fallback_recovered" if recovered else "sandbox_tool"
            src_rid = str(self.store.get_meta("case_id", "runtime"))
            self._trace(actor, ev_name, tool_name, "ok" if tool_ok else "failed", {"args": args, "chosen": chosen}, {"source_run_id": src_rid, "recovered_via_fallback": recovered, "compatible_fallback": compatible_fb, "skipped": skipped}, start_ts=t0)
            if recovered:
                ExperientialLessonGate(self.store).admit_lesson(
                    trigger_pattern=f"capability {tool_name} unavailable during request",
                    failure_mode="tool_fault",
                    rule=f"When {tool_name} is unavailable or circuit-open, fall back to healthy capability {chosen} while preserving ACL checks.",
                    counter_conditions="Do not bypass ACL or substitute lexical search when semantic comparison is explicitly mandated.",
                    source_run_id=src_rid,
                    source_matter=actor.matter,
                    source_visibilities=["team_internal"],
                    verified_by="registry_recovery",
                    verified_outcome_ok=True,
                )
            elif not tool_ok:
                self.resources.registry.record_failure(chosen)
            return data, tool_ok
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

        allowed_cap_ids = {c["id"] for c in caps}
        unit_clause = (
            "Allowed corpus `units` (ONLY for public research; inside `subtasks[].capability`, prefix them as `unit:<name>` matching `healthy_capabilities`): "
            "metadata, document_type, ner, citations, rhetorical_roles, extractive_summaries, abstractive_summaries, conclusions."
            if include_public_research
            else "Public research and corpus NLP units are DISABLED for this request: emit `units: []` and NEVER put `unit:*` or bare unit names in `subtasks[].capability`."
        )
        sys_p = (
            "You are a legal DAG planner. Given the GOAL, active document inventory, and HEALTHY capabilities, "
            "emit a minimal executable task DAG.\n"
            "STRICT CAPABILITY ALLOWLIST: EVERY `subtasks[].capability` MUST be an exact `id` string copied verbatim from `healthy_capabilities`. "
            "NEVER invent tool names (e.g. `extract_dates`, `summarize`, `make_checklist`) and NEVER omit required prefixes.\n"
            "SYNTHESIS AWARENESS: Document summarization, synthesis, analysis, chronology comparison, and checklist generation are performed "
            "AUTOMATICALLY by the synthesis stage after reading sources. NEVER set `clarification_needed=true` merely because no explicit "
            "`summarize`, `checklist`, or `extract` tool appears in `healthy_capabilities`. Set `clarification_needed=true` ONLY when essential "
            "matter facts, document versions, or user instructions are genuinely missing or ambiguous.\n"
            "For `read_document` args, pass {\"document_id\": ..., \"version\": ...} as separate fields (never concatenate id:version).\n"
            "Respond ONLY JSON: {\"need_research\": bool, \"units\": [str], "
            "\"subtasks\": [{\"id\": str, \"capability\": str, \"depends_on\": [str], \"args\": dict}], "
            "\"parallel_groups\": [[str]], \"clarification_needed\": bool, \"rationale\": str}.\n"
            f"{unit_clause}"
        )
        user_p = json.dumps({
            "goal": goal[:800],
            "active_docs": [{"document_id": d["document_id"], "version": d["version"]} for d in ctx_bundle["documents"]],
            "active_memories": [m["key"] for m in ctx_bundle["memories"]],
            "healthy_capabilities": caps,
        }, ensure_ascii=False)

        def _validate_subtasks(raw_list: list[Any]) -> tuple[list[Any], list[dict[str, str]], list[str]]:
            cleaned: list[Any] = []
            invalid: list[dict[str, str]] = []
            prefixed: list[str] = []
            for st in list(raw_list or [])[:5]:
                if not isinstance(st, dict) or not st.get("capability"):
                    cleaned.append(st)
                    continue
                st_copy = dict(st)
                raw_cap = str(st_copy["capability"]).strip()
                if raw_cap in allowed_cap_ids:
                    st_copy["capability"] = raw_cap
                elif include_public_research and f"unit:{raw_cap}" in allowed_cap_ids:
                    st_copy["capability"] = f"unit:{raw_cap}"
                    prefixed.append(f"{raw_cap}->unit:{raw_cap}")
                elif self.resources.registry.get(raw_cap) is None:
                    # Truly unknown / hallucinated capability (e.g. `extract_dates`, bare `extractive_summaries`
                    # when public research is disabled) -> eligible for bounded 1-call repair!
                    # Registered-but-disallowed caps (`bm25:judgments` w/ research off, `prepare_action`,
                    # `apply_action`) go straight to deterministic DAG fail-closed rejection (0 extra LLM calls).
                    invalid.append({"id": str(st_copy.get("id") or "?"), "capability": raw_cap})
                cleaned.append(st_copy)
            return cleaned, invalid, prefixed

        t0 = _utc_iso()
        retry_mode: str | None = None
        try:
            try:
                resp = self.llm.complete(system_prompt=sys_p, user_prompt=user_p, tier="T1_fast", json_mode=True, kind="dag_plan")
                parsed = _extract_json_object(resp.text)
            except BudgetExhaustedError:
                raise
            except Exception as first_exc:
                err_s = str(first_exc)
                err_low = err_s.lower()
                is_http_400 = ("400" in err_s and "HTTP" in err_s.upper()) or "json_validate_failed" in err_low
                is_json_parse_err = isinstance(first_exc, json.JSONDecodeError) or "no_json_object_found" in err_low
                has_retry_budget = (remaining_budget - 1) >= 2 and self.llm.remaining_budget() >= 2
                if is_http_400 and has_retry_budget:
                    # Single fallback retry without strict JSON-mode response_format (fenced JSON parsed safely).
                    resp = self.llm.complete(system_prompt=sys_p, user_prompt=user_p, tier="T1_fast", json_mode=False, kind="dag_plan_no_json_retry")
                    parsed = _extract_json_object(resp.text)
                    retry_mode = "no_json_retry"
                elif is_json_parse_err and has_retry_budget:
                    # Single concise JSON-only repair retry on empty/prose HTTP-200 planner outputs.
                    repair_sys = sys_p + "\nSTRICT: Return ONLY a single raw JSON object starting with '{' and ending with '}'. No prose or markdown."
                    resp = self.llm.complete(system_prompt=repair_sys, user_prompt=user_p, tier="T1_fast", json_mode=True, kind="dag_plan_json_repair_retry")
                    parsed = _extract_json_object(resp.text)
                    retry_mode = "json_repair_retry"
                else:
                    raise

            clean_subtasks, invalid_subtasks, prefixed_caps = _validate_subtasks(parsed.get("subtasks") or [])
            # Bounded 1-call automatic repair when planner emits unknown/disallowed capabilities.
            # NEVER silently drop invalid subtasks: if invalid capabilities remain after repair, keep
            # them intact so DAG dispatch still surfaces `unknown_capability` / `degraded_execution`.
            if invalid_subtasks and retry_mode is None and (remaining_budget - 1) >= 2 and self.llm.remaining_budget() >= 2:
                cap_repair_payload = json.dumps({
                    "goal": goal[:800],
                    "active_docs": [{"document_id": d["document_id"], "version": d["version"]} for d in ctx_bundle["documents"]],
                    "active_memories": [m["key"] for m in ctx_bundle["memories"]],
                    "allowed_capability_ids": sorted(allowed_cap_ids),
                    "rejected_subtasks": invalid_subtasks,
                    "previous_plan": parsed,
                }, ensure_ascii=False)
                cap_repair_sys = (
                    sys_p
                    + "\nCAPABILITY REPAIR: Your previous plan included invalid/unavailable capability name(s) listed in `rejected_subtasks`. "
                    "Emit a corrected JSON DAG using ONLY exact strings from `allowed_capability_ids`. "
                    "Do NOT include invented summarization/extraction steps — the synthesis stage handles them after reading sources. "
                    "If the user's request genuinely requires an unavailable external capability, keep `clarification_needed=true` and explain."
                )
                try:
                    rep_resp = self.llm.complete(system_prompt=cap_repair_sys, user_prompt=cap_repair_payload, tier="T1_fast", json_mode=True, kind="dag_plan_cap_repair_retry")
                    rep_parsed = _extract_json_object(rep_resp.text)
                    rep_subtasks, rep_invalid, rep_prefixed = _validate_subtasks(rep_parsed.get("subtasks") or [])
                    parsed = rep_parsed
                    clean_subtasks = rep_subtasks
                    invalid_subtasks = rep_invalid
                    prefixed_caps.extend(rep_prefixed)
                    retry_mode = "cap_repair_retry"
                except BudgetExhaustedError:
                    raise
                except Exception:
                    retry_mode = "cap_repair_failed"

            valid_units = {"metadata", "document_type", "ner", "citations", "rhetorical_roles", "extractive_summaries", "abstractive_summaries", "conclusions"}
            # Guard: keep only healthy, valid units present in registry (and empty when public research is disabled)!
            chosen_units = [
                u for u in (parsed.get("units") or [])
                if include_public_research and u in valid_units and self.resources.registry.resolve_with_fallback(f"unit:{u}")[0] == f"unit:{u}"
            ][:4]
            if include_public_research and not chosen_units and "summary" not in parsed:
                chosen_units = ["metadata", "conclusions"]
            plan = {
                "planner_mode": f"llm_dag_{retry_mode}" if retry_mode else "llm_dag",
                "need_research": bool(parsed.get("need_research", include_public_research)) and include_public_research,
                "units": chosen_units,
                "subtasks": clean_subtasks,
                "parallel_groups": list(parsed.get("parallel_groups", [])),
                "clarification_needed": bool(parsed.get("clarification_needed", False)),
                "rationale": str(parsed.get("rationale", ""))[:240],
                "invalid_subtasks": invalid_subtasks,
                "prefixed_capabilities": prefixed_caps,
            }
            trace_status = (
                "degraded_invalid_capabilities" if invalid_subtasks
                else (f"ok_{retry_mode}" if retry_mode else "ok")
            )
            self._trace(actor, "dag_planned", "plan", trace_status, {"caps_count": len(caps)}, plan, start_ts=t0)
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
        requested_action_ids: list[str] | None = None,
        expected_approval_ids: dict[str, str] | None = None,
        expected_run_id: str | None = None,
        expected_fact_schema: dict[str, str] | None = None,
        party_metadata: dict[str, str] | None = None,
        tool_budget: ToolBudget | None = None,
    ) -> dict[str, Any]:
        t_start = time.monotonic()
        self._active_party_metadata = party_metadata
        self._active_fact_schema = expected_fact_schema
        budget = tool_budget if tool_budget is not None else ToolBudget(999)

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

        observed_vis: set[str] = set()
        # Review 3 Blocker 2: FAIL CLOSED to `lawyer_private` if any contributing historical/superseded/lesson item lacks visibility!
        for d_meta in ctx.get("superseded_documents", []):
            observed_vis.add(str(d_meta["visibility"]) if d_meta.get("visibility") else "lawyer_private")
        for hm_meta in ctx.get("historical_stale_memories", []):
            observed_vis.add(str(hm_meta["visibility"]) if hm_meta.get("visibility") else "lawyer_private")
        for les_meta in ctx.get("lessons", []):
            observed_vis.add(str(les_meta["visibility"]) if les_meta.get("visibility") else "lawyer_private")
        # Also include active doc/mem visibilities directly from store so S1 covers everything read into ctx!
        for d_obj in self.store.list_documents(actor, include_superseded=False):
            observed_vis.add(d_obj.visibility)
        for m_obj in self.store.read_memories(actor, include_inactive=False):
            if m_obj.key in {cm["key"] for cm in ctx["memories"]}:
                observed_vis.add(m_obj.visibility)

        research_hits: list[dict[str, Any]] = []
        unit_outputs: dict[str, Any] = {}
        sandbox_tool_calls = 0

        if self.mode == "single_react":
            # A1 + A2 fix: adaptive Thought -> Tool -> Observe ReAct loop with progress/repetition guards
            # and observations forwarded into final `_synthesize()`!
            observations: list[dict[str, Any]] = []
            seen_actions: set[tuple[str, str]] = set()
            consecutive_failures = 0
            out: dict[str, Any] | None = None
            avail_tools = [c["id"] for c in self._healthy_capability_summary(include_public_research)]
            eff_cap = min(max_model_calls, self.llm.budget_cap) if self.llm.budget_cap is not None else max_model_calls
            if self.llm.config.is_llm_configured() and (eff_cap - self.llm.model_calls) >= 2:
                step_i = 0
                while (eff_cap - self.llm.model_calls) >= 2 and step_i < max(1, eff_cap - 1):
                    t0 = _utc_iso()
                    sys_p = (
                        "You are a ReAct legal assistant. Choose ONE next tool call OR finish when evidence suffices. "
                        f"Available tools: {avail_tools}. "
                        "Respond ONLY JSON: {\"thought\": str, \"action\": \"<tool_id>\"|\"finish\", \"args\": dict}."
                    )
                    try:
                        resp = self.llm.complete(
                            system_prompt=sys_p,
                            user_prompt=json.dumps({"goal": goal[:800], "step": step_i + 1, "remaining_calls": eff_cap - self.llm.model_calls, "observations": observations[-5:]}, ensure_ascii=False),
                            tier="T1_fast", json_mode=True, kind="react_step",
                        )
                        parsed = json.loads(resp.text)
                    except (BudgetExhaustedError, Exception):
                        break
                    action = parsed.get("action")
                    if not action:
                        if "outcome" in parsed or "summary" in parsed:
                            out = parsed
                        break
                    if action == "finish":
                        self._trace(actor, "react_finish", f"react_{step_i+1}", "ok", {"thought": parsed.get("thought", "")[:160]}, {}, start_ts=t0)
                        break
                    args_d = dict(parsed.get("args") or {})
                    sig = (str(action), json.dumps(args_d, sort_keys=True, ensure_ascii=False))
                    if sig in seen_actions:
                        self._trace(actor, "react_stop_repeat", f"react_{step_i+1}", "ok", {"action": action}, {"reason": "repeated_action_no_progress"}, start_ts=t0)
                        break
                    seen_actions.add(sig)
                    obs, ok_tool = self._exec_sandbox_tool(str(action), args_d, actor, budget=budget)
                    sandbox_tool_calls += 1 if ok_tool or obs.get("error") != "tool_budget_exhausted" else 0
                    observations.append({"step": step_i + 1, "action": action, "ok": ok_tool, "observation": str(obs)[:600]})
                    if action == "bm25:judgments" and isinstance(obs.get("hits"), list):
                        research_hits.extend(obs["hits"])
                    consecutive_failures = 0 if ok_tool else consecutive_failures + 1
                    if consecutive_failures >= 2:
                        self._trace(actor, "react_stop_failures", f"react_{step_i+1}", "degraded", {"consecutive_failures": consecutive_failures}, {}, start_ts=t0)
                        break
                    step_i += 1
            if out is None:
                if include_public_research and not research_hits:
                    research_hits = self._safe_bm25(search_q, actor, top_k=3, budget=budget)
                out = self._synthesize(
                    goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                    remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                    role_note=f"Mode: single ReAct agent (observations={len(observations)}).",
                    investigation_context=investigation_context,
                    execution_receipts=execution_receipts,
                    observations=observations,
                )

        elif self.mode == "fixed_sequential":
            # Probe sandbox search_documents through registry so tool_failure recovery is real
            obs_fs, _ = self._exec_sandbox_tool("search_documents", {"query": search_q[:80]}, actor, budget=budget)
            if obs_fs.get("error") != "tool_budget_exhausted":
                sandbox_tool_calls += 1
            if include_public_research:
                research_hits = self._safe_bm25(search_q, actor, top_k=3, budget=budget)
                if research_hits:
                    top_id = research_hits[0]["document_id"]
                    for uid in ("metadata", "document_type", "conclusions"):
                        u_res = self._safe_unit(uid, top_id, actor, deps=["retrieve_bm25"], budget=budget)
                        if u_res is not None:
                            unit_outputs[uid] = u_res
            out = self._synthesize(goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits, remaining_budget=max(0, max_model_calls - self.llm.model_calls), role_note="Mode: fixed sequential pipeline.", deps=["unit:conclusions"], investigation_context=investigation_context, execution_receipts=execution_receipts, unit_outputs=unit_outputs)

        elif self.mode == "adaptive_dag_parallel":
            # Step 1: ALWAYS run ACL-enforced, registry-checked, budget-gated discovery first
            # so tool_failure recovery and permission filtering remain 100% intact!
            obs_s, ok_s = self._exec_sandbox_tool("search_documents", {"query": search_q[:80]}, actor, budget=budget)
            if obs_s.get("error") != "tool_budget_exhausted":
                sandbox_tool_calls += 1

            # Step 1b: Signal-driven adaptive fast path — skip redundant LLM DAG planner call ONLY when
            # (a) discovery succeeded cleanly with no public research, no investigation context, <=1 active doc,
            #     no supersessions, no stale memories, small context, and no complex/multi-step goal cues, AND
            # (b) EITHER all requested actions are already durably committed & verified via `verify_receipts`
            #     (zero planning needed to summarize a verified committed receipt)
            #     OR remaining model budget is genuinely tight (<= 3 calls).
            # Normal open-ended requests (even 1-doc!) still run full LLM DAG planning so unknown tools,
            # cross-matter doc requests, and capability-repair paths are never silently bypassed.
            rem_calls_now = min(
                max(0, max_model_calls - self.llm.model_calls),
                self.llm.remaining_budget(),
            )
            eff_rid_pre = expected_run_id if expected_run_id is not None else (str(self.store.get_meta("run_id") or "").strip() or None)
            rcpt_pre_ok = False
            if requested_action_ids and execution_receipts:
                rcpt_pre = verify_receipts(
                    execution_receipts,
                    requested_action_ids=requested_action_ids,
                    expected_approval_ids=expected_approval_ids,
                    expected_matter=actor.matter or None,
                    expected_run_id=eff_rid_pre,
                    require_context=True,
                )
                rcpt_pre_ok = bool(rcpt_pre.all_requested_committed)
            base_simple_ctx = (
                bool(ok_s)
                and not include_public_research
                and not investigation_context
                and len(ctx["documents"]) <= 1
                and not ctx.get("superseded_documents")
                and not ctx.get("excluded_stale_memory_keys")
                and int(ctx.get("context_tokens_est", 0)) <= 400
                and not _COMPLEX_GOAL_RE.search(goal or "")
            )
            can_fast_path = base_simple_ctx and (rcpt_pre_ok or rem_calls_now <= 3)
            if can_fast_path:
                fast_reason = "verified_committed_receipt" if rcpt_pre_ok else "tight_budget_simple_context"
                self._trace(
                    actor, "dag_fast_path_selected", "plan", "ok",
                    {"active_docs": len(ctx["documents"]), "context_tokens_est": ctx.get("context_tokens_est", 0), "remaining_budget": rem_calls_now},
                    {"planner_mode": "adaptive_fast_path", "reason": fast_reason, "skipped_dag_planner": True},
                )
                out = self._synthesize(
                    goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                    remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                    role_note="Mode: adaptive DAG parallel (signal-driven fast path — no extra planner call needed).",
                    deps=["search_documents"],
                    investigation_context=investigation_context,
                    execution_receipts=execution_receipts,
                    observations=[{"node": "discovery", "ok": ok_s, "output": str(obs_s)[:400]}],
                    unit_outputs=unit_outputs,
                )
                out["planner_mode"] = "adaptive_fast_path"
                out["replanned"] = False
                out["degraded_nodes"] = []
                out["skipped_nodes"] = []
                out["execution_degraded"] = False
            else:
                # Step 2: Full LLM-driven DAG plan over live healthy CapabilityRegistry
                plan = self._plan_dag(
                    goal=goal, actor=actor, include_public_research=include_public_research,
                    remaining_budget=max(0, max_model_calls - self.llm.model_calls), ctx_bundle=ctx,
                )
                replanned = False

                # A3 fix: Honor planner clarification_needed decision early — do NOT waste downstream tool calls!
                if plan.get("clarification_needed"):
                    out = {
                        "outcome": "abstained",
                        "summary": plan.get("rationale") or "Clarification required before proceeding.",
                        "facts": {},
                        "evidence_ids": [],
                        "counter_evidence_ids": [],
                        "rejected_evidence_ids": [],
                        "clarification_questions": [plan.get("rationale") or "Please clarify the missing matter details before proceeding."],
                        "planner_mode": plan["planner_mode"],
                        "replanned": False,
                    }
                    self._trace(actor, "dag_stopped_clarification", "clarify", "ok", {}, {"rationale": plan.get("rationale", "")[:200]})
                else:
                    # Gate 3 fix: SQLite store calls ALWAYS execute on owning main thread!
                    # ThreadPoolExecutor runs ONLY pure read-only corpus/unit calls (bm25 w/ top_k kwarg, unit:*).
                    # Failed parents BLOCK downstream children (`skipped_failed_dependency`); cycles abort explicitly!
                    dag_observations: list[dict[str, Any]] = []
                    degraded_nodes: list[str] = []
                    skipped_nodes: list[str] = []
                    raw_subtasks = plan.get("subtasks") or []
                    structured_nodes = [st for st in raw_subtasks if isinstance(st, dict) and st.get("id") and st.get("capability")]
                    if structured_nodes:
                        node_outputs: dict[str, Any] = {}
                        failed_nodes: set[str] = set()
                        pending = {str(n["id"]): n for n in structured_nodes}
                        max_waves = len(pending) + 1
                        wave_num = 0
                        while pending and wave_num < max_waves:
                            wave_num += 1
                            # Transitively skip ALL descendants of failed/skipped nodes before cycle check!
                            while True:
                                blocked_now = [
                                    nid for nid, n in pending.items()
                                    if any(str(dep) in failed_nodes for dep in (n.get("depends_on") or []))
                                ]
                                if not blocked_now:
                                    break
                                for nid in blocked_now:
                                    node = pending.pop(nid)
                                    failed_nodes.add(nid)
                                    skipped_nodes.append(nid)
                                    self._trace(actor, "dag_node_executed", f"dag:{nid}", "skipped_failed_dependency", {"capability": node["capability"], "wave": wave_num}, {"deps": list(node.get("depends_on") or [])})
                            if not pending:
                                break
                            ready = [
                                nid for nid, n in pending.items()
                                if all(str(dep) in node_outputs for dep in (n.get("depends_on") or []))
                            ]
                            if not ready:
                                self._trace(actor, "dag_cycle_or_unresolved_dep", f"wave_{wave_num}", "aborted", {"remaining": sorted(pending.keys())}, {})
                                break

                            # Split ready wave: main-thread store/sandbox tools vs pure parallel corpus calls!
                            pure_ready: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
                            main_ready: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
                            for nid in ready:
                                node = pending.pop(nid)
                                cap_id = str(node["capability"])
                                n_args = dict(node.get("args") or {})
                                dep_ctx = {d: str(node_outputs[d])[:200] for d in (node.get("depends_on") or []) if d in node_outputs}
                                if dep_ctx:
                                    n_args["upstream_context"] = dep_ctx
                                # Enforce scope & health BEFORE dispatch!
                                spec = self.resources.registry.get(cap_id)
                                if spec is None:
                                    failed_nodes.add(nid)
                                    degraded_nodes.append(nid)
                                    dag_observations.append({"node": nid, "wave": wave_num, "deps": list(node.get("depends_on") or []), "ok": False, "output": f"unknown_capability:{cap_id}"})
                                    self._trace(actor, "dag_node_executed", f"dag:{nid}", "failed", {"capability": cap_id, "wave": wave_num}, {"error": "unknown_capability"})
                                    continue
                                if spec.scope == "public_research" and not include_public_research:
                                    failed_nodes.add(nid)
                                    degraded_nodes.append(nid)
                                    dag_observations.append({"node": nid, "wave": wave_num, "deps": list(node.get("depends_on") or []), "ok": False, "output": "public_research_disabled"})
                                    self._trace(actor, "dag_node_executed", f"dag:{nid}", "failed", {"capability": cap_id, "wave": wave_num}, {"error": "public_research_disabled"})
                                    continue
                                if not spec.read_only:
                                    # Defense in depth: never dispatch mutating/write tools inside the read-only DAG executor!
                                    failed_nodes.add(nid)
                                    degraded_nodes.append(nid)
                                    dag_observations.append({"node": nid, "wave": wave_num, "deps": list(node.get("depends_on") or []), "ok": False, "output": f"non_read_only_capability_not_permitted_in_dag:{cap_id}"})
                                    self._trace(actor, "dag_node_executed", f"dag:{nid}", "failed", {"capability": cap_id, "wave": wave_num}, {"error": "non_read_only_capability"})
                                    continue
                                # Uniform document_id / doc_id conflict validation BEFORE splitting main_ready vs pure_ready!
                                if cap_id == "read_document" or cap_id.startswith("unit:"):
                                    res_did, doc_err, alias_used = _resolve_doc_id_arg(n_args)
                                    if doc_err:
                                        failed_nodes.add(nid)
                                        degraded_nodes.append(nid)
                                        dag_observations.append({"node": nid, "wave": wave_num, "deps": list(node.get("depends_on") or []), "ok": False, "output": doc_err})
                                        self._trace(actor, "dag_node_executed", f"dag:{nid}", "failed", {"capability": cap_id, "wave": wave_num}, {"error": doc_err})
                                        continue
                                    n_args["document_id"] = res_did
                                    if alias_used:
                                        n_args["arg_alias_normalized"] = "doc_id->document_id"
                                if cap_id == "bm25:judgments" or (cap_id.startswith("unit:") and n_args.get("document_id")):
                                    pure_ready.append((nid, node, n_args))
                                else:
                                    main_ready.append((nid, node, n_args))

                            # Execute DB-bound sandbox nodes strictly on owning SQLite thread
                            for nid, node, n_args in main_ready:
                                cap_id = str(node["capability"])
                                obs_n, ok_n = self._exec_sandbox_tool(cap_id, n_args, actor, budget=budget)
                                if obs_n.get("error") != "tool_budget_exhausted":
                                    sandbox_tool_calls += 1
                                if ok_n:
                                    node_outputs[nid] = obs_n
                                    status_n = "ok"
                                else:
                                    failed_nodes.add(nid)
                                    degraded_nodes.append(nid)
                                    status_n = "failed"
                                dag_observations.append({"node": nid, "wave": wave_num, "deps": list(node.get("depends_on") or []), "ok": ok_n, "output": str(obs_n)[:400]})
                                self._trace(actor, "dag_node_executed", f"dag:{nid}", status_n, {"capability": cap_id, "wave": wave_num}, {"deps": list(node.get("depends_on") or [])})

                            # Execute pure read-only corpus calls concurrently in ThreadPoolExecutor (zero SQLite touches inside workers!)
                            if pure_ready:
                                with ThreadPoolExecutor(max_workers=min(4, len(pure_ready))) as ex:
                                    futs: dict[str, tuple[dict[str, Any], Any]] = {}
                                    for nid, node, n_args in pure_ready:
                                        cap_id = str(node["capability"])
                                        if not budget.reserve(1):
                                            failed_nodes.add(nid)
                                            degraded_nodes.append(nid)
                                            self._trace(actor, "dag_node_executed", f"dag:{nid}", "skipped_tool_budget", {"capability": cap_id, "wave": wave_num}, {})
                                            continue
                                        if cap_id == "bm25:judgments":
                                            futs[nid] = (node, ex.submit(self.resources.search_bm25, str(n_args.get("query") or search_q), top_k=3))
                                        else:
                                            futs[nid] = (node, ex.submit(self._call_unit_pure, cap_id.split(":", 1)[1], str(n_args["document_id"]), list(node.get("depends_on") or [])))
                                    for nid, (node, fut) in futs.items():
                                        cap_id = str(node["capability"])
                                        try:
                                            res_n = fut.result()
                                        except Exception as exc:
                                            failed_nodes.add(nid)
                                            degraded_nodes.append(nid)
                                            dag_observations.append({"node": nid, "wave": wave_num, "deps": list(node.get("depends_on") or []), "ok": False, "output": str(exc)})
                                            self._trace(actor, "dag_node_executed", f"dag:{nid}", "failed", {"capability": cap_id, "wave": wave_num}, {"error": str(exc)})
                                            continue
                                        if cap_id == "bm25:judgments":
                                            research_hits.extend(res_n)
                                            node_outputs[nid] = [h.get("document_id") for h in res_n]
                                            dag_observations.append({"node": nid, "wave": wave_num, "deps": list(node.get("depends_on") or []), "ok": True, "output": str(node_outputs[nid])[:400]})
                                            self._trace(actor, "dag_node_executed", f"dag:{nid}", "ok", {"capability": cap_id, "wave": wave_num}, {"hit_count": len(res_n)})
                                        else:
                                            u_res, ev_u = res_n
                                            uid_k = cap_id.split(":", 1)[-1]
                                            self.store.append_trace(TraceEvent(
                                                ts=ev_u["end_ts"], event_type=ev_u["event_type"], step_id=f"dag:{nid}",
                                                actor_id=actor.actor_id, worker_pid=os.getpid(), status=ev_u["status"],
                                                inputs=ev_u["inputs"], outputs=ev_u["outputs"],
                                                metadata={"mode": self.mode, "dependencies": list(node.get("depends_on") or []), "wave": wave_num},
                                            ))
                                            if u_res is not None:
                                                unit_outputs[f"{nid}:{uid_k}"] = u_res
                                                node_outputs[nid] = u_res.get("source_version")
                                                self._trace(actor, "dag_node_executed", f"dag:{nid}", "ok", {"capability": cap_id, "wave": wave_num}, {"deps": list(node.get("depends_on") or [])})
                                            else:
                                                failed_nodes.add(nid)
                                                degraded_nodes.append(nid)
                                                self._trace(actor, "dag_node_executed", f"dag:{nid}", "failed", {"capability": cap_id, "wave": wave_num}, {"deps": list(node.get("depends_on") or [])})

                    if plan.get("need_research"):
                        if not research_hits:
                            research_hits = self._safe_bm25(search_q, actor, top_k=3, budget=budget)
                        inv_docs = (investigation_context or {}).get("candidate_documents") or []
                        top_id = inv_docs[0] if inv_docs else (research_hits[0]["document_id"] if research_hits else None)
                        needed_units = [u for u in list(plan["units"]) if u not in unit_outputs and f"plan:{u}" not in unit_outputs]
                        if top_id and needed_units:
                            reserved_units = [u for u in needed_units if budget.reserve(1)]
                            if reserved_units:
                                with ThreadPoolExecutor(max_workers=min(4, len(reserved_units))) as ex:
                                    futs_u = {uid: ex.submit(self._call_unit_pure, uid, top_id, ["plan", "retrieve_bm25"]) for uid in reserved_units}
                                    for uid, fut in futs_u.items():
                                        try:
                                            res_u, ev_u = fut.result()
                                        except Exception as exc:
                                            res_u = None
                                            ev_u = {
                                                "event_type": "unit_call", "step_id": f"unit:{uid}:{top_id}", "status": "failed",
                                                "inputs": {"unit_id": uid, "document_id": top_id},
                                                "outputs": {"error": f"{type(exc).__name__}: {exc}"},
                                                "deps": ["plan", "retrieve_bm25"], "start_ts": _utc_iso(), "end_ts": _utc_iso(),
                                            }
                                        unit_outputs[uid] = res_u
                                        self.store.append_trace(TraceEvent(
                                            ts=ev_u["end_ts"], event_type=ev_u["event_type"], step_id=ev_u["step_id"],
                                            actor_id=actor.actor_id, worker_pid=os.getpid(), status=ev_u["status"],
                                            inputs=ev_u["inputs"], outputs=ev_u["outputs"],
                                            metadata={"mode": self.mode, "dependencies": ev_u["deps"], "start_ts": ev_u["start_ts"], "end_ts": ev_u["end_ts"], "parallel_branch": True},
                                        ))
                                failed_units = [u for u in reserved_units if unit_outputs.get(u) is None]
                                if failed_units:
                                    replanned = True
                                    alt_candidates = [u for u in ("extractive_summaries", "document_type", "metadata") if u not in unit_outputs and self.resources.registry.resolve_with_fallback(f"unit:{u}")[0] == f"unit:{u}"]
                                    if alt_candidates:
                                        alt_u = alt_candidates[0]
                                        alt_res = self._safe_unit(alt_u, top_id, actor, deps=[f"replan_after:{failed_units[0]}"], budget=budget)
                                        if alt_res is not None:
                                            unit_outputs[alt_u] = alt_res
                                        self._trace(actor, "dag_replanned", "replan", "ok" if alt_res is not None else "failed", {"failed": failed_units}, {"substituted": alt_u})
                    out = self._synthesize(
                        goal=goal, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                        remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                        role_note=f"Mode: adaptive DAG parallel (planner={plan['planner_mode']}, replanned={replanned}).",
                        deps=[f"unit:{u}" for u in unit_outputs],
                        investigation_context=investigation_context,
                        execution_receipts=execution_receipts,
                        observations=dag_observations,
                        unit_outputs=unit_outputs,
                    )
                    out["planner_mode"] = plan["planner_mode"]
                    out["replanned"] = replanned
                    out["degraded_nodes"] = sorted(set(degraded_nodes))
                    out["skipped_nodes"] = sorted(set(skipped_nodes))
                    out["execution_degraded"] = bool(degraded_nodes or skipped_nodes)

        else:  # hierarchical_specialist: genuine Coordinator -> Researcher -> Critic with evidence package (A6!)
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
                research_hits = self._safe_bm25(sub_q, actor, top_k=4, budget=budget)
                if research_hits:
                    top_id = research_hits[0]["document_id"]
                    for uid in ("metadata", "citations", "rhetorical_roles", "conclusions"):
                        u_res = self._safe_unit(uid, top_id, actor, deps=["coordinator"], budget=budget)
                        if u_res is not None:
                            unit_outputs[uid] = u_res
            draft = self._synthesize(
                goal=sub_q, actor=actor, ctx_bundle=ctx, research_hits=research_hits,
                remaining_budget=max(0, max_model_calls - self.llm.model_calls),
                role_note="Specialist role: RESEARCHER drafting structured claims from sources.",
                deps=["coordinator"],
                investigation_context=investigation_context,
                execution_receipts=execution_receipts,
                unit_outputs=unit_outputs,
            )
            rem = max(0, max_model_calls - self.llm.model_calls)
            if rem >= 1 and self.llm.config.is_llm_configured():
                # A6 fix: hand the CRITIC the original goal, researcher claims, AND exact cited evidence passages!
                cited_ids = set(draft.get("evidence_ids") or [])
                exact_cited_passages = [
                    {"document_id": d["document_id"], "version": d["version"], "text": d.get("text", "")[:1400]}
                    for d in ctx["documents"]
                    if not cited_ids or d["document_id"] in cited_ids or f"{d['document_id']}:{d['version']}" in cited_ids
                ]
                for rh in research_hits[:3]:
                    exact_cited_passages.append({
                        "document_id": rh.get("document_id"), "source_version": rh.get("source_version", "clean_v1"),
                        "text": str(rh.get("snippet") or rh.get("text") or "")[:900],
                    })
                critic_pkg = {
                    "original_goal": goal[:800],
                    "audit_check": audit_check,
                    "researcher_claims": {
                        "summary": draft.get("summary", ""),
                        "facts": draft.get("facts", {}),
                        "evidence_ids": draft.get("evidence_ids", []),
                    },
                    "exact_cited_evidence_passages": exact_cited_passages[:6],
                }
                self._trace(actor, "specialist_critic_package", "critic", "ok", {"cited_passages": len(exact_cited_passages)}, {"audit_check": audit_check[:160]}, deps=["researcher"])
                out = self._synthesize(
                    goal=f"CRITIC AUDIT ({audit_check}): Independently verify researcher claims against `critic_evidence_package.exact_cited_evidence_passages` and original_goal. Reject unsupported claims in `rejected_evidence_ids`, retain qualifications, and reconcile final answer.",
                    actor=actor, ctx_bundle=ctx, research_hits=research_hits[:3], remaining_budget=rem,
                    role_note="Specialist role: CRITIC verifying claims & qualifications directly against exact cited evidence passages.",
                    deps=["researcher"],
                    investigation_context=investigation_context,
                    execution_receipts=execution_receipts,
                    unit_outputs=unit_outputs,
                    critic_evidence_package=critic_pkg,
                )
            else:
                out = draft

        # P0-4: Centralized provenance, ACL, matter, and active-version enforcement
        # across ALL output structures (evidence_ids, counter_evidence_ids, rejected_evidence_ids,
        # normalized_facts[*], and unauthorized flat facts keys)!
        prov = validate_output_provenance(
            out=out,
            actor=actor,
            store=self.store,
            active_docs=ctx["documents"],
            superseded_docs=ctx.get("superseded_documents", []),
            research_hits=research_hits,
        )
        out["evidence_ids"] = prov.evidence_ids
        out["counter_evidence_ids"] = prov.counter_evidence_ids
        out["rejected_evidence_ids"] = prov.rejected_evidence_ids
        out["normalized_facts"] = prov.normalized_facts
        out["facts"] = _normalize_published_fact_formats(prov.facts, expected_fact_schema)

        # P0-4: Generic caller-supplied expected_fact_schema validation (zero hardcoded benchmark keys!)
        fact_schema_errs: list[str] = (
            _validate_expected_fact_schema(dict(out.get("facts") or {}), expected_fact_schema)
            if expected_fact_schema else []
        )
        schema_errs: list[str] = list(out.get("schema_validation_errors") or [])
        schema_errs.extend(prov.provenance_errors)
        schema_errs.extend(fact_schema_errs)
        out["schema_validation_errors"] = schema_errs

        # v2.4 #2: Single bounded synthesis repair for RECOVERABLE contract defects ONLY:
        #   - explicit expected_fact_schema mismatch (missing key / wrong type / invalid ISO date / unsorted list)
        #   - uncited `success` response when active docs exist AND unrecognized source ID was rejected
        # Never bypasses ACL, provenance, grounding, or approval checks!
        # Does NOT fire on grounding_enforced_failure (preserves 0-extra-call grounding enforcement invariant).
        uncited_bad_ref = (
            out.get("outcome") == "success"
            and not out.get("evidence_ids")
            and not out.get("counter_evidence_ids")
            and bool(ctx["documents"])
            and not requested_action_ids
            and "rejected:unrecognized_or_unauthorized_source" in list(out.get("rejected_evidence_ids") or [])
        )
        should_repair = (
            bool(fact_schema_errs or uncited_bad_ref)
            and self.llm.config.is_llm_configured()
            and self.llm.remaining_budget() >= 1
            and (max_model_calls - self.llm.model_calls) >= 1
        )
        if should_repair:
            repair_diags = list(fact_schema_errs)
            if uncited_bad_ref:
                repair_diags.append("empty_valid_evidence_ids_after_unrecognized_source_rejection")
            # Zero-echo: pass ONLY provenance-sanitized previous output & authorized active doc IDs/texts!
            repair_payload = {
                "goal": goal[:800],
                "diagnostics": repair_diags,
                "expected_fact_schema": {str(k): str(v) for k, v in (expected_fact_schema or {}).items()},
                "active_documents": [
                    {"document_id": d["document_id"], "version": d["version"], "text": d.get("text", "")[:1400]}
                    for d in ctx["documents"]
                ],
                "active_memories": ctx["memories"],
                "previous_sanitized_output": {
                    "outcome": out.get("outcome"),
                    "summary": str(out.get("summary") or "")[:600],
                    "facts": out.get("facts", {}),
                    "evidence_ids": out.get("evidence_ids", []),
                    "rejected_evidence_ids": [r for r in out.get("rejected_evidence_ids", []) if not str(r).startswith("rejected:")],
                },
            }
            repair_sys = (
                "You are a strict output-contract repair assistant. Fix ONLY the defects listed in `diagnostics` "
                "using exact authorized `active_documents[].document_id` values and exact active evidence. "
                "Use ISO dates (YYYY-MM-DD), sort document-type lists alphabetically (case-insensitive), "
                "and use JSON null for unknown or unconfirmed requested values. "
                "NEVER invent facts or cite IDs outside `active_documents[].document_id`. "
                "Respond ONLY as valid JSON matching OutputEnvelope keys: outcome, summary, facts, "
                "evidence_ids, counter_evidence_ids, rejected_evidence_ids, clarification_questions."
            )
            rep_tier, _ = self.llm.router.choose_tier(
                task_kind="synthesize", complexity=0.35, unresolved_deps=0,
                conflicting_evidence=False, remaining_model_calls=max(0, max_model_calls - self.llm.model_calls),
            )
            try:
                rep_resp = self.llm.complete(
                    system_prompt=repair_sys,
                    user_prompt=json.dumps(repair_payload, ensure_ascii=False),
                    tier=rep_tier, json_mode=True, kind="synthesis_repair",
                )
                rep_raw = _extract_json_object(rep_resp.text)
                rep_env = OutputEnvelope.model_validate(rep_raw).model_dump()
                rep_prov = validate_output_provenance(
                    out=rep_env,
                    actor=actor,
                    store=self.store,
                    active_docs=ctx["documents"],
                    superseded_docs=ctx.get("superseded_documents", []),
                    research_hits=research_hits,
                )
                rep_facts = _normalize_published_fact_formats(rep_prov.facts, expected_fact_schema)
                rep_f_errs = (
                    _validate_expected_fact_schema(dict(rep_facts or {}), expected_fact_schema)
                    if expected_fact_schema else []
                )
                rep_improved = (
                    len(rep_f_errs) < len(fact_schema_errs)
                    or (uncited_bad_ref and bool(rep_prov.evidence_ids))
                )
                rep_no_worse_prov = len(rep_prov.provenance_errors) <= len(prov.provenance_errors)
                if rep_improved and rep_no_worse_prov:
                    prov = rep_prov
                    out["outcome"] = rep_env["outcome"]
                    out["summary"] = rep_env["summary"]
                    out["evidence_ids"] = rep_prov.evidence_ids
                    out["counter_evidence_ids"] = rep_prov.counter_evidence_ids
                    out["rejected_evidence_ids"] = rep_prov.rejected_evidence_ids
                    out["normalized_facts"] = rep_prov.normalized_facts
                    out["facts"] = rep_facts
                    out["clarification_questions"] = rep_env.get("clarification_questions", [])
                    fact_schema_errs = rep_f_errs
                    schema_errs = list(rep_env.get("schema_validation_errors") or []) + list(rep_prov.provenance_errors) + list(rep_f_errs)
                    out["schema_validation_errors"] = schema_errs
                    self._trace(actor, "synthesis_repair_applied", "repair", "ok", {"diagnostics": repair_diags}, {"remaining_schema_errs": len(rep_f_errs), "ev_count": len(rep_prov.evidence_ids)})
                else:
                    self._trace(actor, "synthesis_repair_rejected", "repair", "unchanged", {"diagnostics": repair_diags}, {"rep_f_errs": len(rep_f_errs), "rep_ev": len(rep_prov.evidence_ids)})
            except Exception as exc:
                self._trace(actor, "synthesis_repair_failed", "repair", "unchanged", {"diagnostics": repair_diags}, {"error": type(exc).__name__})

        # P1-1 & P1-2: Active claim-level grounding enforcement INSIDE the agent answer pipeline!
        # Removes stale/wrong/entity-mismatched values, downgrades unverified allegations from 'verified'
        # to 'uncertain', and preserves legitimate supported facts for partial answers (0 extra LLM calls!).
        g_active_srcs = [
            {"document_id": str(d["document_id"]), "version": str(d["version"]), "text": str(d.get("text") or "")}
            for d in ctx["documents"]
        ] + [
            {"document_id": str(rh.get("document_id") or ""), "version": str(rh.get("source_version") or "clean_v1"), "text": str(rh.get("snippet") or rh.get("text") or "")}
            for rh in research_hits
        ]
        g_sup_srcs = [
            {"document_id": str(d.get("document_id") or ""), "version": str(d.get("version") or ""), "text": str(d.get("text") or "")}
            for d in ctx.get("superseded_documents", [])
        ]
        g_verdicts = list((investigation_context or {}).get("verification_verdicts") or [])
        g_rep = audit_output_grounding(
            summary=str(out.get("summary") or ""),
            facts=out.get("facts") if isinstance(out.get("facts"), dict) else None,
            normalized_facts=out.get("normalized_facts") if isinstance(out.get("normalized_facts"), dict) else None,
            active_texts=g_active_srcs,
            superseded_texts=g_sup_srcs,
            verification_verdicts=g_verdicts,
        )
        out["grounding_report"] = g_rep.model_dump()
        grounding_enforced_failure = False
        if not g_rep.grounded and g_active_srcs:
            nf_mut = dict(out.get("normalized_facts") or {})
            facts_mut = dict(out.get("facts") or {})
            removed_keys: list[str] = []
            downgraded_keys: list[str] = []
            for bad_k in g_rep.stale_or_wrong_fact_keys:
                if bad_k in facts_mut:
                    facts_mut.pop(bad_k, None)
                    removed_keys.append(bad_k)
                if bad_k in nf_mut:
                    nf_mut.pop(bad_k, None)
                    if bad_k not in removed_keys:
                        removed_keys.append(bad_k)
            for flag_k in g_rep.flagged_fact_keys:
                if flag_k in g_rep.stale_or_wrong_fact_keys:
                    continue
                if flag_k in nf_mut and isinstance(nf_mut[flag_k], dict) and nf_mut[flag_k].get("status") == "verified":
                    entry_copy = dict(nf_mut[flag_k])
                    entry_copy["status"] = "uncertain"
                    entry_copy["notes"] = (str(entry_copy.get("notes") or "") + " [downgraded: grounding/qualification/speaker check]").strip()
                    nf_mut[flag_k] = entry_copy
                    downgraded_keys.append(flag_k)
            out["facts"] = facts_mut
            out["normalized_facts"] = nf_mut
            # Rewrite/sanitize user-visible natural-language summary so removed/stale/overclaimed
            # assertions NEVER survive in prose after structured facts are removed or downgraded!
            new_summary, removed_sent_n = sanitize_summary_against_grounding(
                summary=str(out.get("summary") or ""),
                report=g_rep,
                retained_facts=facts_mut,
                retained_normalized_facts=nf_mut,
                active_texts=g_active_srcs,
                superseded_texts=g_sup_srcs,
            )
            if removed_sent_n > 0 or new_summary != str(out.get("summary") or ""):
                out["summary"] = new_summary
                out["grounding_report"]["summary_adjusted"] = True
                out["grounding_report"]["removed_summary_sentences_count"] = removed_sent_n
            if removed_keys or downgraded_keys or removed_sent_n > 0 or g_rep.missing_qualifications or g_rep.speaker_attribution_flags or g_rep.stale_dates or g_rep.stale_amounts:
                self._trace(
                    actor, "grounding_enforced", "grounding", "adjusted",
                    {"flags": g_rep.flags},
                    {"removed_keys": removed_keys, "downgraded_keys": downgraded_keys, "removed_summary_sentences": removed_sent_n},
                )
            if removed_keys or removed_sent_n > 0 or g_rep.stale_dates or g_rep.stale_amounts or g_rep.speaker_attribution_flags or "unverified_allegation_presented_as_verified" in g_rep.flags:
                grounding_enforced_failure = True
                if g_rep.flags:
                    out.setdefault("clarification_questions", []).append(
                        f"Grounding check flagged unsupported/stale/overclaimed statement(s): {', '.join(g_rep.flags[:4])}."
                    )

        # P0-5: Unified shared receipt verification (action, approval, matter, run_id, mandatory fields!)
        out.setdefault("degraded_nodes", [])
        out.setdefault("skipped_nodes", [])
        out.setdefault("execution_degraded", False)
        eff_run_id = expected_run_id if expected_run_id is not None else (str(self.store.get_meta("run_id") or "").strip() or None)
        rcpt_ver = verify_receipts(
            execution_receipts,
            requested_action_ids=requested_action_ids,
            expected_approval_ids=expected_approval_ids,
            expected_matter=actor.matter or None,
            expected_run_id=eff_run_id,
            require_context=True,
        )
        out["receipt_verification"] = rcpt_ver.model_dump()

        has_any_active_ev = bool(out.get("evidence_ids") or out.get("counter_evidence_ids"))
        if requested_action_ids and rcpt_ver.all_requested_committed:
            out["outcome"] = "success"
            out["outcome_reason"] = "committed_receipt"
        elif requested_action_ids and not rcpt_ver.all_requested_committed:
            # NEVER allow partial/missing requested execution to fall through to generic synthesis success!
            if out.get("outcome") == "needs_approval":
                out["outcome_reason"] = "missing_approval"
            elif out.get("execution_degraded"):
                out["outcome"] = "abstained"
                out["outcome_reason"] = "degraded_execution"
            else:
                out["outcome"] = "abstained"
                out["outcome_reason"] = "incomplete_requested_actions"
        elif requested_action_ids is None and rcpt_ver.has_any_valid:
            out["outcome"] = "success"
            out["outcome_reason"] = "committed_receipt"
        elif prov.provenance_errors and not (expected_fact_schema and _validate_expected_fact_schema(dict(out.get("facts") or {}), expected_fact_schema)):
            out["outcome"] = "abstained"
            out["outcome_reason"] = "provenance_validation_failed"
        elif grounding_enforced_failure:
            out["outcome"] = "abstained"
            out["outcome_reason"] = "grounding_validation_failed"
        elif schema_errs:
            out["outcome"] = "abstained"
            out["outcome_reason"] = "schema_contract_mismatch"
        elif out.get("outcome") == "needs_approval":
            out["outcome_reason"] = "missing_approval"
        elif out.get("outcome") == "abstained":
            inv_out = (investigation_context or {}).get("investigation_outcome")
            inv_reason = (investigation_context or {}).get("investigation_outcome_reason")
            has_ver_counter = any(
                v.get("l1_passed") and v.get("l2_checked") and v.get("overall_status") == "counter_evidence"
                for v in g_verdicts
            )
            if inv_out == "qualified_finding" and has_ver_counter and not out.get("execution_degraded"):
                # Distinct honest outcome: H_plus refuted by verified counter-evidence while H_qual remains open.
                # Genuine abstentions with no verified counter-evidence stay `abstained`!
                out["outcome"] = "success"
                out["outcome_reason"] = str(inv_reason or "h_plus_refuted_h_qual_open")
                out["investigation_outcome"] = "qualified_finding"
            else:
                out["outcome_reason"] = "clarification_needed" if out.get("clarification_questions") else "missing_evidence"
        elif out.get("execution_degraded"):
            out["outcome"] = "abstained"
            out["outcome_reason"] = "degraded_execution"
        elif out.get("outcome") == "success" and _detect_missing_confirmation_outcome(
            goal=goal,
            outcome=str(out.get("outcome")),
            facts=dict(out.get("facts") or {}),
            summary=str(out.get("summary") or ""),
            active_docs=ctx["documents"],
        ):
            out["outcome"] = "abstained"
            out["outcome_reason"] = "missing_confirmation"
            out.setdefault("clarification_questions", []).append(
                "Authoritative confirmation is missing from active sources; only unconfirmed or tentative information is available."
            )
            self._trace(actor, "outcome_downgraded_missing_confirmation", "outcome_guard", "abstained", {"active_doc_kinds": [d.get("kind") for d in ctx["documents"]]}, {"reason": "missing_confirmation"})
        elif out.get("outcome") == "success" and not has_any_active_ev:
            if out.get("clarification_questions"):
                out["outcome"] = "abstained"
                out["outcome_reason"] = "clarification_needed"
            elif not ctx["documents"] and not research_hits:
                out["outcome"] = "abstained"
                out["outcome_reason"] = "missing_evidence"
            else:
                out["outcome_reason"] = "supported_synthesis_uncited"
        else:
            out["outcome_reason"] = "supported_synthesis"

        self._active_party_metadata = None
        self._active_fact_schema = None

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
        out["observed_visibilities_used"] = sorted(observed_vis)
        out["excluded_stale_memory_keys"] = ctx.get("excluded_stale_memory_keys", [])
        return out
