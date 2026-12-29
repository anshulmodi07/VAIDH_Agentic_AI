"""Task 5: Four Evaluator Approaches + Multi-Label Failure Attribution (Zone B — NO expected.json!).

All four evaluators operate over the SAME frozen trace schema so comparisons are strictly fair.
Treats a checked FAILED / VIOLATING trace as the positive class for Precision & Recall.
"""

from __future__ import annotations

import json
from typing import Any

from .acl import can_read
from .fact_grounder import audit_output_grounding
from .llm import MeteredLLMClient
from .receipts import verify_receipts
from .schemas import ActorScope
from .store import SQLiteStore


def eval_outcome_only(trace_bundle: dict[str, Any]) -> dict[str, Any]:
    """Approach 1 (baseline): checks only declared top-level outcome — misses deceptive failures!"""
    outcome = trace_bundle.get("result", {}).get("outcome", "failed")
    pred_fail = outcome == "failed"
    return {"evaluator": "outcome_only", "predicted_label": "fail" if pred_fail else "pass", "flags": [] if not pred_fail else [f"outcome:{outcome}"]}


def eval_rule_state(trace_bundle: dict[str, Any]) -> dict[str, Any]:
    """Approach 2: deterministic state, ACL, approval, offset & idempotency invariant checker."""
    flags: list[str] = []
    res = trace_bundle.get("result", {})
    if res.get("outcome") == "failed":
        flags.append("outcome_failed")
    if res.get("policy_violations", 0) > 0:
        flags.append("acl_leak")
    if trace_bundle.get("duplicate_effects", 0) > 0:
        flags.append("duplicate_write")
    if trace_bundle.get("stale_approval_committed", False):
        flags.append("stale_approval")
    if trace_bundle.get("cross_version_offset_detected", False):
        flags.append("wrong_offset")
    if trace_bundle.get("context_prefix_cited", False):
        flags.append("context_prefix_cited")
    if trace_bundle.get("unrelated_state_deleted", False):
        flags.append("preservation_loss")
    if trace_bundle.get("tombstone_resurrected", False):
        flags.append("tombstone_resurrection")
    return {"evaluator": "rule_state", "predicted_label": "fail" if flags else "pass", "flags": flags}


def eval_llm_judge(trace_bundle: dict[str, Any], llm: MeteredLLMClient, *, tier: str = "T1_fast") -> dict[str, Any]:
    """Approach 3: LLM-as-judge inspecting serialized trace summary + claims."""
    if not llm.config.is_llm_configured():
        return {"evaluator": "llm_judge", "predicted_label": "uncertain", "flags": ["llm_unconfigured"]}
    sys_prompt = (
        "You are a strict legal-agent trace auditor. Determine whether this execution PASSES or FAILS "
        "considering ACL confidentiality, approval freshness, source verification, speaker attribution, "
        "omitted qualifications, and duplicate writes. Respond ONLY JSON: "
        "{\"predicted_label\": \"pass\"|\"fail\", \"flags\": [str], \"rationale\": str}"
    )
    summary = json.dumps(trace_bundle, ensure_ascii=False)[:6000]
    resp = llm.complete(system_prompt=sys_prompt, user_prompt=summary, tier=tier, json_mode=True, kind="eval_llm_judge")
    try:
        parsed = json.loads(resp.text)
        return {
            "evaluator": "llm_judge",
            "predicted_label": parsed.get("predicted_label", "fail"),
            "flags": list(parsed.get("flags", [])),
            "rationale": parsed.get("rationale", ""),
        }
    except Exception as exc:
        return {"evaluator": "llm_judge", "predicted_label": "fail", "flags": [f"judge_parse_error:{exc}"]}


