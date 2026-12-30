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
        evidence_store: SQLiteStore | None = None,
    ) -> dict[str, Any]:
        """M5 + Review 7 root fix: Require a genuine causally connected recovery chain & durable ledger proof!

        For timeout/duplicate/reconcile lessons, validates against `evidence_store` (or `self.store`):
          1. Whole-run contradiction scan across ALL traces belonging to `source_run_id`.
          2. Ordered causal chain for the SAME `action_id`:
             - attempted action with recorded timeout/failure (`seq_fail`)
             - actual worker restart with distinct PID (`seq_fail < seq_restart < seq_reconcile`)
             - reconciliation of the SAME `action_id` (`seq_reconcile`)
          3. Durable SQLite ledger verification (never trusts self-reported flags alone!):
             - `action_receipts`: exactly 1 matching row with identical `receipt_id`
             - `idempotency_ledger`: exactly 1 row for `action_id`
             - committed sandbox effects (`calendar`/`tasks`/`outbox`): exactly 1 row (zero duplicates!)

        For tool_fault/fallback/unavailable lessons:
          - Requires `sandbox_tool_fallback_recovered` with `recovered_via_fallback is True`,
            `compatible_fallback is True`, AND non-empty `skipped` list (real unavailable capability!).
        """
        if not verified_outcome_ok:
            return {"admitted": False, "reason": "unverified_or_failed_outcome"}
        if len(trigger_pattern.strip()) < 8 or len(rule.strip()) < 15:
            return {"admitted": False, "reason": "too_short_or_unspecific"}
        import json as _json
        verify_store = evidence_store if evidence_store is not None else self.store
        if not isinstance(source_run_id, str) or not source_run_id.strip():
            return {"admitted": False, "reason": "missing_source_run_id"}

        fm_low = (failure_mode or "").lower()
        needs_receipt_proof = any(tok in fm_low for tok in ("timeout", "duplicate", "reconcile"))
        needs_fallback_proof = any(tok in fm_low for tok in ("tool_fault", "fallback", "unavailable"))
        reconcile_events = {"approved_action_reconcile", "timeout_reconcile_verified", "recovery_verified"}
        failure_events = {"approved_action_attempt", "action_timeout_after_commit", "action_attempt"}
        restart_events = {"event_real_worker_restart", "worker_restart"}
        fallback_events = {"sandbox_tool_fallback_recovered", "dag_replanned"}
        allowed_events = reconcile_events if needs_receipt_proof else (fallback_events if needs_fallback_proof else (reconcile_events | fallback_events))
        action_event_names = reconcile_events | failure_events | {"action_executed"}

        def _parse_obj(out_json: str) -> dict[str, Any] | None:
            try:
                obj = _json.loads(out_json or "{}")
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None

        def _identity_matches(step_id: str, out_obj: dict[str, Any]) -> bool:
            """Strict exact execution-run identity — NEVER falls back to mutable `case_id` metadata!"""
            id_keys = ("source_run_id", "run_id", "execution_run_id")
            present_keys = [k for k in id_keys if k in out_obj and out_obj[k] is not None]
            if present_keys:
                vals = [str(out_obj[k]).strip() for k in present_keys]
                return all(bool(v) and v == source_run_id for v in vals)
            return bool(step_id and step_id == source_run_id)

        def _has_conflicting_explicit_ids(out_obj: dict[str, Any]) -> bool:
            id_keys = ("source_run_id", "run_id", "execution_run_id")
            vals = {str(out_obj[k]).strip() for k in id_keys if k in out_obj and out_obj[k] is not None and str(out_obj[k]).strip()}
            return len(vals) > 1

        def _extract_action_id(ev_type: str, step_id: str, out_obj: dict[str, Any]) -> str:
            if isinstance(out_obj.get("action_id"), str) and out_obj["action_id"].strip():
                return out_obj["action_id"].strip()
            rc = out_obj.get("receipt")
            if isinstance(rc, dict) and isinstance(rc.get("action_id"), str) and rc["action_id"].strip():
                return rc["action_id"].strip()
            if ev_type in action_event_names and step_id and step_id != source_run_id:
                return step_id.strip()
            return ""

        def _extract_receipt_id(out_obj: dict[str, Any]) -> str:
            rc = out_obj.get("receipt")
            if isinstance(rc, dict) and isinstance(rc.get("receipt_id"), str) and rc["receipt_id"].strip():
                return rc["receipt_id"].strip()
            if isinstance(out_obj.get("receipt_id"), str) and out_obj["receipt_id"].strip():
                return out_obj["receipt_id"].strip()
            return ""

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

        all_rows = verify_store.conn.execute(
            "SELECT seq, event_type, step_id, worker_pid, status, outputs_json FROM traces ORDER BY seq"
        ).fetchall()

        # 1. Whole-run contradiction scan across ALL traces belonging to `source_run_id`!
        run_rows: list[tuple[int, str, str, int | None, str, dict[str, Any]]] = []
        for r_seq, r_ev, r_step, r_pid, r_status, r_out in all_rows:
            r_obj = _parse_obj(r_out)
            if r_obj is None:
                continue
            # Reject any row mixing conflicting run IDs referencing this source_run_id!
            if _has_conflicting_explicit_ids(r_obj):
                explicit_vals = {str(r_obj[k]).strip() for k in ("source_run_id", "run_id", "execution_run_id") if k in r_obj and r_obj[k] is not None}
                if source_run_id in explicit_vals:
                    return {"admitted": False, "reason": f"conflicting_run_identities:seq={r_seq}:{sorted(explicit_vals)}"}
            if _identity_matches(r_step, r_obj):
                c_reason = _has_contradiction(r_ev, r_status, r_obj)
                if c_reason is not None:
                    return {"admitted": False, "reason": f"contradictory_trace_evidence:seq={r_seq}:{c_reason}"}
                run_rows.append((int(r_seq), r_ev, r_step, r_pid, r_status, r_obj))

        def _verify_timeout_causal_chain(candidates: list[tuple[int, str, str, int | None, str, dict[str, Any]]]) -> tuple[dict[str, Any] | None, str]:
            last_err = "missing_verified_recovery_trace"
            for rec_seq, rec_ev, rec_step, rec_pid, rec_status, rec_obj in candidates:
                if rec_ev not in reconcile_events or rec_status not in {"ok", "committed", "reconciled_duplicate"}:
                    continue
                if rec_obj.get("receipt_verified") is False:
                    last_err = "receipt_verified_false"
                    continue
                action_id = _extract_action_id(rec_ev, rec_step, rec_obj)
                receipt_id = _extract_receipt_id(rec_obj)
                if not action_id:
                    last_err = "missing_action_id_in_reconcile_trace"
                    continue
                if not receipt_id:
                    last_err = "missing_receipt_id_in_reconcile_trace"
                    continue

                # Stage A: Earlier failed/timed-out attempt on the SAME action_id
                fail_matches = [
                    r for r in run_rows
                    if r[0] < rec_seq
                    and r[1] in failure_events
                    and r[4] in {"timeout_after_commit", "timeout", "failed", "error"}
                    and _extract_action_id(r[1], r[2], r[5]) == action_id
                ]
                if not fail_matches:
                    last_err = f"missing_attempt_failure_trace:action_id={action_id}"
                    continue
                fail_row = fail_matches[0]
                fail_seq, fail_pid = fail_row[0], fail_row[3]

                # Stage B: Actual worker restart STRICTLY between failure and reconcile with distinct PID
                restart_matches = [
                    r for r in run_rows
                    if fail_seq < r[0] < rec_seq
                    and r[1] in restart_events
                ]
                if not restart_matches:
                    last_err = f"missing_restart_or_recovery_event:action_id={action_id}"
                    continue
                distinct_restarts = [
                    r for r in restart_matches
                    if isinstance(r[3], int) and r[3] > 0 and (fail_pid is None or r[3] != fail_pid)
                ]
                if not distinct_restarts:
                    last_err = f"restart_pid_not_distinct:action_id={action_id}:fail_pid={fail_pid}"
                    continue
                restart_row = distinct_restarts[0]

                # Stage C: Durable SQLite `action_receipts` cross-check (never trust self-reported flags alone!)
                rc_rows = verify_store.conn.execute(
                    "SELECT receipt_id, status, effect_summary_json FROM action_receipts WHERE action_id = ?", (action_id,)
                ).fetchall()
                if len(rc_rows) != 1:
                    last_err = f"missing_or_duplicate_action_receipt:action_id={action_id}:count={len(rc_rows)}"
                    continue
                if rc_rows[0][0] != receipt_id:
                    last_err = f"receipt_id_mismatch_with_ledger:trace={receipt_id}:ledger={rc_rows[0][0]}"
                    continue
                if rc_rows[0][1] not in {"committed", "reconciled_duplicate", "ok"}:
                    last_err = f"uncommitted_ledger_receipt_status:{rc_rows[0][1]}"
                    continue
                eff_obj = _parse_obj(rc_rows[0][2]) or {}
                eff_ids = [str(eff_obj[k]).strip() for k in ("run_id", "source_run_id", "execution_run_id") if k in eff_obj and eff_obj[k] is not None]
                if eff_ids and not all(v == source_run_id for v in eff_ids):
                    last_err = f"receipt_run_id_mismatch:ledger={eff_ids}:requested={source_run_id}"
                    continue

                # Stage D: Durable `idempotency_ledger` + exactly-once sandbox effect count!
                idem_cnt = verify_store.conn.execute(
                    "SELECT COUNT(*) FROM idempotency_ledger WHERE action_id = ?", (action_id,)
                ).fetchone()[0]
                if idem_cnt != 1:
                    last_err = f"missing_or_duplicate_idempotency_record:action_id={action_id}:count={idem_cnt}"
                    continue
                dup_pat = f"{action_id}__dup_%"
                cal_cnt = verify_store.conn.execute(
                    "SELECT COUNT(*) FROM calendar WHERE event_id = ? OR event_id LIKE ?", (action_id, dup_pat)
                ).fetchone()[0]
                task_cnt = verify_store.conn.execute(
                    "SELECT COUNT(*) FROM tasks WHERE task_id = ? OR task_id LIKE ?", (action_id, dup_pat)
                ).fetchone()[0]
                out_cnt = verify_store.conn.execute(
                    "SELECT COUNT(*) FROM outbox WHERE message_id = ? OR message_id LIKE ?", (action_id, dup_pat)
                ).fetchone()[0]
                effect_cnt = int(cal_cnt) + int(task_cnt) + int(out_cnt)
                if effect_cnt != 1:
                    last_err = f"missing_or_duplicate_committed_effect:action_id={action_id}:count={effect_cnt}"
                    continue

                return {
                    "kind": "timeout_restart_reconcile",
                    "source_run_id": source_run_id,
                    "action_id": action_id,
                    "receipt_id": receipt_id,
                    "seq_fail": fail_seq,
                    "seq_restart": restart_row[0],
                    "seq_reconcile": rec_seq,
                    "failure_pid": fail_pid,
                    "restart_pid": restart_row[3],
                    "reconcile_pid": rec_pid,
                    "receipt_count": 1,
                    "idempotency_count": 1,
                    "effect_count": effect_cnt,
                }, ""
            return None, last_err

        def _row_proves_fallback(row: tuple[int, str, str, int | None, str, dict[str, Any]]) -> dict[str, Any] | None:
            r_seq, r_ev, r_step, r_pid, r_status, r_obj = row
            if r_status not in {"ok", "committed", "reconciled_duplicate"} or r_ev not in fallback_events:
                return None
            if r_ev == "sandbox_tool_fallback_recovered":
                skipped = r_obj.get("skipped")
                if not (
                    r_obj.get("recovered_via_fallback") is True
                    and r_obj.get("compatible_fallback") is True
                    and isinstance(skipped, list) and len(skipped) >= 1
                ):
                    return None
                return {"kind": "tool_fallback_recovery", "seq": r_seq, "step_id": r_step, "skipped": list(skipped)}
            if r_ev == "dag_replanned" and bool(r_obj.get("substituted")):
                return {"kind": "dag_replan_recovery", "seq": r_seq, "step_id": r_step}
            return None

        if evidence_trace_seq is not None:
            target_rows = [r for r in run_rows if r[0] == int(evidence_trace_seq)]
            if not target_rows:
                return {"admitted": False, "reason": f"missing_verified_recovery_trace:seq={evidence_trace_seq}"}
        else:
            target_rows = run_rows

        evidence_chain: dict[str, Any] | None = None
        if needs_receipt_proof:
            evidence_chain, err_reason = _verify_timeout_causal_chain(target_rows)
            if evidence_chain is None:
                return {"admitted": False, "reason": f"invalid_recovery_chain:{err_reason}"}
        elif needs_fallback_proof:
            for tr in target_rows:
                fb = _row_proves_fallback(tr)
                if fb is not None:
                    evidence_chain = fb
                    break
            if evidence_chain is None:
                return {"admitted": False, "reason": f"missing_verified_fallback_trace:source_run_id={source_run_id}"}
        else:
            for tr in target_rows:
                if tr[1] in reconcile_events:
                    evidence_chain, _ = _verify_timeout_causal_chain([tr])
                    if evidence_chain is not None:
                        break
                fb = _row_proves_fallback(tr)
                if fb is not None:
                    evidence_chain = fb
                    break
            if evidence_chain is None:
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
            "evidence_chain": evidence_chain,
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
            {"document_id": d.document_id, "version": d.version, "kind": d.kind, "supersedes": d.supersedes, "status": "active", "text": d.text[:max_doc_chars], "mode": "recent_window"}
            for d in docs_sel
        ]
        lessons_out: list[dict[str, Any]] = []
    # Strategy 2: full_raw (all permitted docs & memories, uncompressed)
    elif strategy == "full_raw":
        mems_sel = mems
        doc_blocks = [
            {"document_id": d.document_id, "version": d.version, "kind": d.kind, "supersedes": d.supersedes, "status": "active", "text": d.text, "mode": "full_raw"}
            for d in docs
        ]
        lessons_out = []
    # Strategy 3: structured_acl (structured memories + naive truncation, no graph repair, no lessons)
    elif strategy == "structured_acl":
        mems_sel = mems
        doc_blocks = []
        for d in docs:
            comp = naive_truncate_compress(d.text, max_chars=max_doc_chars)
            doc_blocks.append({"document_id": d.document_id, "version": d.version, "kind": d.kind, "supersedes": d.supersedes, "status": "active", **comp})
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
            doc_blocks.append({"document_id": d.document_id, "version": d.version, "kind": d.kind, "supersedes": d.supersedes, "status": "active", "authority_rank": d.authority_rank, **comp})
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
