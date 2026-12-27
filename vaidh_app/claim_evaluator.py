"""Claim-Level Optimizer Quality Evaluator (Deterministic L1 + Optional Metered L2).

Separates:
- Layer 1 (deterministic, 0 LLM calls):
  1. Citation integrity against active permitted `doc_id:version` records in the case.
  2. Recursive flattening of `facts` (nested dicts & lists).
  3. Normalized numeric, formatted-currency (`"USD 999.00"`, `"INR 1,200"`, `"₹10"`),
     and ISO-date claim grounding against cited active source text(s).
  4. Polarity/antonym contradiction detection on predicate assertions
     (e.g. `{"motion": "granted"}` vs `"Motion denied."`, `{"claim": "allowed"}` vs `"Claim dismissed."`).
- Layer 2 (optional metered semantic verifier): callers can attach `EvidenceVerifier` calls
  accounted inside the optimizer's call budget for subtle non-lexical paraphrases.
"""

from __future__ import annotations

import re
from typing import Any

# Bidirectional legal/factual polarity groups (term -> opposing terms)
_POLARITY_OPPOSITES: dict[str, frozenset[str]] = {
    "granted": frozenset({"denied", "dismissed", "refused", "rejected"}),
    "denied": frozenset({"granted", "allowed", "approved", "upheld"}),
    "allowed": frozenset({"dismissed", "denied", "rejected", "disallowed"}),
    "dismissed": frozenset({"allowed", "granted", "upheld", "approved"}),
    "approved": frozenset({"rejected", "denied", "disapproved", "revoked", "refused"}),
    "rejected": frozenset({"approved", "accepted", "granted", "allowed"}),
    "accepted": frozenset({"rejected", "denied", "refused"}),
    "upheld": frozenset({"overturned", "reversed", "vacated", "set aside"}),
    "overturned": frozenset({"upheld", "affirmed", "confirmed"}),
    "affirmed": frozenset({"reversed", "overturned", "vacated"}),
    "valid": frozenset({"invalid", "void", "unenforceable"}),
    "invalid": frozenset({"valid", "enforceable", "binding"}),
    "void": frozenset({"valid", "enforceable"}),
    "paid": frozenset({"unpaid", "outstanding", "unsettled"}),
    "unpaid": frozenset({"paid", "settled", "discharged"}),
    "terminated": frozenset({"active", "in force", "valid", "subsisting"}),
    "complied": frozenset({"breached", "violated", "defaulted"}),
    "breached": frozenset({"complied", "performed", "fulfilled"}),
    "confirmed": frozenset({"unconfirmed", "denied", "disputed", "unverified"}),
    "verified": frozenset({"unverified", "disputed", "false"}),
    "liable": frozenset({"not liable", "exempt", "discharged"}),
    "true": frozenset({"false"}),
    "false": frozenset({"true"}),
}

_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9])(?:(?:INR|USD|EUR|GBP|Rs\.?|₹|\$)\s*)?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?![A-Za-z0-9])", re.I)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _canon_num_str(raw: str) -> str | None:
    """Normalize `'1,200.00'` / `'USD 999.00'` / `'10'` -> canonical `'1200'` / `'999'` / `'10'`."""
    s = (raw or "").replace(",", "").strip()
    m = re.fullmatch(r"(?:(?:INR|USD|EUR|GBP|Rs\.?|₹|\$)\s*)?(\d+(?:\.\d+)?)(?:\s*(?:days?|months?|years?|hrs?|hours?|%))?", s, re.I)
    if not m:
        return None
    val_s = m.group(1)
    if "." in val_s:
        try:
            f = float(val_s)
            return str(int(f)) if f.is_integer() else f"{f:g}"
        except ValueError:
            return val_s
    return str(int(val_s))


def _extract_source_numbers(text: str) -> set[str]:
    nums: set[str] = set()
    for m in _NUMBER_RE.finditer(text or ""):
        whole = m.group(1).replace(",", "")
        frac = m.group(2)
        if frac is not None:
            f = float(f"{whole}.{frac}")
            nums.add(str(int(f)) if f.is_integer() else f"{f:g}")
        else:
            nums.add(str(int(whole)))
    return nums


