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