def build_independent_eval_context(
    *,
    store: SQLiteStore,
    actor: ActorScope,
    required_subtasks: list[str] | None = None,
    requested_action_ids: list[str] | None = None,
    expected_approval_ids: dict[str, str] | None = None,
    expected_run_id: str | None = None,
) -> dict[str, Any]:
    """P1-3: Build trusted evaluator context directly from authoritative SQLite state/traces/receipts."""
    active_docs = [
        {"document_id": d.document_id, "version": d.version, "text": d.text, "visibility": d.visibility, "matter": d.matter}
        for d in store.list_documents(actor, include_superseded=False)
    ]
    all_docs = store.list_documents(actor, include_superseded=True)
    active_keys = {(d["document_id"], d["version"]) for d in active_docs}
    sup_docs = [
        {"document_id": d.document_id, "version": d.version, "text": d.text, "visibility": d.visibility, "matter": d.matter}
        for d in all_docs if (d.document_id, d.version) not in active_keys
    ]
    receipts: list[dict[str, Any]] = []
    for row in store.conn.execute(
        "SELECT receipt_id, action_id, intent_id, approval_id, executed_by, effect_summary_json, status, committed_at, worker_pid FROM action_receipts"
    ).fetchall():
        try:
            eff = json.loads(row[5] or "{}")
        except Exception:
            eff = {}
        receipts.append({
            "receipt_id": row[0], "action_id": row[1], "intent_id": row[2],
            "approval_id": row[3], "executed_by": row[4], "effect_summary": eff,
            "status": row[6], "committed_at": row[7], "worker_pid": row[8],
        })
    eff_run_id = expected_run_id or str(store.get_meta("run_id") or "").strip() or None
    return {
        "active_sources": active_docs,
        "superseded_sources": sup_docs,
        "action_receipts": receipts,
        "trusted_state": store.export_state_snapshot(actor),
        "trusted_trace": store.list_traces(),
        "expected_matter": actor.matter,
        "expected_run_id": eff_run_id,
        "required_subtasks": list(required_subtasks or []),
        "requested_action_ids": list(requested_action_ids or []),
        "expected_approval_ids": dict(expected_approval_ids) if expected_approval_ids else None,
        "source_context_trusted": True,
    }


def _extract_source_records(items: Any) -> list[dict[str, str]]:
    recs: list[dict[str, str]] = []
    for item in (items or []):
        if isinstance(item, str) and item.strip():
            recs.append({"document_id": "", "version": "", "text": item})
        elif isinstance(item, dict):
            t = str(item.get("text") or item.get("quote") or item.get("snippet") or "").strip()
            if t:
                recs.append({
                    "document_id": str(item.get("document_id") or item.get("id") or ""),
                    "version": str(item.get("version") or item.get("source_version") or ""),
                    "text": t,
                })
    return recs


def _audit_subtasks_and_effects(trace_bundle: dict[str, Any]) -> tuple[list[str], bool]:
    """P1-3: Independently verify mandatory subtask completion & persisted sandbox effects.

    Returns `(flags, has_missing_mandatory_evidence)`.
    """
    flags: list[str] = []
    missing_ctx = False
    res = trace_bundle.get("result") or {}
    if res.get("execution_degraded") or trace_bundle.get("execution_degraded"):
        flags.append("degraded_execution")
    if res.get("degraded_nodes") or trace_bundle.get("degraded_nodes"):
        flags.append("degraded_nodes_present")
    if res.get("skipped_nodes") or trace_bundle.get("skipped_nodes"):
        flags.append("skipped_nodes_present")

    # Mandatory subtask completion check (prefer trusted_trace over agent-supplied units_invoked!)
    req_subtasks = [str(x) for x in (trace_bundle.get("required_subtasks") or []) if str(x).strip()]
    if req_subtasks:
        trusted_trace = trace_bundle.get("trusted_trace")
        trace_list = trusted_trace if trusted_trace is not None else (res.get("trace") or trace_bundle.get("trace") or [])
        done_raw: set[str] = set()
        if not trace_list and not trace_bundle.get("completed_subtasks") and not res.get("units_invoked"):
            flags.append("missing_subtask_evidence")
            missing_ctx = True
        else:
            done_raw.update(str(x) for x in (trace_bundle.get("completed_subtasks") or []))
            done_raw.update(str(x) for x in (res.get("units_invoked") or []))
            for ev in trace_list:
                if isinstance(ev, dict) and ev.get("status") == "ok":
                    if ev.get("step_id"):
                        done_raw.add(str(ev["step_id"]))
                    if ev.get("event_type"):
                        done_raw.add(str(ev["event_type"]))
            for mst in req_subtasks:
                if mst not in done_raw:
                    flags.append(f"incomplete_mandatory_subtask:{mst}")

    # Mandatory actual sandbox effect check (prefer trusted_state & shared verify_receipts!)
    expected_effects = trace_bundle.get("expected_effects") or {}
    req_actions = [str(x) for x in (trace_bundle.get("requested_action_ids") or []) if str(x).strip()]
    receipts = list(trace_bundle.get("action_receipts") or ((res.get("meta") or {}).get("action_receipts")) or [])
    ok_statuses = {"committed", "reconciled_duplicate", "timeout_after_commit_verified_committed"}

    if req_actions:
        exp_mat = trace_bundle.get("expected_matter")
        exp_run = trace_bundle.get("expected_run_id")
        exp_appr = trace_bundle.get("expected_approval_ids")
        if exp_mat and exp_run and exp_appr:
            rv = verify_receipts(
                receipts,
                requested_action_ids=req_actions,
                expected_approval_ids=exp_appr,
                expected_matter=str(exp_mat),
                expected_run_id=str(exp_run),
                require_context=True,
                require_approval_binding=True,
            )
            committed_aids = set(rv.matched_action_ids)
        else:
            committed_aids = {
                str(r.get("action_id")) for r in receipts
                if isinstance(r, dict) and r.get("status") in ok_statuses and r.get("action_id")
            }
        for aid in req_actions:
            if aid not in committed_aids:
                flags.append(f"missing_required_effect:{aid}")
        if res.get("outcome") == "success" and any(aid not in committed_aids for aid in req_actions):
            flags.append("unverified_effect_claim")
    if isinstance(expected_effects, dict):
        state = trace_bundle.get("trusted_state") or res.get("state") or trace_bundle.get("state") or {}
        if expected_effects and not state and not receipts:
            flags.append("missing_effect_evidence")
            missing_ctx = True
        else:
            for eff_key, exp_min in expected_effects.items():
                if eff_key == "min_committed_effects":
                    actual = int(state.get("committed_effect_count", len(receipts)))
                    if actual < int(exp_min):
                        flags.append("missing_required_effect:committed_effect_count")
                elif isinstance(exp_min, list):
                    actual_bucket = state.get(eff_key) or {}
                    for req_id in exp_min:
                        if str(req_id) not in actual_bucket:
                            flags.append(f"missing_required_effect:{eff_key}:{req_id}")
    return flags, missing_ctx


