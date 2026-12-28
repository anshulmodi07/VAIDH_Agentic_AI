"""Shared durable execution receipt verification (P0-5 root remediation).

Single source of truth used by BOTH `vaidh_app/runner.py` and `vaidh_app/orchestrator.py`.

Strict invariants:
- Mandatory non-empty fields on EVERY accepted receipt:
  `receipt_id`, `action_id`, `status` (in `OK_RECEIPT_STATUSES`), `approval_id`.
- `matter` (resolved from top-level `matter` or `effect_summary.matter`):
  rejects conflicting values; rejects missing or mismatched value whenever `expected_matter` is supplied
  (and rejects missing matter when `require_context=True`).
- `run_id` (resolved from top-level `run_id` or `effect_summary.run_id`):
  rejects conflicting values; rejects missing or mismatched value whenever `expected_run_id` is supplied
  (and rejects missing run_id when `require_context=True`).
- Prevents cross-run receipt replay while preserving legitimate same-run worker restart and
  idempotent reconciliation (`reconciled_duplicate`, `timeout_after_commit_verified_committed`).
- Requires valid committed receipts for EVERY requested action before `all_requested_committed=True`.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

OK_RECEIPT_STATUSES: frozenset[str] = frozenset({
    "committed",
    "reconciled_duplicate",
    "timeout_after_commit_verified_committed",
})


class ReceiptVerificationResult(BaseModel):
    valid_receipts: list[dict[str, Any]] = Field(default_factory=list)
    rejected_receipts: list[dict[str, str]] = Field(default_factory=list)
    matched_action_ids: list[str] = Field(default_factory=list)
    missing_action_ids: list[str] = Field(default_factory=list)
    all_requested_committed: bool = False
    has_any_valid: bool = False


def _extract_context_field(rc: dict[str, Any], key: str) -> tuple[str, bool]:
    """Read `key` from top-level receipt and `effect_summary`; returns `(value, has_conflict)`."""
    top_raw = rc.get(key)
    eff = rc.get("effect_summary") if isinstance(rc.get("effect_summary"), dict) else {}
    eff_raw = eff.get(key)
    top_val = str(top_raw).strip() if top_raw is not None and str(top_raw).strip() else ""
    eff_val = str(eff_raw).strip() if eff_raw is not None and str(eff_raw).strip() else ""
    if top_val and eff_val and top_val != eff_val:
        return "", True
    return top_val or eff_val, False


def verify_receipts(
    receipts: list[dict[str, Any]] | None,
    *,
    requested_action_ids: list[str] | None = None,
    expected_approval_ids: dict[str, str] | None = None,
    expected_matter: str | None = None,
    expected_run_id: str | None = None,
    expected_actor_id: str | None = None,
    require_context: bool = True,
) -> ReceiptVerificationResult:
    """Validate execution receipts strictly against mandatory fields and authorized execution context."""
    valid: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    matched_ids: list[str] = []

    req_list = [str(a).strip() for a in requested_action_ids if str(a).strip()] if requested_action_ids is not None else None
    req_set = set(req_list) if req_list is not None else None
    exp_matter = str(expected_matter).strip() if expected_matter is not None and str(expected_matter).strip() else ""
    exp_run = str(expected_run_id).strip() if expected_run_id is not None and str(expected_run_id).strip() else ""
    exp_actor = str(expected_actor_id).strip() if expected_actor_id is not None and str(expected_actor_id).strip() else ""

    for rc in (receipts or []):
        if not isinstance(rc, dict):
            rejected.append({"action_id": "", "reason": "malformed_receipt_not_dict"})
            continue

        aid = str(rc.get("action_id") or "").strip()
        rid = str(rc.get("receipt_id") or "").strip()
        status = str(rc.get("status") or "").strip()
        appr = str(rc.get("approval_id") or "").strip()

        if not rid:
            rejected.append({"action_id": aid, "reason": "missing_receipt_id"})
            continue
        if not aid:
            rejected.append({"action_id": aid, "reason": "missing_action_id"})
            continue
        if status not in OK_RECEIPT_STATUSES:
            rejected.append({"action_id": aid, "reason": f"invalid_receipt_status:{status or 'missing'}"})
            continue
        if not appr:
            rejected.append({"action_id": aid, "reason": "missing_approval_id"})
            continue

        # Action & approval binding
        if req_set is not None and aid not in req_set:
            rejected.append({"action_id": aid, "reason": "action_not_requested"})
            continue
        if expected_approval_ids is not None and aid in expected_approval_ids:
            exp_appr = str(expected_approval_ids[aid] or "").strip()
            if not exp_appr or appr != exp_appr:
                rejected.append({"action_id": aid, "reason": "approval_id_mismatch"})
                continue

        # Matter binding (fail closed on conflict, missing when required/expected, or mismatch!)
        rc_matter, matter_conflict = _extract_context_field(rc, "matter")
        if matter_conflict:
            rejected.append({"action_id": aid, "reason": "conflicting_matter_fields"})
            continue
        if exp_matter:
            if not rc_matter:
                rejected.append({"action_id": aid, "reason": "missing_matter"})
                continue
            if rc_matter != exp_matter:
                rejected.append({"action_id": aid, "reason": "matter_mismatch"})
                continue
        elif require_context and not rc_matter:
            rejected.append({"action_id": aid, "reason": "missing_matter"})
            continue

        # Run-ID binding (prevents cross-run replay while preserving same-run restart/reconcile!)
        rc_run, run_conflict = _extract_context_field(rc, "run_id")
        if run_conflict:
            rejected.append({"action_id": aid, "reason": "conflicting_run_id_fields"})
            continue
        if exp_run:
            if not rc_run:
                rejected.append({"action_id": aid, "reason": "missing_run_id"})
                continue
            if rc_run != exp_run:
                rejected.append({"action_id": aid, "reason": "run_id_mismatch"})
                continue
        elif require_context and not rc_run:
            rejected.append({"action_id": aid, "reason": "missing_run_id"})
            continue

        # Optional actor binding
        if exp_actor:
            exec_by = str(rc.get("executed_by") or "").strip()
            if not exec_by or exec_by != exp_actor:
                rejected.append({"action_id": aid, "reason": "executed_by_mismatch"})
                continue

        valid.append(rc)
        if aid not in matched_ids:
            matched_ids.append(aid)

    missing_ids = [a for a in (req_list or []) if a not in matched_ids]
    all_req_ok = bool(req_list) and not missing_ids
    return ReceiptVerificationResult(
        valid_receipts=valid,
        rejected_receipts=rejected,
        matched_action_ids=matched_ids,
        missing_action_ids=missing_ids,
        all_requested_committed=all_req_ok,
        has_any_valid=bool(valid),
    )