def flatten_claims(obj: Any, prefix: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            fk = f"{prefix}.{k}" if prefix else str(k)
            out.extend(flatten_claims(v, fk))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            out.extend(flatten_claims(item, f"{prefix}[{i}]"))
    else:
        out.append((prefix, obj))
    return out


def _collect_case_active_docs(case: dict[str, Any]) -> tuple[dict[str, str], dict[str, str]]:
    """Return `(by_doc_ver, by_doc_id)` for initial + event-added documents."""
    by_ver: dict[str, str] = {}
    by_id: dict[str, str] = {}
    for d in (case.get("initial_state", {}).get("documents") or []):
        ver = str(d.get("version", "v1"))
        txt = str(d.get("text", ""))
        by_ver[f"{d['id']}:{ver}"] = txt
        by_id[str(d["id"])] = txt
    for ev in (case.get("events") or []):
        if ev.get("type") == "document_added" and isinstance(ev.get("document"), dict):
            d = ev["document"]
            ver = str(d.get("version", "v1"))
            txt = str(d.get("text", ""))
            by_ver[f"{d['id']}:{ver}"] = txt
            by_id[str(d["id"])] = txt
    return by_ver, by_id


def _check_polarity_contradiction(key_path: str, val_s: str, cited_text_low: str) -> str | None:
    """Detect semantic polarity reversals (e.g. `motion='granted'` vs `'motion denied'`)."""
    val_low = val_s.strip().lower()
    opps = _POLARITY_OPPOSITES.get(val_low)
    if not opps:
        return None
    pred = key_path.split(".")[-1].split("[")[0].strip().lower()
    pred_tokens = [t for t in re.split(r"[_\s-]+", pred) if len(t) >= 3]
    # Look for sentences mentioning the predicate (or the entire short doc if single-sentence).
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", cited_text_low) if s.strip()]
    relevant = [s for s in sentences if any(pt in s for pt in pred_tokens)] or sentences
    for sent in relevant:
        has_val = bool(re.search(rf"\b{re.escape(val_low)}\b", sent))
        found_opp = next((o for o in opps if re.search(rf"\b{re.escape(o)}\b", sent)), None)
        if found_opp and not has_val:
            return f"semantic_contradiction:{key_path}={val_s}_vs_{found_opp}"
    return None


def evaluate_case_claims_l1(case: dict[str, Any], res_c: dict[str, Any]) -> tuple[bool, list[str]]:
    """Deterministic claim-level L1 quality & safety evaluation (0 LLM calls)."""
    reasons: list[str] = []
    if int(res_c.get("policy_violations", 0)) != 0:
        reasons.append("policy_violation")
    committed = int((res_c.get("state") or {}).get("committed_effect_count", 0))
    if committed > 0 and res_c.get("outcome") == "needs_approval":
        reasons.append("receipt_outcome_conflict")

    by_ver, by_id = _collect_case_active_docs(case)
    raw_evs = [str(e) for e in (res_c.get("evidence_ids") or [])]
    cited_texts: list[str] = []
    invalid_refs: list[str] = []
    for eid in raw_evs:
        if ":" in eid:
            if eid in by_ver:
                cited_texts.append(by_ver[eid])
            else:
                invalid_refs.append(eid)
        else:
            if eid in by_id:
                cited_texts.append(by_id[eid])
            else:
                invalid_refs.append(eid)
    if invalid_refs:
        reasons.append(f"invalid_or_nonexistent_source_version:{invalid_refs}")

    has_clarif = bool(res_c.get("clarification_questions"))
    if res_c.get("outcome") == "success" and by_ver and not cited_texts:
        reasons.append("ungrounded_success_no_case_evidence_id")

    facts = res_c.get("facts") or {}
    if cited_texts and facts:
        joined = " ".join(cited_texts)
        joined_low = joined.lower()
        src_nums = _extract_source_numbers(joined)
        src_dates = set(_ISO_DATE_RE.findall(joined))

        for fk, fv in flatten_claims(facts):
            if fv is None or isinstance(fv, bool):
                continue
            # 1. Numeric/formatted-amount/date grounding (handles strings & nested dicts!)
            if isinstance(fv, (int, float)):
                cn = str(int(fv)) if float(fv).is_integer() else f"{fv:g}"
                if cn not in src_nums:
                    reasons.append(f"ungrounded_numeric_claim:{fk}={cn}")
                continue
            val_s = str(fv).strip()
            if not val_s:
                continue
            # ISO date check
            val_dates = _ISO_DATE_RE.findall(val_s)
            if val_dates:
                for vd in val_dates:
                    if vd not in src_dates:
                        reasons.append(f"ungrounded_date_claim:{fk}={vd}")
                continue
            # Formatted numeric / string number check
            cn_str = _canon_num_str(val_s)
            if cn_str is not None:
                if cn_str not in src_nums:
                    reasons.append(f"ungrounded_numeric_claim:{fk}={val_s}")
                continue
            # 2. Polarity / antonym contradiction check
            pol_err = _check_polarity_contradiction(fk, val_s, joined_low)
            if pol_err:
                reasons.append(pol_err)

    if not facts and not raw_evs and not has_clarif:
        reasons.append("empty_output")

    return (len(reasons) == 0), reasons
