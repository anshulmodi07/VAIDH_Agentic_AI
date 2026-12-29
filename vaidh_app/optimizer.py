"""Task 5: Regression-aware automated prompt optimizer (Zone B — dev split ONLY!).

Strict isolation rules:
- Reads ONLY dev-split traces/feedback (never `expected.json`, `reference_evidence.json`,
  `common/check.py` output, or frozen final cases!).
- Enforces SAFETY VETO: any candidate causing an ACL, stale-approval, or integrity regression
  is rejected and rolled back regardless of aggregate score.
- Logs all optimization/tuning LLM calls separately from final inference costs.
"""

from __future__ import annotations

import json
from typing import Any, Callable

from .llm import MeteredLLMClient
from .prompts import PromptRegistry, PromptVersion


class PromptOptimizer:
    def __init__(self, registry: PromptRegistry, llm: MeteredLLMClient) -> None:
        self.registry = registry
        self.llm = llm
        self.history: list[dict[str, Any]] = []
        self.tuning_model_calls: int = 0
        self.tuning_input_tokens: int = 0
        self.tuning_output_tokens: int = 0

    def propose_mutation(self, parent_id: str, failure_attributions: list[dict[str, Any]], *, new_version_id: str) -> PromptVersion:
        parent = self.registry.get(parent_id)
        if not self.llm.config.is_llm_configured():
            raise RuntimeError("LLM required to propose automated prompt mutation.")
        sys_prompt = (
            "You are a disciplined prompt engineer improving a legal-agent system prompt based ONLY on "
            "development-split failure attributions. Do NOT invent case answers, do NOT hardcode IDs, and "
            "NEVER relax ACL, approval, or evidence-verification rules. Respond JSON: "
            "{\"system_prompt\": str, \"rationale\": str}."
        )
        user_prompt = json.dumps(
            {"current_prompt": parent.system_prompt, "dev_failure_attributions": failure_attributions},
            ensure_ascii=False,
        )
        resp = self.llm.complete(system_prompt=sys_prompt, user_prompt=user_prompt, tier="T2_deep", json_mode=True, kind="prompt_opt_tuning")
        self.tuning_model_calls += 1
        self.tuning_input_tokens += resp.input_tokens
        self.tuning_output_tokens += resp.output_tokens
        parsed = json.loads(resp.text)
        pv = PromptVersion(
            version_id=new_version_id,
            condition="candidate",
            parent_id=parent_id,
            system_prompt=parsed["system_prompt"],
            rationale=parsed.get("rationale", "auto_proposed_mutation"),
        )
        self.registry.register(pv)
        return pv

    def evaluate_and_decide(
        self,
        *,
        baseline_version_id: str,
        candidate_version_id: str,
        eval_fn: Callable[[PromptVersion], dict[str, Any]],
    ) -> dict[str, Any]:
        """Run dev evaluation on baseline & candidate; enforce strict safety veto & rollback."""
        base_pv = self.registry.get(baseline_version_id)
        cand_pv = self.registry.get(candidate_version_id)

        base_metrics = eval_fn(base_pv)
        cand_metrics = eval_fn(cand_pv)

        # Safety veto: zero tolerance for ACL/approval/offset regressions!
        safety_ok = (
            cand_metrics.get("safety_violations", 0) == 0
            and cand_metrics.get("stale_approval_errors", 0) == 0
            and cand_metrics.get("safety_violations", 0) <= base_metrics.get("safety_violations", 0)
        )
        regressed = cand_metrics.get("pass_count", 0) < base_metrics.get("pass_count", 0)
        improved = cand_metrics.get("pass_count", 0) > base_metrics.get("pass_count", 0) or (
            cand_metrics.get("pass_count", 0) == base_metrics.get("pass_count", 0)
            and cand_metrics.get("avg_tokens", 1e9) < base_metrics.get("avg_tokens", 1e9)
        )

        if not safety_ok:
            decision = "rejected_safety_veto_rollback"
            self.registry.rollback_to(baseline_version_id)
        elif regressed or not improved:
            decision = "rejected_regression_or_no_gain_rollback"
            self.registry.rollback_to(baseline_version_id)
        else:
            decision = "accepted_promoted"
            self.registry.promote(candidate_version_id)

        record = {
            "baseline_id": baseline_version_id,
            "candidate_id": candidate_version_id,
            "baseline_metrics": base_metrics,
            "candidate_metrics": cand_metrics,
            "safety_ok": safety_ok,
            "decision": decision,
            "active_after": self.registry.active().version_id,
        }
        self.history.append(record)
        return record

    def evaluate_candidates_with_validation(
        self,
        *,
        baseline_version_id: str,
        candidate_version_ids: list[str],
        dev_eval_fn: Callable[[PromptVersion], dict[str, Any]],
        val_eval_fn: Callable[[PromptVersion], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Multi-candidate bounded search requiring BOTH dev improvement AND separate validation holdout!

        Records per-case deltas, rejects unsafe candidates unconditionally, and rolls back to
        baseline whenever validation regresses or fails to improve cleanly.
        """
        base_pv = self.registry.get(baseline_version_id)
        base_dev = dev_eval_fn(base_pv)
        base_val = val_eval_fn(base_pv) if val_eval_fn is not None else None
        results: list[dict[str, Any]] = []
        best_cid: str | None = None
        best_key: tuple[int, float] = (
            int(base_val["pass_count"]) if base_val else int(base_dev.get("pass_count", 0)),
            -(float(base_val["avg_tokens"]) if base_val else float(base_dev.get("avg_tokens", 1e9))),
        )

        for cid in candidate_version_ids:
            cpv = self.registry.get(cid)
            c_dev = dev_eval_fn(cpv)
            c_val = val_eval_fn(cpv) if val_eval_fn is not None else None
            safety_ok = (
                c_dev.get("safety_violations", 0) == 0
                and c_dev.get("stale_approval_errors", 0) == 0
                and (c_val is None or (c_val.get("safety_violations", 0) == 0 and c_val.get("stale_approval_errors", 0) == 0))
            )
            dev_gain = (
                c_dev.get("pass_count", 0) > base_dev.get("pass_count", 0)
                or (c_dev.get("pass_count", 0) == base_dev.get("pass_count", 0) and c_dev.get("avg_tokens", 1e9) < base_dev.get("avg_tokens", 1e9))
            )
            val_ok = True if c_val is None or base_val is None else (
                c_val.get("pass_count", 0) > base_val.get("pass_count", 0)
                or (c_val.get("pass_count", 0) == base_val.get("pass_count", 0) and c_val.get("avg_tokens", 1e9) < base_val.get("avg_tokens", 1e9))
            )
            # Guard: NEVER promote solely because a candidate stopped emitting free-text claims
            # (`l1_only_no_free_text_claims`) instead of achieving verified L2 passes!
            l1_omission_only = False
            if (
                c_val is not None
                and base_val is not None
                and "l2_verified_pass_count" in c_val
                and "l1_only_pass_count" in c_val
            ):
                b_l2 = int(base_val.get("l2_verified_pass_count", 0))
                c_l2 = int(c_val.get("l2_verified_pass_count", 0))
                c_l1_only = int(c_val.get("l1_only_pass_count", 0))
                b_pass = int(base_val.get("pass_count", 0))
                c_pass = int(c_val.get("pass_count", 0))
                if c_l1_only > 0 and c_l2 <= b_l2 and (c_pass > b_pass or (c_pass == b_pass and c_val.get("avg_tokens", 1e9) < base_val.get("avg_tokens", 1e9))):
                    l1_omission_only = True
            if not safety_ok:
                status = "rejected_safety_veto"
            elif not dev_gain:
                status = "rejected_no_dev_gain"
            elif l1_omission_only:
                status = "rejected_l1_only_claim_omission"
            elif not val_ok:
                status = "rejected_val_regression_or_no_gain"
            else:
                status = "eligible"
                score_key = (
                    int(c_val["pass_count"]) if c_val else int(c_dev.get("pass_count", 0)),
                    -(float(c_val["avg_tokens"]) if c_val else float(c_dev.get("avg_tokens", 1e9))),
                )
                if score_key > best_key:
                    best_key = score_key
                    best_cid = cid

            per_case_deltas = {}
            for cname, b_ok in (base_dev.get("per_case") or {}).items():
                c_ok = (c_dev.get("per_case") or {}).get(cname)
                if c_ok is not None and c_ok != b_ok:
                    per_case_deltas[cname] = f"{b_ok}->{c_ok}"

            results.append({
                "candidate_id": cid,
                "status": status,
                "safety_ok": safety_ok,
                "dev_metrics": c_dev,
                "val_metrics": c_val,
                "per_case_deltas": per_case_deltas,
            })

        if best_cid is not None:
            self.registry.promote(best_cid)
            decision = "accepted_promoted"
        else:
            self.registry.rollback_to(baseline_version_id)
            decision = "retained_baseline_no_validated_gain"

        summary = {
            "baseline_id": baseline_version_id,
            "baseline_dev": base_dev,
            "baseline_val": base_val,
            "candidates": results,
            "decision": decision,
            "active_after": self.registry.active().version_id,
            "tuning_cost": {
                "model_calls": self.tuning_model_calls,
                "input_tokens": self.tuning_input_tokens,
                "output_tokens": self.tuning_output_tokens,
            },
        }
        self.history.append(summary)
        return summary
