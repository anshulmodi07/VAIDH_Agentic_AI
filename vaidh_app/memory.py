"""Task 2: Four memory/context strategies + Experiential Lesson Admission & Transfer Gate.

Strategies (all ACL-enforced pre-assembly):
1. `recent_only`               — sliding window of most recent active records (baseline)
2. `full_raw`                  — all permitted records uncompressed (bloat/distraction comparison)
3. `structured_acl`            — structured active memories + naive truncation (NO dep-graph repair, NO lessons)
4. `graph_repair_experiential` — proposed: versioned + Dep-Graph stale warnings + 2-stage
                                 qualification-preserving compression + optional experiential lessons

Controlled experiential-learning toggle:
Set `enable_lessons=False` vs `enable_lessons=True` on `graph_repair_experiential` to vary
EXACTLY ONE component while holding memory, compression, and dep graph identical!
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Literal

from .acl import strictest_visibility
from .compressor import naive_truncate_compress, qualification_preserving_compress
from .resources import CorpusResources
from .schemas import ActorScope, ExperientialLesson, MemoryRecord, Visibility
from .store import SQLiteStore

MemoryStrategy = Literal[
    "recent_only",
    "full_raw",
    "structured_acl",
    "graph_repair_experiential",
]

# Generic safeguard against leaking case-specific entities into generalized lessons (zero fixture IDs!)
_ENTITY_LEAK_PATTERNS = [
    re.compile(r"\b[A-Z]{2,6}-\d{4}-\d+\b"),                     # INV-2026-017, PO-2026-17, CASE-2025-99
    re.compile(r"\b[A-Z]{1,4}-[A-Z]{3,10}-\d{2,}\b"),           # Any prefixed matter/txn ref code
    re.compile(r"\b(?:INR|USD|EUR|GBP|Rs\.?)\s*[\d,]+(?:\.\d+)?\b", re.I),
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),                       # ISO dates
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),                # Email addresses
    re.compile(r"\b(?:\+?\d[\d\s-]{8,14}\d)\b"),                # Phone numbers
]


def scrub_lesson_entities(text: str) -> tuple[str, list[str]]:
    """Replace case-specific identifiers/amounts/dates with placeholders as a secondary safeguard.

    NOTE: Scrubbing is NOT proof of confidentiality — derived lessons still inherit source
    matter_scope & visibility restrictions!
    """
    scrubbed = text
    hits: list[str] = []
    for pat in _ENTITY_LEAK_PATTERNS:
        for m in pat.findall(scrubbed):
            hits.append(str(m))
        scrubbed = pat.sub("[REDACTED_IDENTIFIER]", scrubbed)
    return scrubbed, hits


class ExperientialLessonGate:
    """Strict admission, ACL-scoped retrieval & lightweight utility tracking for lessons."""

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store

    def admit_lesson(
        self,
        *,
        trigger_pattern: str,
        failure_mode: str,
        rule: str,
        counter_conditions: str,
        source_run_id: str,
        source_matter: str | None,
        source_visibilities: list[Visibility],
        verified_by: str = "system_invariant",
        verified_outcome_ok: bool = False,
        evidence_trace_seq: int | None = None,
    ) -> dict[str, Any]:
        """M5 + Review 3 fix: Require explicit success AND a verifiable trace in SQLite (no arbitrary run IDs!)."""
        if not verified_outcome_ok:
            return {"admitted": False, "reason": "unverified_or_failed_outcome"}
        if len(trigger_pattern.strip()) < 8 or len(rule.strip()) < 15:
            return {"admitted": False, "reason": "too_short_or_unspecific"}
        # Review 6 Root Fix: Full causal-chain verification across ALL trace rows for `source_run_id`!
        # - Explicit `run_id` / `source_run_id` fields MUST agree with `source_run_id` (step_id alone never overrides a mismatch!).
        # - Contradictory sibling evidence anywhere in the same run blocks admission unconditionally.
        # - Timeout/duplicate/reconcile lessons require ALL 3 independent proofs (reconciliation event,
        #   actual receipt reference + `receipt_verified is True`, AND explicit integer `duplicate_effects == 0`).
        # - Fallback recovery lessons require explicit positive `recovered_via_fallback is True` AND `compatible_fallback is True`.
        import json as _json
        fm_low = (failure_mode or "").lower()
        needs_receipt_proof = any(tok in fm_low for tok in ("timeout", "duplicate", "reconcile"))
        needs_fallback_proof = any(tok in fm_low for tok in ("tool_fault", "fallback", "unavailable"))
        reconcile_events = {"approved_action_reconcile", "timeout_reconcile_verified", "recovery_verified"}
        fallback_events = {"sandbox_tool_fallback_recovered", "dag_replanned"}
        allowed_events = reconcile_events if needs_receipt_proof else (fallback_events if needs_fallback_proof else (reconcile_events | fallback_events))

        def _parse_obj(out_json: str) -> dict[str, Any] | None:
            try:
                obj = _json.loads(out_json or "{}")
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None

        def _identity_matches(step_id: str, out_obj: dict[str, Any]) -> bool:
            explicit_ids = [str(out_obj[k]) for k in ("source_run_id", "run_id") if out_obj.get(k) is not None]
            if explicit_ids:
                # If ANY explicit identity field is present, ALL must equal source_run_id!
                return all(eid == source_run_id for eid in explicit_ids)
            return step_id == source_run_id

        def _has_contradiction(ev_type: str, status: str, out_obj: dict[str, Any]) -> str | None:
            if out_obj.get("receipt_verified") is False:
                return "receipt_verified_false"
            if "duplicate_effects" in out_obj:
                de = out_obj.get("duplicate_effects")
                if isinstance(de, bool) or not isinstance(de, int) or de != 0:
                    return f"nonzero_or_invalid_duplicate_effects:{de}"
            if ev_type == "sandbox_tool_fallback_recovered":
                if out_obj.get("recovered_via_fallback") is False or out_obj.get("compatible_fallback") is False:
                    return "fallback_recovery_flags_false"
            if status in {"failed", "error", "rejected", "invalidated", "policy_violation"} and ev_type in allowed_events:
                return f"failed_recovery_status:{status}"
            return None

        def _row_proves_recovery(ev_type: str, step_id: str, status: str, out_json: str) -> bool:
            out_obj = _parse_obj(out_json)
            if out_obj is None:
                return False
            if not _identity_matches(step_id, out_obj):
                return False
            if status not in {"ok", "committed", "reconciled_duplicate"}:
                return False
            if ev_type not in allowed_events:
                return False
            if _has_contradiction(ev_type, status, out_obj) is not None:
                return False
            if needs_receipt_proof:
                has_verified_flag = out_obj.get("receipt_verified") is True
                has_receipt_ref = (
                    (isinstance(out_obj.get("receipt"), dict) and bool(out_obj["receipt"]))
                    or (isinstance(out_obj.get("receipt_id"), str) and bool(out_obj["receipt_id"].strip()))
                )
                de = out_obj.get("duplicate_effects")
                has_zero_dupes = (not isinstance(de, bool)) and isinstance(de, int) and de == 0
                if not (has_verified_flag and has_receipt_ref and has_zero_dupes):
                    return False
            elif needs_fallback_proof:
                if ev_type == "sandbox_tool_fallback_recovered":
                    if not (out_obj.get("recovered_via_fallback") is True and out_obj.get("compatible_fallback") is True):
                        return False
                elif ev_type == "dag_replanned":
                    if not bool(out_obj.get("substituted")):
                        return False
            return True

        # 1. Whole-run contradiction scan across ALL traces belonging to `source_run_id`!
        all_rows = self.store.conn.execute(
            "SELECT seq, event_type, step_id, status, outputs_json FROM traces ORDER BY seq"
        ).fetchall()
        for r_seq, r_ev, r_step, r_status, r_out in all_rows:
            r_obj = _parse_obj(r_out)
            if r_obj is None:
                continue
            if _identity_matches(r_step, r_obj):
                c_reason = _has_contradiction(r_ev, r_status, r_obj)
                if c_reason is not None:
                    return {"admitted": False, "reason": f"contradictory_trace_evidence:seq={r_seq}:{c_reason}"}

        # 2. Positive causal-chain check on requested seq or across run traces
        if evidence_trace_seq is not None:
            trow = self.store.conn.execute(
                "SELECT event_type, step_id, status, outputs_json FROM traces WHERE seq = ?", (int(evidence_trace_seq),)
            ).fetchone()
            if not trow or not _row_proves_recovery(trow[0], trow[1], trow[2], trow[3]):
                return {"admitted": False, "reason": f"missing_verified_recovery_trace:seq={evidence_trace_seq}"}
        else:
            if not any(_row_proves_recovery(r[1], r[2], r[3], r[4]) for r in all_rows):
                return {"admitted": False, "reason": f"missing_verified_recovery_trace:source_run_id={source_run_id}"}

        clean_rule, rule_hits = scrub_lesson_entities(rule)
        clean_trig, trig_hits = scrub_lesson_entities(trigger_pattern)
        clean_cc, cc_hits = scrub_lesson_entities(counter_conditions)
        clean_fm, fm_hits = scrub_lesson_entities(failure_mode)
        # Inherit strictest visibility of contributing sources — NEVER auto-declassify!
        inherited_vis = strictest_visibility(source_visibilities) if source_visibilities else "team_internal"
        lesson = ExperientialLesson(
            lesson_id=f"les-{uuid.uuid4().hex[:10]}",
            trigger_pattern=clean_trig,
            failure_mode=clean_fm,
            rule=clean_rule,
            counter_conditions=clean_cc,
            source_run_id=source_run_id,
            matter_scope=source_matter,
            visibility=inherited_vis,
            verified_by=verified_by,
        )
        self.store.save_lesson(lesson)
        return {
            "admitted": True,
            "lesson_id": lesson.lesson_id,
            "inherited_visibility": inherited_vis,
            "scrubbed_identifiers": rule_hits + trig_hits + cc_hits + fm_hits,
        }

    def retrieve_relevant(self, actor: ActorScope, query: str, *, top_k: int = 3) -> list[ExperientialLesson]:
        lessons = self.store.read_lessons(actor)
        q_tokens = set(re.findall(r"[a-z0-9]{3,}", (query or "").lower()))
        scored: list[tuple[float, ExperientialLesson]] = []
        for les in lessons:
            t_tokens = set(re.findall(r"[a-z0-9]{3,}", f"{les.trigger_pattern} {les.failure_mode}".lower()))
            overlap = len(q_tokens & t_tokens) / max(1, len(t_tokens)) if t_tokens else 0.0
            utility = (les.successes + 1) / (les.uses + 2)  # Laplace-smoothed utility
            score = 0.7 * overlap + 0.3 * utility
            if overlap > 0 or not q_tokens:
                scored.append((score, les))
        scored.sort(key=lambda x: -x[0])
        return [l for _, l in scored[:top_k]]

    def record_outcome(self, lesson_id: str, *, helped: bool, retire_below_ratio: float = 0.3, min_uses: int = 3) -> None:
        row = self.store.conn.execute(
            "SELECT uses, successes FROM experiential_lessons WHERE lesson_id = ?", (lesson_id,)
        ).fetchone()
        if not row:
            return
        uses, succ = row[0] + 1, row[1] + (1 if helped else 0)
        new_status = "retired" if (uses >= min_uses and (succ / uses) < retire_below_ratio) else "active"
        self.store.conn.execute(
            "UPDATE experiential_lessons SET uses=?, successes=?, status=? WHERE lesson_id=?",
            (uses, succ, new_status, lesson_id),
        )


def build_context_bundle(
    *,
    strategy: MemoryStrategy,
    store: SQLiteStore,
    actor: ActorScope,
    query: str,
    max_doc_chars: int = 2400,
    resources: CorpusResources | None = None,
    enable_lessons: bool = True,
    use_qual_compression: bool = True,
    use_dep_graph_status: bool = True,
) -> dict[str, Any]:
    """Assemble ACL-filtered memory, document context & lessons for one agent step."""
    docs = store.list_documents(actor, include_superseded=False)
    mems = store.read_memories(actor, include_inactive=False)
    superseded_docs = store.list_superseded_documents(actor) if use_dep_graph_status else []

    stale_keys: set[str] = set()
    stale_mem_reasons: dict[str, str] = {}
    if use_dep_graph_status:
        from .acl import can_read
        for (nid, n_matter, n_vis, pjson) in store.conn.execute(
            "SELECT node_id, matter, visibility, payload_json FROM graph_nodes WHERE node_type='memory' AND status='stale'"
        ).fetchall():
            # Gate 2: Scope stale-node reads by BOTH matter AND visibility BEFORE collecting keys/reasons!
            ok_r, _ = can_read(actor, n_matter, n_vis)
            if not ok_r:
                continue
            parts = nid.split(":", 2)
            if len(parts) == 3:
                stale_keys.add(parts[2])
                import json as _json
                p = _json.loads(pjson or "{}")
                if p.get("invalidation_reason"):
                    stale_mem_reasons[parts[2]] = p["invalidation_reason"]

    # Gate 4: Exclude active memories ONLY when their OWN graph node is `status='stale'`
    # (never exclude an active replacement v2 just because an older v1 row is `status='superseded'`!).
    active_mem_keys = {m.key for m in mems}
    historical_stale_mems: list[dict[str, Any]] = []
    if use_dep_graph_status:
        for hm in store.read_memories(actor, include_inactive=True):
            if hm.status in {"stale", "superseded"}:
                if hm.status == "stale" and hm.key not in active_mem_keys:
                    stale_keys.add(hm.key)
                historical_stale_mems.append({
                    "key": hm.key,
                    "value": hm.value,
                    "version": hm.version,
                    "status": hm.status,
                    "visibility": hm.visibility,
                    "source_doc_id": hm.source_doc_id,
                    "source_version": hm.source_version,
                    "source_text_sha256": hm.source_text_sha256,
                    "invalidation_reason": stale_mem_reasons.get(hm.key, f"status:{hm.status}"),
                    "current": False,
                })

    # Strategy 1: recent_only (sliding window of latest 2 docs + 3 memories)
    if strategy == "recent_only":
        docs_sel = docs[-2:]
        mems_sel = mems[-3:]
        doc_blocks = [
            {"document_id": d.document_id, "version": d.version, "supersedes": d.supersedes, "status": "active", "text": d.text[:max_doc_chars], "mode": "recent_window"}
            for d in docs_sel
        ]
        lessons_out: list[dict[str, Any]] = []
    # Strategy 2: full_raw (all permitted docs & memories, uncompressed)
    elif strategy == "full_raw":
        mems_sel = mems
        doc_blocks = [
            {"document_id": d.document_id, "version": d.version, "supersedes": d.supersedes, "status": "active", "text": d.text, "mode": "full_raw"}
            for d in docs
        ]
        lessons_out = []
    # Strategy 3: structured_acl (structured memories + naive truncation, no graph repair, no lessons)
    elif strategy == "structured_acl":
        mems_sel = mems
        doc_blocks = []
        for d in docs:
            comp = naive_truncate_compress(d.text, max_chars=max_doc_chars)
            doc_blocks.append({"document_id": d.document_id, "version": d.version, "supersedes": d.supersedes, "status": "active", **comp})
        lessons_out = []
    # Strategy 4: graph_repair_experiential (full proposed — with single-component ablation toggles!)
    else:
        mems_sel = [m for m in mems if m.key not in stale_keys] if use_dep_graph_status else mems
        doc_blocks = []
        for d in docs:
            if use_qual_compression:
                comp = qualification_preserving_compress(
                    text=d.text,
                    document_id=d.document_id,
                    source_version=d.source_version or d.version,
                    source_text_sha256=d.text_sha256,
                    max_chars=max_doc_chars,
                    resources=resources,
                    query=query,
                )
            else:
                comp = naive_truncate_compress(d.text, max_chars=max_doc_chars)
            doc_blocks.append({"document_id": d.document_id, "version": d.version, "supersedes": d.supersedes, "status": "active", "authority_rank": d.authority_rank, **comp})
        lessons_out = []
        if enable_lessons:
            gate = ExperientialLessonGate(store)
            for l in gate.retrieve_relevant(actor, query, top_k=3):
                lessons_out.append({
                    "lesson_id": l.lesson_id,
                    "trigger_pattern": l.trigger_pattern,
                    "rule": l.rule,
                    "counter_conditions": l.counter_conditions,
                    "visibility": l.visibility,
                })

    total_chars = (
        sum(len(b.get("text", "")) for b in doc_blocks)
        + sum(len(str(m.value)) + len(m.key) for m in mems_sel)
        + sum(len(l.get("rule", "")) for l in lessons_out)
    )
    orig_total_chars = sum(len(d.text) for d in docs) + sum(len(str(m.value)) + len(m.key) for m in mems)
    return {
        "strategy": strategy,
        "memories": [
            {"key": m.key, "value": m.value, "version": m.version, "status": "active", "source_doc_id": m.source_doc_id, "source_version": m.source_version, "authority_rank": m.authority_rank}
            for m in mems_sel
        ],
        "historical_stale_memories": historical_stale_mems,
        "superseded_documents": superseded_docs,
        "excluded_stale_memory_keys": sorted(stale_keys),
        "documents": doc_blocks,
        "lessons": lessons_out,
        "context_chars": total_chars,
        "original_permitted_chars": orig_total_chars,
        "compression_ratio": round(total_chars / orig_total_chars, 4) if orig_total_chars else 1.0,
        "context_tokens_est": max(1, total_chars // 4) if total_chars else 0,
    }
