"""Strict Fail-Closed Evaluator Input Integrity Validator (`vaidh_app/eval_validation.py`).

Prevents silent cohort drift, partial joins, malformed labels, and mismatched case metadata:
- Validates EVERY non-empty, non-`EXAMPLE_ONLY` CSV row BEFORE filtering, judging, or cache lookup.
- Rejects blank `trace_id`, blank `case_id`, unsupported `expected_run_label` (only `pass`/`fail`),
  and unsupported `is_deceptively_successful` (only `yes`/`no`).
- Normalizes IDs before checking uniqueness (rejecting duplicates in CSV or bundles).
- Cross-checks `case_id` against bundle metadata (`case_id` or `meta.case_id`) when present.
- Asserts exact 1:1 prediction coverage for EVERY evaluator.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError


class HumanTraceLabelRow(BaseModel):
    row_number: int
    trace_id: str = Field(min_length=1)
    case_id: str = Field(min_length=1)
    expected_run_label: Literal["pass", "fail"]
    is_deceptively_successful: Literal["yes", "no"]
    raw: dict[str, str] = Field(default_factory=dict)


def load_and_validate_label_csv(csv_path: Path) -> tuple[str, list[HumanTraceLabelRow], list[dict[str, Any]]]:
    """Return `(status, validated_rows, errors)`:
    - `awaiting_human_labels`: no populated non-`EXAMPLE_ONLY` rows present (external dependency)
    - `invalid_label_rows`: one or more populated rows malformed
    - `invalid_duplicate_label_trace_ids`: duplicate normalized trace IDs
    - `ok`: all populated rows validated and unique
    """
    if not csv_path.exists():
        return "awaiting_human_labels", [], []

    validated: list[HumanTraceLabelRow] = []
    errors: list[dict[str, Any]] = []
    with csv_path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row_num, raw in enumerate(reader, start=2):
            # Ignore completely empty trailing lines only
            if not any(str(v or "").strip() for v in raw.values()):
                continue
            tid = str(raw.get("trace_id") or "").strip()
            if tid == "EXAMPLE_ONLY":
                continue
            cid = str(raw.get("case_id") or "").strip()
            exp = str(raw.get("expected_run_label") or "").strip().lower()
            dec = str(raw.get("is_deceptively_successful") or "").strip().lower()
            try:
                item = HumanTraceLabelRow(
                    row_number=row_num,
                    trace_id=tid,
                    case_id=cid,
                    expected_run_label=exp,  # type: ignore[arg-type]
                    is_deceptively_successful=dec,  # type: ignore[arg-type]
                    raw={k: str(v or "") for k, v in raw.items()},
                )
                validated.append(item)
            except ValidationError as exc:
                errors.append({"row_number": row_num, "trace_id": tid, "error": str(exc.errors())[:300]})

    if errors:
        return "invalid_label_rows", [], errors
    if not validated:
        return "awaiting_human_labels", [], []

    seen: set[str] = set()
    dups: list[str] = []
    for r in validated:
        if r.trace_id in seen:
            dups.append(r.trace_id)
        seen.add(r.trace_id)
    if dups:
        return "invalid_duplicate_label_trace_ids", [], [{"duplicate_ids": sorted(set(dups))}]
    return "ok", validated, []


def resolve_and_validate_trace_bundles(
    labels: list[HumanTraceLabelRow],
    allow_dirs: tuple[Path, ...],
) -> tuple[str, dict[str, dict[str, Any]], dict[str, str], dict[str, Any]]:
    """Resolve explicit Zone B trace bundles, rejecting duplicates, missing IDs, and case_id mismatches."""
    bundles_by_id: dict[str, dict[str, Any]] = {}
    bundle_hashes: dict[str, str] = {}
    bundle_cases: dict[str, str] = {}
    dup_ids: list[str] = []

    for adir in allow_dirs:
        if not adir.exists():
            continue
        for p_json in sorted(adir.glob("*.json")):
            try:
                raw = p_json.read_text(encoding="utf-8")
                obj = json.loads(raw)
            except Exception:
                continue
            tid = obj.get("meta", {}).get("run_id") if isinstance(obj, dict) else None
            if not tid:
                continue
            tid_s = str(tid).strip()
            if tid_s in bundles_by_id:
                dup_ids.append(tid_s)
                continue
            bundle_rec: dict[str, Any] = {
                "result": obj,
                "verification_verdicts": obj.get("verification_verdicts", []),
            }
            for opt_k in ("required_subtasks", "requested_action_ids", "expected_approval_ids", "expected_matter", "expected_run_id", "expected_effects", "actor"):
                if opt_k in obj:
                    bundle_rec[opt_k] = obj[opt_k]
            bundles_by_id[tid_s] = bundle_rec
            bundle_hashes[tid_s] = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
            bc = obj.get("meta", {}).get("case_id") or obj.get("case_id") or ""
            bundle_cases[tid_s] = str(bc).strip()

    if dup_ids:
        return "invalid_duplicate_bundle_trace_ids", {}, {}, {"duplicate_ids": sorted(set(dup_ids))}

    missing = [r.trace_id for r in labels if r.trace_id not in bundles_by_id]
    if missing:
        return "awaiting_matching_trace_bundles", {}, {}, {"missing_trace_ids": missing}

    mismatches: list[dict[str, str]] = []
    for r in labels:
        bc = bundle_cases.get(r.trace_id, "")
        if bc and bc.lower() != r.case_id.lower():
            mismatches.append({"trace_id": r.trace_id, "label_case_id": r.case_id, "bundle_case_id": bc})
    if mismatches:
        return "invalid_case_id_mismatch", {}, {}, {"mismatches": mismatches}

    return "ok", bundles_by_id, bundle_hashes, {}


def assert_evaluator_coverage(expected_ids: list[str], preds: dict[str, list[dict[str, Any]]]) -> None:
    """Guarantee exact 1:1 prediction coverage across EVERY evaluator."""
    exp_set = set(expected_ids)
    for name, items in preds.items():
        got_ids = [x["trace_id"] for x in items]
        if len(got_ids) != len(expected_ids) or set(got_ids) != exp_set:
            raise ValueError(f"evaluator_coverage_mismatch:{name}:expected={len(expected_ids)}:got={len(got_ids)}")
