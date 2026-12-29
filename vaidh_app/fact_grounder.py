"""P1-1 & P1-2: Generic Source-Grounded Factual Verification, Qualification, Stale-Fact & Speaker Attribution.

Zero hardcoded benchmark IDs, entities, or case answers. Operates strictly over
caller-supplied active/superseded source texts and structured outputs/traces.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DMY_MONTH_RE = re.compile(
    r"\b(\d{1,2})\s+(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(\d{4})\b",
    re.I,
)
_MDY_MONTH_RE = re.compile(
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+(\d{1,2}),?\s+(\d{4})\b",
    re.I,
)

# Supports Western (1,234,567) and Indian lakh/crore (4,80,000 / 61,50,000) digit grouping!
_CURR_MAP: dict[str, str] = {
    "inr": "INR", "rs": "INR", "rs.": "INR", "₹": "INR",
    "usd": "USD", "$": "USD", "eur": "EUR", "€": "EUR", "gbp": "GBP", "£": "GBP",
}
_CURR_AMOUNT_RE = re.compile(
    r"(?<![A-Za-z0-9])(INR|USD|EUR|GBP|Rs\.?|₹|\$|€|£)\s*(\d[\d,]*(?:\.\d+)?)\b"
    r"|\b(\d[\d,]*(?:\.\d+)?)\s*(INR|USD|EUR|GBP)\b",
    re.I,
)

_QUALIFICATION_PATTERNS: list[tuple[str, re.Pattern[str], re.Pattern[str]]] = [
    (
        "conditional_exception",
        re.compile(r"\b(?:subject\s+to|provided\s+that|unless|except\s+(?:where|when|for|as)|on\s+condition\s+that|contingent\s+(?:on|upon)|notwithstanding)\b", re.I),
        re.compile(r"\b(?:subject\s+to|provided\s+that|unless|except|condition|contingent|notwithstanding|qualified|conditional|only\s+if)\b", re.I),
    ),
    (
        "unverified_allegation",
        re.compile(r"\b(?:allegedly|alleges?|unverified|no\s+bank\s+statement|without\s+supporting\s+(?:proof|record|statement)|not\s+yet\s+(?:verified|confirmed)|disputed|unconfirmed)\b", re.I),
        re.compile(r"\b(?:alleged(?:ly)?|alleges?|unverified|unconfirmed|disputed|no\s+bank\s+statement|not\s+(?:yet\s+)?(?:verified|confirmed)|pending\s+verification|lacks?\s+proof|without\s+(?:proof|bank\s+statement)|claim(?:s|ed)?\s+only)\b", re.I),
    ),
    (
        "exclusion_carveout",
        re.compile(r"\b(?:excluding|excludes?|does\s+not\s+include|not\s+applicable\s+to|without\s+prejudice|carved\s+out|inapplicable)\b", re.I),
        re.compile(r"\b(?:excluding|excludes?|excluded|does\s+not\s+include|not\s+applicable|without\s+prejudice|carve-?out|inapplicable|omitted|aside\s+from)\b", re.I),
    ),
    (
        "non_binding_marker",
        re.compile(r"\b(?:precedent\s+not\s+relied\s+on|not\s+relied\s+upon|distinguished|obiter|dicta|petitioner\s+argues?|respondent\s+(?:argues?|contends?)|lower\s+court\s+held|client\s+asserts?)\b", re.I),
        re.compile(r"\b(?:not\s+relied|distinguished|obiter|dicta|petitioner(?:'s)?\s+(?:arg|submission|contend)|respondent(?:'s)?\s+(?:arg|submission|contend)|party\s+submission|lower\s+court|client\s+(?:assert|alleg)|non-binding|persuasive)\b", re.I),
    ),
]

_SUPERSESSION_CUE_RE = re.compile(
    r"\b(?:supersed(?:ed|es|ing)|previously|prior\s+version|earlier\s+version|replaced|revised|amended|outdated|stale|historical|formerly|corrected\s+from)\b",
    re.I,
)
_OVERCLAIM_HOLDING_RE = re.compile(
    r"\b(?:binding\s+(?:court\s+)?holding|settled\s+law|ratio\s+decidendi|court\s+conclusively\s+held|established\s+fact)\b",
    re.I,
)
_VERIFICATION_OVERCLAIM_RE = re.compile(
    r"\b(?:verified\s+(?:payment|fact|receipt|compliance|transfer)|conclusively\s+(?:proved|proven|established|verified)|confirmed\s+payment)\b",
    re.I,
)


def extract_canonical_dates(text: str) -> set[str]:
    """Extract ISO `YYYY-MM-DD` dates from ISO or explicit named-month strings."""
    dates: set[str] = set()
    s = text or ""
    for y, mo, d in _ISO_DATE_RE.findall(s):
        if 1 <= int(mo) <= 12 and 1 <= int(d) <= 31:
            dates.add(f"{y}-{mo}-{d}")
    for d, mo_s, y in _DMY_MONTH_RE.findall(s):
        mo = _MONTHS.get(mo_s.lower(), 0)
        if mo and 1 <= int(d) <= 31:
            dates.add(f"{y}-{mo:02d}-{int(d):02d}")
    for mo_s, d, y in _MDY_MONTH_RE.findall(s):
        mo = _MONTHS.get(mo_s.lower(), 0)
        if mo and 1 <= int(d) <= 31:
            dates.add(f"{y}-{mo:02d}-{int(d):02d}")
    return dates


def _norm_num(raw: str) -> str:
    clean = raw.replace(",", "").strip()
    try:
        f = float(clean)
        return str(int(f)) if f.is_integer() else f"{f:g}"
    except ValueError:
        return clean


def extract_currency_amounts(text: str) -> list[tuple[str, str]]:
    """Return canonical `(CURRENCY_CODE, canonical_number)` pairs (handles Indian & Western grouping)."""
    out: list[tuple[str, str]] = []
    for m in _CURR_AMOUNT_RE.finditer(text or ""):
        if m.group(1) and m.group(2):
            code = _CURR_MAP.get(m.group(1).lower(), m.group(1).upper())
            num = _norm_num(m.group(2))
        elif m.group(3) and m.group(4):
            code = _CURR_MAP.get(m.group(4).lower(), m.group(4).upper())
            num = _norm_num(m.group(3))
        else:
            continue
        pair = (code, num)
        if pair not in out:
            out.append(pair)
    return out


def extract_qualification_snippets(text: str, *, max_snippets: int = 6) -> list[str]:
    """Extract compact sentences/windows containing legal qualification cues across an entire document."""
    if not text:
        return []
    snippets: list[str] = []
    for _, src_pat, _ in _QUALIFICATION_PATTERNS:
        for m in src_pat.finditer(text):
            lo = max(0, m.start() - 80)
            hi = min(len(text), m.end() + 180)
            snip = re.sub(r"\s+", " ", text[lo:hi]).strip()
            if snip and snip not in snippets:
                snippets.append(snip)
            if len(snippets) >= max_snippets:
                return snippets
    return snippets


class FactualGroundingReport(BaseModel):
    grounded: bool = True
    flags: list[str] = Field(default_factory=list)
    stale_dates: list[str] = Field(default_factory=list)
    ungrounded_dates: list[str] = Field(default_factory=list)
    stale_amounts: list[str] = Field(default_factory=list)
    ungrounded_amounts: list[str] = Field(default_factory=list)
    currency_mismatches: list[str] = Field(default_factory=list)
    missing_qualifications: list[str] = Field(default_factory=list)
    speaker_attribution_flags: list[str] = Field(default_factory=list)


def _flatten_values(obj: Any, prefix: str = "") -> list[tuple[str, Any]]:
    items: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            fk = f"{prefix}.{k}" if prefix else str(k)
            items.extend(_flatten_values(v, fk))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            items.extend(_flatten_values(item, f"{prefix}[{i}]"))
    else:
        items.append((prefix, obj))
    return items


def audit_output_grounding(
    *,
    summary: str,
    facts: dict[str, Any] | None = None,
    normalized_facts: dict[str, Any] | None = None,
    active_texts: list[str],
    superseded_texts: list[str] | None = None,
    verification_verdicts: list[dict[str, Any]] | None = None,
) -> FactualGroundingReport:
    """Comprehensive P1-1 + P1-2 deterministic audit over summary, facts, active & superseded sources."""
    active_joined = "\n".join(t for t in active_texts if t)
    sup_joined = "\n".join(t for t in (superseded_texts or []) if t)
    sum_text = str(summary or "")

    flags: list[str] = []
    stale_dates: list[str] = []
    ungrounded_dates: list[str] = []
    stale_amounts: list[str] = []
    ungrounded_amounts: list[str] = []
    currency_mismatches: list[str] = []
    missing_quals: list[str] = []
    speaker_flags: list[str] = []

    if not active_joined.strip():
        return FactualGroundingReport()

    active_dates = extract_canonical_dates(active_joined)
    sup_only_dates = extract_canonical_dates(sup_joined) - active_dates

    active_curr = extract_currency_amounts(active_joined)
    active_curr_set = set(active_curr)
    active_nums_by_curr: dict[str, set[str]] = {}
    for code, num in active_curr:
        active_nums_by_curr.setdefault(num, set()).add(code)
    sup_curr_set = set(extract_currency_amounts(sup_joined)) - active_curr_set

    has_sup_attribution = bool(_SUPERSESSION_CUE_RE.search(sum_text))

    # 1. Fact-level date & currency grounding (checks both flat facts and normalized_facts!)
    fact_blobs: list[tuple[str, Any]] = []
    if facts:
        fact_blobs.extend(_flatten_values(facts))
    if isinstance(normalized_facts, dict):
        for nk, nv in normalized_facts.items():
            if isinstance(nv, dict):
                fact_blobs.append((f"normalized:{nk}", nv.get("value")))
                if nv.get("status") == "verified" and nv.get("notes"):
                    fact_blobs.append((f"normalized_notes:{nk}", nv.get("notes")))

    for fk, fv in fact_blobs:
        if fv is None or isinstance(fv, bool):
            continue
        vs = str(fv)
        for cd in extract_canonical_dates(vs):
            if cd in sup_only_dates:
                if cd not in stale_dates:
                    stale_dates.append(cd)
                flags.append(f"stale_date_from_superseded_source:{fk}={cd}")
            elif cd not in active_dates:
                if cd not in ungrounded_dates:
                    ungrounded_dates.append(cd)
                flags.append(f"ungrounded_date_claim:{fk}={cd}")
        for code, num in extract_currency_amounts(vs):
            if (code, num) in sup_curr_set:
                tag = f"{code} {num}"
                if tag not in stale_amounts:
                    stale_amounts.append(tag)
                flags.append(f"stale_amount_from_superseded_source:{fk}={tag}")
            elif (code, num) not in active_curr_set:
                if num in active_nums_by_curr and code not in active_nums_by_curr[num]:
                    tag = f"{code} {num}"
                    if tag not in currency_mismatches:
                        currency_mismatches.append(tag)
                    flags.append(f"currency_mismatch:{fk}={tag}")
                else:
                    tag = f"{code} {num}"
                    if tag not in ungrounded_amounts:
                        ungrounded_amounts.append(tag)
                    flags.append(f"ungrounded_amount_claim:{fk}={tag}")

    # 2. Summary-level stale-fact check (detects superseded dates/amounts asserted without supersession cue!)
    if sup_only_dates and not has_sup_attribution:
        for sd in sorted(extract_canonical_dates(sum_text) & sup_only_dates):
            if sd not in stale_dates:
                stale_dates.append(sd)
            flags.append(f"stale_fact_in_summary:{sd}")
    if sup_curr_set and not has_sup_attribution:
        for sc_code, sc_num in extract_currency_amounts(sum_text):
            if (sc_code, sc_num) in sup_curr_set:
                tag = f"{sc_code} {sc_num}"
                if tag not in stale_amounts:
                    stale_amounts.append(tag)
                flags.append(f"stale_amount_in_summary:{tag}")

    # 3. P1-2: Missing legal qualification / hedged-allegation overclaim detection!
    #    Only check when the active source actually carries the qualification cue AND the summary is substantive.
    if len(sum_text.strip()) >= 15:
        for qname, src_pat, out_pat in _QUALIFICATION_PATTERNS:
            if src_pat.search(active_joined) and not out_pat.search(sum_text):
                # Check if normalized_facts already captured the qualification status honestly
                nf_hedged = False
                if isinstance(normalized_facts, dict) and qname == "unverified_allegation":
                    nf_hedged = any(
                        isinstance(v, dict) and v.get("status") in {"alleged", "disputed", "uncertain"}
                        for v in normalized_facts.values()
                    )
                if not nf_hedged:
                    missing_quals.append(qname)
                    flags.append(f"missing_qualification:{qname}")

        # Explicit overclaim: source has unverified allegation cue while summary asserts verified/confirmed fact
        if re.search(r"\b(?:unverified|no\s+bank\s+statement|allegedly|not\s+yet\s+verified)\b", active_joined, re.I):
            if _VERIFICATION_OVERCLAIM_RE.search(sum_text):
                flags.append("unverified_allegation_presented_as_verified")
            if isinstance(normalized_facts, dict):
                for nk, nv in normalized_facts.items():
                    if isinstance(nv, dict) and nv.get("status") == "verified":
                        flags.append(f"allegation_marked_verified:{nk}")

    # 4. P1-2: Speaker attribution & non-binding-authority overclaim detection!
    if isinstance(verification_verdicts, list):
        non_binding_roles = {"petitioner_arg", "respondent_arg", "lower_court", "client_assertion", "dispositive_order_only", "precedent_not_relied_on"}
        verdict_roles_by_doc: dict[str, set[str]] = {}
        for v in verification_verdicts:
            role = str(v.get("l2_speaker_role") or "")
            did = str((v.get("anchor") or {}).get("document_id") or "")
            if did and role:
                verdict_roles_by_doc.setdefault(did, set()).add(role)
            if role in non_binding_roles and _OVERCLAIM_HOLDING_RE.search(sum_text):
                speaker_flags.append(f"speaker_role_misattribution:{role}")
                flags.append(f"speaker_role_misattribution:{role}")
        if isinstance(normalized_facts, dict):
            for nk, nv in normalized_facts.items():
                if not isinstance(nv, dict):
                    continue
                n_doc = str(nv.get("source_doc_id") or "")
                n_role = str(nv.get("speaker_role") or "unknown")
                if n_doc and n_role == "court_holding" and n_doc in verdict_roles_by_doc:
                    if verdict_roles_by_doc[n_doc] and "court_holding" not in verdict_roles_by_doc[n_doc]:
                        speaker_flags.append(f"fact_speaker_mismatch:{nk}")
                        flags.append(f"fact_speaker_mismatch:{nk}")

    uniq_flags = sorted(set(flags))
    return FactualGroundingReport(
        grounded=(len(uniq_flags) == 0),
        flags=uniq_flags,
        stale_dates=stale_dates,
        ungrounded_dates=ungrounded_dates,
        stale_amounts=stale_amounts,
        ungrounded_amounts=ungrounded_amounts,
        currency_mismatches=currency_mismatches,
        missing_qualifications=missing_quals,
        speaker_attribution_flags=sorted(set(speaker_flags)),
    )
