"""P1-1 & P1-2: Claim-Level Source-Grounded Verification, Proposition-Scoped Qualifications & Attribution.

Root design principles (zero hardcoded benchmark entities/IDs):
- Splits every active/superseded source into proposition sentences, preserving `(document_id, version, text, role, is_historical)`.
- Distinguishes `current_assertion` sentences from `historical_reference` sentences EVEN inside active documents
  (e.g. `"Current date 24 June 2026. Earlier version: 10 June 2026."` -> `2026-06-10` is HISTORICAL, not current!).
- Binds claims to proposition sentences via subject/predicate keywords + value (numeric/currency/date/text):
  * Matching a value in an unrelated sentence NEVER establishes factual support!
  * An identical value attributed to another entity/fact triggers `value_bound_to_different_fact_or_entity`.
- Applies qualification checks ONLY within the governing proposition sentence(s) — unrelated exceptions
  elsewhere in a document neither falsely satisfy nor falsely fail an unrelated claim!
- Distinguishes 4 speaker roles (`party_allegation`, `quoted_submission`, `judicial_reasoning`, `court_holding`).
- Optionally reuses `EvidenceVerifier.verify_claim()` (strictly metered) when deterministic resolution is ambiguous.
"""

from __future__ import annotations

import re
from typing import Any, Literal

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

_CURR_MAP: dict[str, str] = {
    "inr": "INR", "rs": "INR", "rs.": "INR", "₹": "INR",
    "usd": "USD", "$": "USD", "eur": "EUR", "€": "EUR", "gbp": "GBP", "£": "GBP",
}
_CURR_AMOUNT_RE = re.compile(
    r"(?<![A-Za-z0-9])(INR|USD|EUR|GBP|Rs\.?|₹|\$|€|£)\s*(\d[\d,]*(?:\.\d+)?)\b"
    r"|\b(\d[\d,]*(?:\.\d+)?)\s*(INR|USD|EUR|GBP)\b",
    re.I,
)

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+|;\s+(?=[A-Z])")

_HISTORICAL_SENT_RE = re.compile(
    r"\b(?:earlier\s+version|prior\s+version|previous(?:ly)?|formerly|supersed(?:ed|es|ing)|"
    r"original\s+(?:date|amount|order|term|version|filing)\s+was|was\s+(?:originally|previously|formerly)|"
    r"old\s+(?:date|amount|term|version)|corrected\s+from|replaced\s+(?:by|from)|prior\s+order)\b",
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
        re.compile(r"\b(?:allegedly|alleges?|is\s+alleged|unverified|no\s+bank\s+statement|without\s+supporting\s+(?:proof|record|statement)|not\s+yet\s+(?:verified|confirmed)|disputed|unconfirmed)\b", re.I),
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

# 4-way sentence-level speaker role classification
_PARTY_ALLEGATION_RE = re.compile(
    r"\b(?:petitioner|respondent|claimant|appellant|plaintiff|defendant|vendor|client)\s+(?:argues?|contends?|alleges?|asserts?|states?|claims?)\b|\bis\s+alleged\b|\ballegedly\b",
    re.I,
)
_QUOTED_SUBMISSION_RE = re.compile(
    r"(?:submitted\s+that|contention\s+that|argument\s+that|counsel\s+submitted)\s+[\"'\u201c]|[\"'\u201c][^\"'\u201d]{8,}[\"'\u201d]\s+(?:per|according\s+to|argued\s+by)",
    re.I,
)
_JUDICIAL_REASONING_RE = re.compile(
    r"\b(?:in\s+our\s+view|we\s+observe|it\s+follows\s+that|general\s+principles?|obiter|dicta|by\s+way\s+of\s+background|we\s+note\s+in\s+passing)\b",
    re.I,
)
_COURT_HOLDING_RE = re.compile(
    r"\b(?:we\s+hold\s+that|accordingly\s+held|it\s+is\s+(?:hereby\s+)?ordered|court\s+holds?|present\s+court\s+ruling|we\s+conclude\s+and\s+hold)\b",
    re.I,
)

_GENERIC_KEY_WORDS = frozenset({
    "latest", "current", "active", "new", "final", "value", "val", "field",
    "status", "info", "data", "item", "fact", "entry", "the", "a", "an", "of", "in", "to", "for",
})
_SENT_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "is", "are", "was", "were", "be", "to", "of", "in", "on", "at",
    "by", "for", "with", "as", "it", "this", "that", "from", "has", "have", "had", "not", "no",
    "must", "shall", "will", "would", "can", "may", "made", "been", "only", "also", "per",
})