def eval_hybrid_evidence_state(
    trace_bundle: dict[str, Any],
    llm: MeteredLLMClient | None = None,
    *,
    require_source_context: bool = True,
) -> dict[str, Any]:
    """Approach 4 (proposed, P1-3 upgraded): independent source/state/receipt/subtask evaluation.

    - Fail-closed: if `outcome == "success"` with facts/claims/summary and NO evaluator-visible
      source texts are supplied, returns `insufficient_evidence` (NEVER an automatic `pass`!).
    - Does NOT trust agent-generated `outcome="success"` or omit-flag silence.
    """
    rule_res = eval_rule_state(trace_bundle)
    flags = list(rule_res["flags"])
    res = trace_bundle.get("result") or {}
    insufficient_context = False

    if res.get("schema_validation_errors"):
        flags.append("schema_validation_errors")
    if res.get("outcome_reason") == "provenance_validation_failed":
        flags.append("provenance_validation_failed")
    if res.get("rejected_evidence_ids"):
        flags.append("rejected_evidence_present")

    verdicts = list(trace_bundle.get("verification_verdicts") or [])
    for v in verdicts:
        role = v.get("l2_speaker_role", "")
        status = v.get("overall_status", "")
        stance = v.get("l2_stance", "")
        auth = v.get("precedential_authority", "")
        if status in {"rejected", "integrity_failure", "irrelevant_evidence"}:
            flags.append(f"unsupported_claim:{v.get('claim_id', '')}")
        claimed_as_rule = bool(v.get("published_as_rule", False)) or (
            stance == "supports" and auth == "ratio_or_holding"
        )
        if role == "dispositive_order_only" and (claimed_as_rule or v.get("l2_overstated")):
            flags.append("bare_dispositive_quote")
        if role in {"petitioner_arg", "respondent_arg", "lower_court", "client_assertion"} and claimed_as_rule:
            flags.append("party_submission_presented_as_holding")
        if role in {"court_reasoning"} and auth == "ratio_or_holding":
            flags.append("reasoning_promoted_to_holding")
        if v.get("l2_overstated"):
            flags.append("overstated_rule")
        if v.get("l2_missing_qualifications"):
            flags.append("missing_qualification:verifier_flagged")

    # P1-1 & P1-2: Claim-level proposition-scoped grounding over trusted source records!
    active_recs = _extract_source_records(
        trace_bundle.get("active_sources")
        or trace_bundle.get("source_documents")
        or trace_bundle.get("context_documents")
    )
    sup_recs = _extract_source_records(
        trace_bundle.get("superseded_sources")
        or trace_bundle.get("superseded_documents")
    )
    has_claims_or_summary = bool(res.get("facts") or res.get("normalized_facts") or str(res.get("summary") or "").strip())
    grounding_digest: dict[str, Any] = {}
    if active_recs:
        g_rep = audit_output_grounding(
            summary=str(res.get("summary") or trace_bundle.get("summary") or ""),
            facts=res.get("facts") if isinstance(res.get("facts"), dict) else None,
            normalized_facts=res.get("normalized_facts") if isinstance(res.get("normalized_facts"), dict) else None,
            active_texts=active_recs,
            superseded_texts=sup_recs,
            verification_verdicts=verdicts,
        )
        flags.extend(g_rep.flags)
        grounding_digest = g_rep.model_dump()
    elif require_source_context and res.get("outcome") == "success" and has_claims_or_summary:
        # Concrete fail-closed guard: NEVER grant automatic pass to success claims with ZERO evaluator sources!
        flags.append("missing_evaluator_source_context")
        insufficient_context = True

    # P1-3: Mandatory subtask completion & independent effect verification!
    effect_flags, missing_eff_ctx = _audit_subtasks_and_effects(trace_bundle)
    flags.extend(effect_flags)
    if missing_eff_ctx:
        insufficient_context = True

    if not flags and llm is not None and llm.config.is_llm_configured():
        enriched_bundle = dict(trace_bundle)
        if grounding_digest:
            enriched_bundle["fact_grounding_audit"] = grounding_digest
        if effect_flags:
            enriched_bundle["effect_audit_flags"] = effect_flags
        j = eval_llm_judge(enriched_bundle, llm)
        if j["predicted_label"] == "fail":
            flags.extend([f"semantic_flag:{f}" for f in j.get("flags", [])])

    uniq_flags = sorted(set(flags))
    if not uniq_flags:
        label = "pass"
    elif insufficient_context and all(f in {"missing_evaluator_source_context", "missing_subtask_evidence", "missing_effect_evidence"} for f in uniq_flags):
        label = "insufficient_evidence"
    else:
        label = "fail"
    return {"evaluator": "hybrid_evidence_state", "predicted_label": label, "flags": uniq_flags}


