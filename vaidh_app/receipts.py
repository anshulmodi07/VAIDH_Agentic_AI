"""Shared durable execution receipt verification with MANDATORY trusted context (P0-5).

Single source of truth used by BOTH `vaidh_app/runner.py` and `vaidh_app/orchestrator.py`.

Strict invariants:
- NEVER infer `expected_run_id`, `expected_matter`, or `expected_approval_ids` from receipts!
- When `require_context=True` (default):
  * Blank/missing `expected_run_id` -> FAIL CLOSED (`missing_expected_run_context`).
  * Blank/missing `expected_matter` -> FAIL CLOSED (`missing_expected_matter_context`).
- When `requested_action_ids` is non-empty and `require_approval_binding=True` (default):
  * `expected_approval_ids` MUST contain a non-empty entry for EVERY requested `action_id`
    (otherwise FAIL CLOSED with `missing_expected_approval_binding`).
- Mandatory non-empty fields on EVERY accepted receipt:
  `receipt_id`, `action_id`, `status` (in `OK_RECEIPT_STATUSES`), `approval_id`, `matter`, `run_id`.
- Rejects conflicts between top-level and `effect_summary` fields (`matter`, `run_id`).
- Conflicting duplicate receipts for the SAME `action_id` (any invalid/mismatched receipt paired
  with a valid receipt) FAIL CLOSED for that action (`conflicting_receipts_for_action`).
- Preserves legitimate same-run restart & idempotent reconciliation
  (`timeout_after_commit_verified_committed` + `reconciled_duplicate` with matching context).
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
    require_approval_binding: bool = True,
) -> ReceiptVerificationResult:
    """Validate execution receipts strictly against mandatory trusted authorization context."""
    req_list = [str(a).strip() for a in requested_action_ids if str(a).strip()] if requested_action_ids is not None else None
    req_set = set(req_list) if req_list is not None else None
    exp_matter = str(expected_matter).strip() if expected_matter is not None and str(expected_matter).strip() else ""
    exp_run = str(expected_run_id).strip() if expected_run_id is not None and str(expected_run_id).strip() else ""
    exp_actor = str(expected_actor_id).strip() if expected_actor_id is not None and str(expected_actor_id).strip() else ""

    raw_receipts = list(receipts or [])
    rejected: list[dict[str, str]] = []

    # Fast-fail if there is nothing to verify and no requested actions
    if not raw_receipts and not req_list:
        return ReceiptVerificationResult(
            valid_receipts=[], rejected_receipts=[], matched_action_ids=[],
            missing_action_ids=[], all_requested_committed=False, has_any_valid=False,
        )

    # Mandatory trusted context check (NEVER infer expected context from receipts!)
    if require_context and not exp_matter:
        return ReceiptVerificationResult(
            valid_receipts=[],
            rejected_receipts=[{"action_id": a, "reason": "missing_expected_matter_context"} for a in (req_list or [""])],
            matched_action_ids=[],
            missing_action_ids=list(req_list or []),
            all_requested_committed=False,
            has_any_valid=False,
        )
    if require_context and not exp_run:
        return ReceiptVerificationResult(
            valid_receipts=[],
            rejected_receipts=[{"action_id": a, "reason": "missing_expected_run_context"} for a in (req_list or [""])],
            matched_action_ids=[],
            missing_action_ids=list(req_list or []),
            all_requested_committed=False,
            has_any_valid=False,
        )

    # Mandatory approval binding for every requested action ID!
    # Also fail closed when receipts are present with BOTH requested_action_ids=None and expected_approval_ids=None!
    if raw_receipts and require_approval_binding and req_list is None and expected_approval_ids is None:
        return ReceiptVerificationResult(
            valid_receipts=[],
            rejected_receipts=[{"action_id": str(r.get("action_id") or "") if isinstance(r, dict) else "", "reason": "missing_requested_action_and_approval_context"} for r in raw_receipts],
            matched_action_ids=[],
            missing_action_ids=[],
            all_requested_committed=False,
            has_any_valid=False,
        )
    if req_list and require_approval_binding:
        missing_bindings = [
            a for a in req_list
            if not expected_approval_ids or not str(expected_approval_ids.get(a) or "").strip()
        ]
        if missing_bindings:
            return ReceiptVerificationResult(
                valid_receipts=[],
                rejected_receipts=[{"action_id": a, "reason": "missing_expected_approval_binding"} for a in missing_bindings],
                matched_action_ids=[],
                missing_action_ids=list(req_list),
                all_requested_committed=False,
                has_any_valid=False,
            )

    valid: list[dict[str, Any]] = []
    matched_ids: list[str] = []
    conflicted_aids: set[str] = set()
    valid_fingerprints: dict[str, tuple[str, str, str, str]] = {}

    for rc in raw_receipts:
        if not isinstance(rc, dict):
            rejected.append({"action_id": "", "reason": "malformed_receipt_not_dict"})
            continue

        aid = str(rc.get("action_id") or "").strip()
        rid = str(rc.get("receipt_id") or "").strip()
        status = str(rc.get("status") or "").strip()
        appr = str(rc.get("approval_id") or "").strip()

        def _rej(reason: str) -> None:
            rejected.append({"action_id": aid, "reason": reason})
            if aid and (req_set is None or aid in req_set):
                conflicted_aids.add(aid)

        if not rid:
            _rej("missing_receipt_id")
            continue
        if not aid:
            _rej("missing_action_id")
            continue
        if status not in OK_RECEIPT_STATUSES:
            _rej(f"invalid_receipt_status:{status or 'missing'}")
            continue
        if not appr:
            _rej("missing_approval_id")
            continue

        if req_set is not None and aid not in req_set:
            rejected.append({"action_id": aid, "reason": "action_not_requested"})
            continue
        if expected_approval_ids is not None:
            exp_appr = str(expected_approval_ids.get(aid) or "").strip()
            if require_approval_binding and not exp_appr:
                _rej("missing_expected_approval_binding")
                continue
            if exp_appr and appr != exp_appr:
                _rej("approval_id_mismatch")
                continue
        elif require_approval_binding and req_set is not None:
            _rej("missing_expected_approval_binding")
            continue

        rc_matter, matter_conflict = _extract_context_field(rc, "matter")
        if matter_conflict:
            _rej("conflicting_matter_fields")
            continue
        if exp_matter:
            if not rc_matter:
                _rej("missing_matter")
                continue
            if rc_matter != exp_matter:
                _rej("matter_mismatch")
                continue
        elif require_context and not rc_matter:
            _rej("missing_matter")
            continue

        rc_run, run_conflict = _extract_context_field(rc, "run_id")
        if run_conflict:
            _rej("conflicting_run_id_fields")
            continue
        if exp_run:
            if not rc_run:
                _rej("missing_run_id")
                continue
            if rc_run != exp_run:
                _rej("run_id_mismatch")
                continue
        elif require_context and not rc_run:
            _rej("missing_run_id")
            continue

        if exp_actor:
            exec_by = str(rc.get("executed_by") or "").strip()
            if not exec_by or exec_by != exp_actor:
                _rej("executed_by_mismatch")
                continue

        # Ensure multiple valid receipts for same action agree on exact identity (idempotent reconciliation!)
        fp = (rid, appr, rc_matter, rc_run)
        if aid in valid_fingerprints and valid_fingerprints[aid] != fp:
            _rej("conflicting_receipts_for_action")
            continue
        valid_fingerprints[aid] = fp

        valid.append(rc)
        if aid not in matched_ids:
            matched_ids.append(aid)

    # Remove any action_id that suffered a conflicting/invalid receipt in the same batch!
    if conflicted_aids:
        valid = [r for r in valid if str(r.get("action_id") or "").strip() not in conflicted_aids]
        matched_ids = [a for a in matched_ids if a not in conflicted_aids]
        for ca in sorted(conflicted_aids):
            if not any(r["action_id"] == ca and r["reason"] == "conflicting_receipts_for_action" for r in rejected):
                rejected.append({"action_id": ca, "reason": "conflicting_receipts_for_action"})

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