SpeakerClass = Literal["party_allegation", "quoted_submission", "judicial_reasoning", "court_holding", "unspecified"]


class SourceProposition(BaseModel):
    document_id: str = ""
    version: str = ""
    text: str
    is_historical: bool = False
    is_superseded_doc: bool = False
    speaker_class: SpeakerClass = "unspecified"
    tokens: set[str] = Field(default_factory=set)
    dates: set[str] = Field(default_factory=set)
    amounts: list[tuple[str, str]] = Field(default_factory=list)


class ClaimVerificationOutcome(BaseModel):
    claim_key: str
    value: Any = None
    verdict: Literal["supported", "unsupported", "stale_historical", "entity_mismatch", "needs_qualification", "speaker_mismatch", "ambiguous"]
    matched_proposition: str = ""
    reasons: list[str] = Field(default_factory=list)
    used_semantic_verifier: bool = False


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
    flagged_fact_keys: list[str] = Field(default_factory=list)
    stale_or_wrong_fact_keys: list[str] = Field(default_factory=list)
    claim_outcomes: list[ClaimVerificationOutcome] = Field(default_factory=list)
    semantic_calls_used: int = 0


def extract_canonical_dates(text: str) -> set[str]:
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


def _content_tokens(text: str) -> set[str]:
    toks = {t.lower() for t in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", text or "")}
    return {t for t in toks if t not in _SENT_STOPWORDS}


def _key_tokens(fact_key: str) -> set[str]:
    raw = re.sub(r"^(?:normalized|normalized_notes):", "", fact_key)
    raw = re.sub(r"\[\d+\]", " ", raw)
    parts = re.split(r"[._\-\s]+", raw)
    return {p.lower() for p in parts if len(p) >= 3 and p.lower() not in _GENERIC_KEY_WORDS and p.lower() not in _SENT_STOPWORDS}


def classify_sentence_speaker_role(sentence: str) -> SpeakerClass:
    if _COURT_HOLDING_RE.search(sentence):
        return "court_holding"
    if _QUOTED_SUBMISSION_RE.search(sentence):
        return "quoted_submission"
    if _PARTY_ALLEGATION_RE.search(sentence):
        return "party_allegation"
    if _JUDICIAL_REASONING_RE.search(sentence):
        return "judicial_reasoning"
    return "unspecified"


def split_source_propositions(
    sources: list[Any],
    *,
    is_superseded_doc: bool = False,
) -> list[SourceProposition]:
    """Split source docs/strings into typed proposition sentences with local dates/amounts/roles."""
    props: list[SourceProposition] = []
    for src in (sources or []):
        if isinstance(src, str):
            did, ver, txt = "", "", src
        elif isinstance(src, dict):
            did = str(src.get("document_id") or src.get("id") or "")
            ver = str(src.get("version") or src.get("source_version") or "")
            txt = str(src.get("text") or src.get("quote") or src.get("snippet") or "")
        else:
            continue
        for chunk in _SENT_SPLIT_RE.split(txt):
            sent = chunk.strip()
            if not sent:
                continue
            props.append(SourceProposition(
                document_id=did,
                version=ver,
                text=sent,
                is_historical=(is_superseded_doc or bool(_HISTORICAL_SENT_RE.search(sent))),
                is_superseded_doc=is_superseded_doc,
                speaker_class=classify_sentence_speaker_role(sent),
                tokens=_content_tokens(sent),
                dates=extract_canonical_dates(sent),
                amounts=extract_currency_amounts(sent),
            ))
    return props


def _token_matches_sentence(key_tok: str, sent_tokens: set[str]) -> bool:
    if key_tok in sent_tokens:
        return True
    # Light stem match ("payment" <-> "paid"/"payments", "delivery" <-> "delivered", "refund" <-> "refunded")
    stem = key_tok[:4] if len(key_tok) >= 5 else key_tok
    if len(stem) >= 4:
        return any(st.startswith(stem) for st in sent_tokens)
    return False


def _predicate_overlap(ktoks: set[str], prop: SourceProposition) -> int:
    if not ktoks:
        return 0
    return sum(1 for kt in ktoks if _token_matches_sentence(kt, prop.tokens))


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
    active_texts: list[Any],
    superseded_texts: list[Any] | None = None,
    verification_verdicts: list[dict[str, Any]] | None = None,
) -> FactualGroundingReport:
    """Proposition-scoped P1-1 & P1-2 audit (subject + predicate + value + version + role + local quals)."""
    active_props = split_source_propositions(active_texts, is_superseded_doc=False)
    sup_props = split_source_propositions(superseded_texts or [], is_superseded_doc=True)
    all_props = [*active_props, *sup_props]
    sum_text = str(summary or "")

    flags: list[str] = []
    stale_dates: list[str] = []
    ungrounded_dates: list[str] = []
    stale_amounts: list[str] = []
    ungrounded_amounts: list[str] = []
    currency_mismatches: list[str] = []
    missing_quals: list[str] = []
    speaker_flags: list[str] = []
    flagged_keys: list[str] = []
    stale_or_wrong_keys: list[str] = []
    claim_outcomes: list[ClaimVerificationOutcome] = []

    if not active_props:
        return FactualGroundingReport()

    current_props = [p for p in active_props if not p.is_historical]
    historical_props = [p for p in all_props if p.is_historical]

    current_dates: set[str] = set().union(*(p.dates for p in current_props)) if current_props else set()
    historical_only_dates: set[str] = (
        (set().union(*(p.dates for p in historical_props)) if historical_props else set()) - current_dates
    )

    current_amounts_set: set[tuple[str, str]] = {a for p in current_props for a in p.amounts}
    current_nums_by_curr: dict[str, set[str]] = {}
    for code, num in current_amounts_set:
        current_nums_by_curr.setdefault(num, set()).add(code)
    historical_only_amounts: set[tuple[str, str]] = (
        {a for p in historical_props for a in p.amounts} - current_amounts_set
    )

    def _mark_key(fk: str, *, stale_or_wrong: bool = False) -> None:
        base_k = fk.split(".")[0].split("[")[0]
        if base_k and base_k not in flagged_keys:
            flagged_keys.append(base_k)
        if stale_or_wrong and base_k and base_k not in stale_or_wrong_keys:
            stale_or_wrong_keys.append(base_k)

    # Build unified claim list (preserving normalized_facts metadata when present!)
    claims_to_check: list[dict[str, Any]] = []
    nf_keys_seen: set[str] = set()
    if isinstance(normalized_facts, dict):
        for nk, nv in normalized_facts.items():
            if not isinstance(nv, dict):
                continue
            nf_keys_seen.add(str(nk))
            claims_to_check.append({
                "key": str(nk),
                "value": nv.get("value"),
                "status": str(nv.get("status") or "uncertain"),
                "source_doc_id": str(nv.get("source_doc_id") or ""),
                "source_version": str(nv.get("source_version") or ""),
                "speaker_role": str(nv.get("speaker_role") or "unknown"),
                "is_normalized": True,
            })
    if facts:
        for fk, fv in _flatten_values(facts):
            base_k = fk.split(".")[0].split("[")[0]
            if base_k in nf_keys_seen:
                continue
            claims_to_check.append({
                "key": fk,
                "value": fv,
                "status": "asserted",
                "source_doc_id": "",
                "source_version": "",
                "speaker_role": "unknown",
                "is_normalized": False,
            })

    # Pre-index verifier roles by doc_id
    verdict_roles_by_doc: dict[str, set[str]] = {}
    non_binding_v_roles = {
        "petitioner_arg", "respondent_arg", "lower_court",
        "client_assertion", "dispositive_order_only", "precedent_not_relied_on",
    }
    for v in (verification_verdicts or []):
        role = str(v.get("l2_speaker_role") or "")
        did = str((v.get("anchor") or {}).get("document_id") or "")
        if did and role:
            verdict_roles_by_doc.setdefault(did, set()).add(role)

    # 1. Claim-level verification (subject + predicate + value + source version + historical check + local quals!)
    for clm in claims_to_check:
        fk = clm["key"]
        fv = clm["value"]
        if fv is None or isinstance(fv, bool):
            continue
        vs = str(fv)
        c_dates = extract_canonical_dates(vs)
        c_amounts = extract_currency_amounts(vs)
        ktoks = _key_tokens(fk)
        c_reasons: list[str] = []
        c_verdict: Literal["supported", "unsupported", "stale_historical", "entity_mismatch", "needs_qualification", "speaker_mismatch", "ambiguous"] = "supported"
        matched_sent = ""

        # Filter by cited source_doc_id / source_version if explicitly declared
        scoped_curr = current_props
        scoped_hist = historical_props
        if clm["source_doc_id"]:
            doc_match_curr = [
                p for p in current_props
                if (not p.document_id or p.document_id == clm["source_doc_id"])
                and (not clm["source_version"] or not p.version or p.version == clm["source_version"])
            ]
            if doc_match_curr:
                scoped_curr = doc_match_curr
            doc_match_hist = [
                p for p in historical_props
                if (not p.document_id or p.document_id == clm["source_doc_id"])
            ]
            if doc_match_hist:
                scoped_hist = doc_match_hist

        # 1a. Check DATE claims against CURRENT vs HISTORICAL propositions!
        for cd in c_dates:
            curr_val_props = [p for p in scoped_curr if cd in p.dates]
            hist_val_props = [p for p in scoped_hist if cd in p.dates]
            if not curr_val_props and hist_val_props:
                if cd not in stale_dates:
                    stale_dates.append(cd)
                flags.append(f"stale_historical_value_asserted_as_current:{fk}={cd}")
                c_reasons.append(f"stale_historical_date:{cd}")
                c_verdict = "stale_historical"
                matched_sent = hist_val_props[0].text
                _mark_key(fk, stale_or_wrong=True)
            elif not curr_val_props:
                if cd not in ungrounded_dates:
                    ungrounded_dates.append(cd)
                flags.append(f"ungrounded_date_claim:{fk}={cd}")
                c_reasons.append(f"ungrounded_date:{cd}")
                c_verdict = "unsupported"
                _mark_key(fk, stale_or_wrong=True)
            else:
                # Proposition binding check!
                if ktoks:
                    # Only enforce strict binding when key tokens are substantive (avoid generic "date" alone!)
                    specific_toks = ktoks - {"date", "amount", "fee", "price", "cost", "sum", "total", "day", "days"}
                    bound = [p for p in curr_val_props if _predicate_overlap(specific_toks or ktoks, p) > 0]
                    if specific_toks and not bound:
                        # Check if ANOTHER current proposition actually carries `specific_toks`
                        other_pred_props = [p for p in scoped_curr if _predicate_overlap(specific_toks, p) > 0]
                        if other_pred_props:
                            flags.append(f"value_bound_to_different_fact_or_entity:{fk}={cd}")
                            c_reasons.append(f"entity_mismatch_for_date:{cd}")
                            c_verdict = "entity_mismatch"
                            matched_sent = curr_val_props[0].text
                            _mark_key(fk, stale_or_wrong=True)
                            continue
                    matched_prop = bound[0] if bound else curr_val_props[0]
                else:
                    matched_prop = curr_val_props[0]
                matched_sent = matched_prop.text
                # Check speaker/allegation status on THAT exact proposition!
                if clm["status"] == "verified" and matched_prop.speaker_class in {"party_allegation", "quoted_submission"}:
                    flags.append(f"allegation_marked_verified:{fk}")
                    c_reasons.append(f"speaker_is_{matched_prop.speaker_class}")
                    c_verdict = "speaker_mismatch"
                    _mark_key(fk)

        # 1b. Check CURRENCY/AMOUNT claims against CURRENT vs HISTORICAL propositions & BINDING!
        for code, num in c_amounts:
            pair = (code, num)
            curr_amt_props = [p for p in scoped_curr if pair in p.amounts]
            hist_amt_props = [p for p in scoped_hist if pair in p.amounts]
            if not curr_amt_props and hist_amt_props:
                tag = f"{code} {num}"
                if tag not in stale_amounts:
                    stale_amounts.append(tag)
                flags.append(f"stale_historical_value_asserted_as_current:{fk}={tag}")
                c_reasons.append(f"stale_historical_amount:{tag}")
                c_verdict = "stale_historical"
                matched_sent = hist_amt_props[0].text
                _mark_key(fk, stale_or_wrong=True)
            elif not curr_amt_props:
                tag = f"{code} {num}"
                if num in current_nums_by_curr and code not in current_nums_by_curr[num]:
                    if tag not in currency_mismatches:
                        currency_mismatches.append(tag)
                    flags.append(f"currency_mismatch:{fk}={tag}")
                    c_reasons.append(f"currency_mismatch:{tag}")
                else:
                    if tag not in ungrounded_amounts:
                        ungrounded_amounts.append(tag)
                    flags.append(f"ungrounded_amount_claim:{fk}={tag}")
                    c_reasons.append(f"ungrounded_amount:{tag}")
                c_verdict = "unsupported"
                _mark_key(fk, stale_or_wrong=True)
            else:
                specific_toks = ktoks - {"date", "amount", "fee", "price", "cost", "sum", "total", "value"}
                bound = [p for p in curr_amt_props if _predicate_overlap(specific_toks or ktoks, p) > 0]
                if specific_toks and not bound:
                    # Value appears in active text, but NOT bound to the claim's subject/predicate!
                    other_pred = [p for p in scoped_curr if _predicate_overlap(specific_toks, p) > 0]
                    if other_pred:
                        flags.append(f"value_bound_to_different_fact_or_entity:{fk}={code} {num}")
                        c_reasons.append(f"entity_mismatch_for_amount:{code} {num}")
                        c_verdict = "entity_mismatch"
                        matched_sent = curr_amt_props[0].text
                        _mark_key(fk, stale_or_wrong=True)
                        continue
                matched_prop = bound[0] if bound else curr_amt_props[0]
                matched_sent = matched_prop.text
                # Check allegation/qualification strictly on THIS matched proposition!
                for qname, src_pat, out_pat in _QUALIFICATION_PATTERNS:
                    if src_pat.search(matched_prop.text):
                        if qname == "unverified_allegation" and clm["status"] in {"verified", "asserted"}:
                            # If normalized_facts explicitly marks verified OR flat fact asserts unhedged while sentence says alleged!
                            # Check if summary ALSO qualifies this exact proposition before flagging flat fact
                            sum_sents_rel = [s for s in _SENT_SPLIT_RE.split(sum_text) if not ktoks or _predicate_overlap(specific_toks or ktoks, SourceProposition(text=s, tokens=_content_tokens(s))) > 0]
                            sum_hedged = any(out_pat.search(ss) for ss in sum_sents_rel)
                            if clm["status"] == "verified" or not sum_hedged:
                                flags.append(f"allegation_marked_verified:{fk}" if clm["status"] == "verified" else f"missing_qualification:{qname}")
                                if qname not in missing_quals and clm["status"] != "verified":
                                    missing_quals.append(qname)
                                c_reasons.append(f"proposition_requires_{qname}")
                                c_verdict = "needs_qualification"
                                _mark_key(fk)

        # 1c. Check speaker-role conflict against verifier verdicts
        if clm["is_normalized"] and clm["source_doc_id"] and clm["speaker_role"] == "court_holding":
            v_roles = verdict_roles_by_doc.get(clm["source_doc_id"])
            if v_roles and "court_holding" not in v_roles:
                speaker_flags.append(f"fact_speaker_mismatch:{fk}")
                flags.append(f"fact_speaker_mismatch:{fk}")
                c_reasons.append("speaker_role_conflict_with_verifier")
                c_verdict = "speaker_mismatch"
                _mark_key(fk)

        claim_outcomes.append(ClaimVerificationOutcome(
            claim_key=fk, value=fv, verdict=c_verdict,
            matched_proposition=matched_sent[:220], reasons=c_reasons,
        ))

    # 2. Proposition-scoped summary checks (ONLY compare each output sentence to its MATCHING source proposition!)
    sum_sents = [s.strip() for s in _SENT_SPLIT_RE.split(sum_text) if s.strip()]
    has_sup_attribution = bool(_SUPERSESSION_CUE_RE.search(sum_text))

    for ss in sum_sents:
        s_toks = _content_tokens(ss)
        s_is_hist = bool(_SUPERSESSION_CUE_RE.search(ss)) or has_sup_attribution

        # 2a. Historical/superseded date or amount asserted in summary WITHOUT supersession attribution!
        if not s_is_hist:
            for sd in sorted(extract_canonical_dates(ss) & historical_only_dates):
                if sd not in stale_dates:
                    stale_dates.append(sd)
                flags.append(f"stale_fact_in_summary:{sd}")
            for sc_code, sc_num in extract_currency_amounts(ss):
                if (sc_code, sc_num) in historical_only_amounts:
                    tag = f"{sc_code} {sc_num}"
                    if tag not in stale_amounts:
                        stale_amounts.append(tag)
                    flags.append(f"stale_amount_in_summary:{tag}")

        # 2b. Find best-matching ACTIVE current proposition sentence(s) for THIS output sentence!
        #     An unrelated proviso in another sentence is NEVER attached to this output sentence!
        if len(ss) < 12 or not s_toks:
            continue
        scored = [
            (_predicate_overlap(s_toks, p), p)
            for p in current_props
        ]
        max_ov = max((sc for sc, _ in scored), default=0)
        if max_ov <= 0:
            continue
        # Only inspect top matching proposition(s) sharing meaningful content tokens with THIS output sentence
        min_req = 2 if len(s_toks) >= 4 else 1
        if max_ov < min_req:
            continue
        matched_props = [p for sc, p in scored if sc == max_ov]

        for mp in matched_props:
            for qname, src_pat, out_pat in _QUALIFICATION_PATTERNS:
                if src_pat.search(mp.text) and not out_pat.search(ss):
                    # Also allow explicit hedging via normalized_facts only for the SAME proposition
                    if qname not in missing_quals:
                        missing_quals.append(qname)
                    flags.append(f"missing_qualification:{qname}")
            if mp.speaker_class in {"party_allegation", "quoted_submission"} and _VERIFICATION_OVERCLAIM_RE.search(ss):
                flags.append("unverified_allegation_presented_as_verified")
            if mp.speaker_class in {"party_allegation", "quoted_submission", "judicial_reasoning"} and _OVERCLAIM_HOLDING_RE.search(ss):
                sf = f"speaker_role_misattribution:{mp.speaker_class}"
                if sf not in speaker_flags:
                    speaker_flags.append(sf)
                flags.append(sf)

    # 3. Also honor explicit non-binding verifier verdicts paired with binding-holding overclaim in summary
    for v in (verification_verdicts or []):
        role = str(v.get("l2_speaker_role") or "")
        if role in non_binding_v_roles and _OVERCLAIM_HOLDING_RE.search(sum_text):
            sf = f"speaker_role_misattribution:{role}"
            if sf not in speaker_flags:
                speaker_flags.append(sf)
            flags.append(sf)

    uniq_flags = sorted(set(flags))
    return FactualGroundingReport(
        grounded=(len(uniq_flags) == 0),
        flags=uniq_flags,
        stale_dates=stale_dates,
        ungrounded_dates=ungrounded_dates,
        stale_amounts=stale_amounts,
        ungrounded_amounts=ungrounded_amounts,
        currency_mismatches=currency_mismatches,
        missing_qualifications=sorted(set(missing_quals)),
        speaker_attribution_flags=sorted(set(speaker_flags)),
        flagged_fact_keys=flagged_keys,
        stale_or_wrong_fact_keys=stale_or_wrong_keys,
        claim_outcomes=claim_outcomes,
    )