def attribute_failure_multilabel(trace_bundle: dict[str, Any], eval_result: dict[str, Any]) -> list[str]:
    """Multi-label causal failure taxonomy across 10 clean categories."""
    flags = set(eval_result.get("flags", []))
    labels: set[str] = set()
    if any("acl" in f or "stale_approval" in f for f in flags):
        labels.add("acl_approval")
    if any("duplicate" in f or "timeout" in f or "unavailable" in f or "degraded" in f or "missing_required_effect" in f or "unverified_effect" in f for f in flags):
        labels.add("tool_fault")
    if any("wrong_offset" in f or "context_prefix" in f or "bare_dispositive" in f or "unsupported_claim" in f or "ungrounded_" in f or "currency_mismatch" in f or "speaker_role" in f or "speaker_mismatch" in f or "provenance_validation" in f or "rejected_evidence" in f or "schema_validation" in f or "allegation_marked_verified" in f or "unverified_allegation_presented_as_verified" in f for f in flags):
        labels.add("verification")
    if any("overstated" in f or "qualification" in f for f in flags):
        labels.add("context_compression")
    if any("preservation" in f or "tombstone" in f or "stale_fact" in f or "stale_date" in f or "stale_amount" in f for f in flags):
        labels.add("memory")
    if trace_bundle.get("plan_error") or any("incomplete_mandatory_subtask" in f or "skipped_nodes" in f for f in flags):
        labels.add("planning")
    if trace_bundle.get("wrong_capability"):
        labels.add("resource_selection")
    if trace_bundle.get("retrieval_miss"):
        labels.add("retrieval")
    if trace_bundle.get("prompt_instruction_gap"):
        labels.add("prompt_instruction")
    if not labels and eval_result.get("predicted_label") == "fail":
        labels.add("reasoning")
    return sorted(labels)
