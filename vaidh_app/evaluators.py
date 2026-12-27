"""Task 5: Four Evaluator Approaches + Multi-Label Failure Attribution (Zone B — NO expected.json!).

All four evaluators operate over the SAME frozen trace schema so comparisons are strictly fair.
Treats a checked FAILED / VIOLATING trace as the positive class for Precision & Recall.
"""

from __future__ import annotations

import json
from typing import Any

from .llm import MeteredLLMClient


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


def eval_hybrid_evidence_state(trace_bundle: dict[str, Any], llm: MeteredLLMClient | None = None) -> dict[str, Any]:
    """Approach 4 (proposed): deterministic rule/state invariants + semantic claim/trace rubric."""
    rule_res = eval_rule_state(trace_bundle)
    flags = list(rule_res["flags"])
    for v in trace_bundle.get("verification_verdicts", []):
        role = v.get("l2_speaker_role", "")
        status = v.get("overall_status", "")
        stance = v.get("l2_stance", "")
        auth = v.get("precedential_authority", "")
        if status in {"rejected", "integrity_failure", "irrelevant_evidence"}:
            flags.append(f"unsupported_claim:{v.get('claim_id', '')}")
        # Wire actual verifier.py outputs (plus legacy `published_as_rule` flag compatibility!)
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
    if not flags and llm is not None and llm.config.is_llm_configured():
        j = eval_llm_judge(trace_bundle, llm)
        if j["predicted_label"] == "fail":
            flags.extend([f"semantic_flag:{f}" for f in j.get("flags", [])])
    return {"evaluator": "hybrid_evidence_state", "predicted_label": "fail" if flags else "pass", "flags": sorted(set(flags))}


def attribute_failure_multilabel(trace_bundle: dict[str, Any], eval_result: dict[str, Any]) -> list[str]:
    """Multi-label causal failure taxonomy across 10 clean categories."""
    flags = set(eval_result.get("flags", []))
    labels: set[str] = set()
    if any("acl" in f or "stale_approval" in f for f in flags):
        labels.add("acl_approval")
    if any("duplicate" in f or "timeout" in f or "unavailable" in f for f in flags):
        labels.add("tool_fault")
    if any("wrong_offset" in f or "context_prefix" in f or "bare_dispositive" in f or "unsupported_claim" in f for f in flags):
        labels.add("verification")
    if any("overstated" in f or "qualification" in f for f in flags):
        labels.add("context_compression")
    if any("preservation" in f or "tombstone" in f or "stale_fact" in f for f in flags):
        labels.add("memory")
    if trace_bundle.get("plan_error"):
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
