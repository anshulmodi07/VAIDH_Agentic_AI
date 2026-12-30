"""P1-1 & P1-2: Claim-Level Grounding, Event/Speaker Binding & Grounded Summary Sanitization.

Zero hardcoded benchmark IDs or entities. Reuses `SourceProposition` sentence splitting:
- Distinguishes `current_assertion` vs `historical_reference` EVEN inside active documents.
- Binds claims via subject + predicate + EVENT discriminator + value + source version + speaker.
  (Same-entity separate-event cases like `Order A` vs `Order B` / `tranche 1` vs `tranche 2`
   never cross-contaminate caveats or speaker roles!)
- Applies allegation vs confirmed-fact checks consistently to BOTH `normalized_facts` AND flat `facts`.
- Provides `sanitize_summary_against_grounding(...)` so unsupported/stale/overclaimed prose sentences
  are actually removed or replaced with a grounded partial answer before returning to the user!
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

_SENT_SPLIT_RE = re.compile(
    r"(?<=[.!?])\s+|\n\s*\n+|;\s+(?=[A-Z])|"
    r";\s+(?=(?i:supersedes?|superseded|replaces?|replaced|amends?|amended|"
    r"formerly|previously|prior\s+(?:date|amount|order|version)|old\s+(?:date|amount|order|version)|"
    r"corrected\s+from|corrects?\b|revised\s+from|revoked?|cancels?|cancelled)\b)"
)
_SOFT_NL_BREAK_RE = re.compile(r"(?<![.!?:\n])\n(?!\s*(?:$|\n|[-*•]|\[\w+\]|[A-Z]?\d+[.)]\s|#{1,4}\s))")


def _unwrap_soft_linebreaks(text: str) -> str:
    """Join PDF soft-wrapped lines inside sentences without merging paragraphs or numbered items."""
    return _SOFT_NL_BREAK_RE.sub(" ", text or "")

_HISTORICAL_SENT_RE = re.compile(
    r"\b(?:earlier\s+version|prior\s+version|previous(?:ly)?|formerly|supersed(?:ed|es|ing)|"
    r"original\s+(?:date|amount|order|term|version|filing)\s+was|was\s+(?:originally|previously|formerly)|"
    r"old\s+(?:date|amount|term|version)|corrected\s+from|corrects?\b[^.]{0,80}\bfrom\b|"
    r"revised\b[^.]{0,80}\bfrom\b|replaced\s+(?:by|from)|"
    r"replaces?\s+(?:the\s+)?(?:prior|old|previous|earlier|\d{4}-\d{2}-\d{2})|prior\s+order)\b",
    re.I,
)

# Event/transaction discriminators (prevents binding Order B's caveat/speaker to Order A!)
_EVENT_LABEL_RE = re.compile(
    r"\b(?:order|invoice|tranche|phase|shipment|installment|batch|event|transaction|claim|notice|hearing|count)\s*[#:\-_]?\s*([A-Z0-9][A-Z0-9\-]*)\b",
    re.I,
)
_ORDINAL_DISCRIM_RE = re.compile(r"\b(first|second|third|fourth|initial|subsequent|final)\b", re.I)
_EVENT_KEY_LABEL_RE = re.compile(
    r"(?:order|invoice|tranche|phase|shipment|installment|batch|event|transaction|claim|notice|hearing|count)[_\-]?([a-z0-9]+)(?![a-z0-9])",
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
        re.compile(r"\b(?:alleged(?:ly)?|alleges?|unverified|no\s+bank\s+statement|without\s+supporting\s+(?:proof|record|statement)|not\s+yet\s+(?:verified|confirmed)|disputed|unconfirmed)\b", re.I),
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

_PARTY_ALLEGATION_RE = re.compile(
    r"\b(?:petitioner|respondent|claimant|appellant|plaintiff|defendant|vendor|client|party)\s+(?:argues?|contends?|alleges?|asserts?|states?|claims?|says?|said|submits?|urges?|maintains?|pleads?|reports?)\b"
    r"|\b(?:petitioner|respondent|claimant|appellant|plaintiff|defendant|vendor|client)'s\s+(?:assertions?|allegations?|claims?|submissions?|contentions?|version)\b"
    r"|\bis\s+alleged\b|\ballegedly\b",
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
    context_tokens: set[str] = Field(default_factory=set)
    event_ids: set[str] = Field(default_factory=set)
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
    removed_fact_values: list[str] = Field(default_factory=list)
    claim_outcomes: list[ClaimVerificationOutcome] = Field(default_factory=list)
    summary_adjusted: bool = False
    removed_summary_sentences_count: int = 0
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


_EVENT_STOP_LABELS = frozenset({
    "the", "an", "and", "or", "is", "are", "was", "were", "for", "of", "in", "to", "by", "on", "at",
    "date", "dated", "made", "paid", "refund", "payment", "due", "amount", "fee", "moved", "text",
    "summary", "status", "be", "has", "have", "had", "not", "no", "must", "shall", "will",
})


def extract_event_discriminators(text: str) -> set[str]:
    """Extract normalized event/transaction discriminators (e.g. `order:a`, `tranche:2`, `ord:first`)."""
    out: set[str] = set()
    s = text or ""
    for m in _EVENT_LABEL_RE.finditer(s):
        noun = m.group(0).split()[0].lower().rstrip("#:-_")
        noun = re.split(r"[#:\-_]", noun)[0]
        label = m.group(1).lower()
        if label not in _EVENT_STOP_LABELS:
            out.add(f"{noun}:{label}")
    for m in _EVENT_KEY_LABEL_RE.finditer(s):
        full = m.group(0).lower()
        noun = re.match(r"^[a-z]+", full).group(0)  # type: ignore[union-attr]
        label = m.group(1).lower()
        if label not in _EVENT_STOP_LABELS:
            out.add(f"{noun}:{label}")
    for m in _ORDINAL_DISCRIM_RE.finditer(s):
        out.add(f"ord:{m.group(1).lower()}")
    return out


def _events_conflict(claim_events: set[str], prop_events: set[str]) -> bool:
    """Return True if both specify a discriminator from the SAME noun family with DIFFERENT values."""
    if not claim_events or not prop_events:
        return False
    c_by_fam: dict[str, set[str]] = {}
    p_by_fam: dict[str, set[str]] = {}
    for e in claim_events:
        fam, val = e.split(":", 1)
        c_by_fam.setdefault(fam, set()).add(val)
    for e in prop_events:
        fam, val = e.split(":", 1)
        p_by_fam.setdefault(fam, set()).add(val)
    for fam in set(c_by_fam) & set(p_by_fam):
        if not (c_by_fam[fam] & p_by_fam[fam]):
            return True
    return False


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
        # Same-document anaphoric subject/predicate chain (strictly reset per doc+version!).
        # Chaining clears immediately on ANY non-anaphoric sentence (prevents cross-entity bleed!),
        # and never crosses documents, versions, historical boundaries, or conflicting event IDs.
        prev_tokens: set[str] = set()
        prev_ctx_tokens: set[str] = set()
        prev_events: set[str] = set()
        prev_speaker: SpeakerClass = "unspecified"
        prev_is_hist: bool | None = None
        for chunk in _SENT_SPLIT_RE.split(_unwrap_soft_linebreaks(txt)):
            sent = chunk.strip()
            if not sent:
                continue
            toks = _content_tokens(sent)
            ev_ids = extract_event_discriminators(sent)
            is_hist = is_superseded_doc or bool(_HISTORICAL_SENT_RE.search(sent))
            own_speaker = classify_sentence_speaker_role(sent)
            ctx_toks: set[str] = set()
            eff_speaker: SpeakerClass = own_speaker
            is_anaphoric = bool(_ANAPHORA_LEAD_RE.search(sent))
            if is_anaphoric and not is_hist and prev_is_hist is False:
                if not _events_conflict(ev_ids, prev_events):
                    ctx_toks = set(prev_tokens) | set(prev_ctx_tokens)
                    if own_speaker == "unspecified" and prev_speaker in {"party_allegation", "quoted_submission"}:
                        eff_speaker = prev_speaker
            props.append(SourceProposition(
                document_id=did,
                version=ver,
                text=sent,
                is_historical=is_hist,
                is_superseded_doc=is_superseded_doc,
                speaker_class=eff_speaker,
                tokens=toks,
                context_tokens=ctx_toks,
                event_ids=ev_ids,
                dates=extract_canonical_dates(sent),
                amounts=extract_currency_amounts(sent),
            ))
            if not is_hist and toks:
                if is_anaphoric and ctx_toks:
                    prev_ctx_tokens = ctx_toks
                    prev_speaker = eff_speaker
                else:
                    # Fresh non-anaphoric sentence resets the inherited chain so Entity B never inherits Entity A!
                    prev_ctx_tokens = set()
                    prev_speaker = own_speaker
                prev_tokens = toks
                prev_events = ev_ids
                prev_is_hist = is_hist
            elif is_hist:
                prev_is_hist = True
                prev_tokens = set()
                prev_ctx_tokens = set()
                prev_events = set()
                prev_speaker = "unspecified"
    return props


def _token_matches_sentence(key_tok: str, sent_tokens: set[str]) -> bool:
    kt = key_tok.lower()
    if kt in sent_tokens:
        return True
    fam_id = _MORPH_INDEX.get(kt)
    if fam_id is not None:
        if any(_MORPH_INDEX.get(st) == fam_id for st in sent_tokens):
            return True
    stem = kt[:4] if len(kt) >= 5 else kt
    if len(stem) >= 4:
        return any(st.startswith(stem) for st in sent_tokens)
    return False


def _predicate_overlap(ktoks: set[str], prop: SourceProposition, *, include_context: bool = False) -> int:
    if not ktoks:
        return 0
    pool = (prop.tokens | prop.context_tokens) if (include_context and prop.context_tokens) else prop.tokens
    return sum(1 for kt in ktoks if _token_matches_sentence(kt, pool))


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


_ANAPHORA_LEAD_RE = re.compile(
    r"^\s*(?:it|they|this|that|these|those|he|she|said|such|the\s+(?:same|said|above)|"
    r"the\s+(?:respondent|petitioner|claimant|appellant|plaintiff|defendant|vendor|supplier|client|company|party|notice|order|response|reply|letter|memo|document))\b",
    re.I,
)
_MORPH_FAMILIES: tuple[frozenset[str], ...] = (
    frozenset({"pay", "pays", "paid", "paying", "payment", "payments", "payable", "unpaid", "prepaid"}),
    frozenset({"claim", "claims", "claimed", "claiming", "claimant", "claimants"}),
    frozenset({"allege", "alleges", "alleged", "allegedly", "alleging", "allegation", "allegations"}),
    frozenset({"receive", "receives", "received", "receiving", "receipt", "receipts"}),
    frozenset({"file", "files", "filed", "filing", "filings"}),
    frozenset({"sign", "signs", "signed", "signing", "signature", "signatures"}),
    frozenset({"settle", "settles", "settled", "settling", "settlement", "settlements"}),
    frozenset({"terminate", "terminates", "terminated", "terminating", "termination"}),
    frozenset({"issue", "issues", "issued", "issuing", "issuance"}),
    frozenset({"notify", "notifies", "notified", "notifying", "notice", "notices"}),
    frozenset({"confirm", "confirms", "confirmed", "confirming", "confirmation"}),
    frozenset({"order", "orders", "ordered", "ordering"}),
    frozenset({"approve", "approves", "approved", "approving", "approval", "approvals"}),
    frozenset({"dispute", "disputes", "disputed", "disputing"}),
    frozenset({"deliver", "delivers", "delivered", "delivering", "delivery", "deliveries"}),
    frozenset({"transfer", "transfers", "transferred", "transferring", "transferable"}),
    frozenset({"amend", "amends", "amended", "amending", "amendment", "amendments"}),
    frozenset({"breach", "breaches", "breached", "breaching"}),
    frozenset({"refund", "refunds", "refunded", "refunding", "refundable"}),
    frozenset({"credit", "credits", "credited", "crediting"}),
    frozenset({"deduct", "deducts", "deducted", "deducting", "deduction", "deductions"}),
    frozenset({"compensate", "compensates", "compensated", "compensating", "compensation"}),
    frozenset({"reimburse", "reimburses", "reimbursed", "reimbursing", "reimbursement"}),
    frozenset({"indemnify", "indemnifies", "indemnified", "indemnifying", "indemnity"}),
    frozenset({"reject", "rejects", "rejected", "rejecting", "rejection"}),
    frozenset({"accept", "accepts", "accepted", "accepting", "acceptance"}),
    frozenset({"state", "states", "stated", "stating", "statement", "statements"}),
    frozenset({"respond", "responds", "responded", "responding", "response", "responses", "respondent"}),
    frozenset({"petition", "petitions", "petitioned", "petitioning", "petitioner"}),
)
_MORPH_INDEX: dict[str, int] = {
    word: idx for idx, fam in enumerate(_MORPH_FAMILIES) for word in fam
}


def _has_inline_hedge(val_str: str) -> bool:
    return bool(re.search(r"\b(?:alleged(?:ly)?|unverified|unconfirmed|disputed|uncertain|pending|claim(?:ed)?\s+only)\b", val_str, re.I))


def audit_output_grounding(
    *,
    summary: str,
    facts: dict[str, Any] | None = None,
    normalized_facts: dict[str, Any] | None = None,
    active_texts: list[Any],
    superseded_texts: list[Any] | None = None,
    verification_verdicts: list[dict[str, Any]] | None = None,
) -> FactualGroundingReport:
    """Proposition- & event-scoped P1-1 / P1-2 audit across BOTH flat `facts`, `normalized_facts`, and `summary`."""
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
    removed_vals: list[str] = []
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

    def _mark_key(fk: str, val: Any = None, *, stale_or_wrong: bool = False) -> None:
        base_k = fk.split(".")[0].split("[")[0]
        if base_k and base_k not in flagged_keys:
            flagged_keys.append(base_k)
        if stale_or_wrong and base_k and base_k not in stale_or_wrong_keys:
            stale_or_wrong_keys.append(base_k)
            if val is not None and str(val).strip():
                removed_vals.append(str(val).strip())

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

    def _select_matching_props(candidates: list[SourceProposition], ktoks: set[str], c_events: set[str]) -> tuple[list[SourceProposition], bool]:
        """Filter out event-conflicting propositions and prefer exact event + predicate matches."""
        non_conflicting = [p for p in candidates if not _events_conflict(c_events, p.event_ids)]
        if c_events:
            exact_ev = [p for p in non_conflicting if p.event_ids & c_events]
            if exact_ev:
                return exact_ev, False
        if not non_conflicting:
            return [], True  # every candidate conflicted on event discriminator!
        if ktoks:
            scored = [(_predicate_overlap(ktoks, p), p) for p in non_conflicting]
            best = max(sc for sc, _ in scored)
            if best > 0:
                return [p for sc, p in scored if sc == best], False
        return non_conflicting, False

    def _check_prop_allegation_and_speaker(clm: dict[str, Any], matched_prop: SourceProposition, vs: str, c_reasons: list[str]) -> str | None:
        """Apply allegation/qualification & speaker checks consistently to BOTH flat facts & normalized_facts!"""
        fk = clm["key"]
        status = clm["status"]
        # Already explicitly hedged? Pass!
        if status in {"alleged", "disputed", "uncertain"} or _has_inline_hedge(vs):
            return None
        # Check speaker class on THIS exact matched proposition
        if matched_prop.speaker_class in {"party_allegation", "quoted_submission"}:
            if status == "verified":
                flags.append(f"allegation_marked_verified:{fk}")
                c_reasons.append(f"speaker_is_{matched_prop.speaker_class}")
                _mark_key(fk, vs)
                return "speaker_mismatch"
            if status == "asserted":
                # Flat fact asserted WITHOUT hedging — must be flagged even if value matches predicate sentence!
                flags.append(f"allegation_unqualified_in_fact:{fk}")
                if "unverified_allegation" not in missing_quals:
                    missing_quals.append("unverified_allegation")
                c_reasons.append(f"flat_fact_omits_{matched_prop.speaker_class}")
                _mark_key(fk, vs)
                return "needs_qualification"
        # Check unverified-allegation cue on THIS exact matched proposition
        for qname, src_pat, _ in _QUALIFICATION_PATTERNS:
            if qname == "unverified_allegation" and src_pat.search(matched_prop.text):
                if status == "verified":
                    flags.append(f"allegation_marked_verified:{fk}")
                    c_reasons.append("proposition_is_unverified_allegation")
                    _mark_key(fk, vs)
                    return "needs_qualification"
                if status == "asserted":
                    flags.append(f"allegation_unqualified_in_fact:{fk}")
                    if "unverified_allegation" not in missing_quals:
                        missing_quals.append("unverified_allegation")
                    c_reasons.append("flat_fact_omits_unverified_allegation")
                    _mark_key(fk, vs)
                    return "needs_qualification"
        return None

    # 1. Claim-level verification (subject + predicate + event + value + source version + speaker!)
    for clm in claims_to_check:
        fk = clm["key"]
        fv = clm["value"]
        if fv is None or isinstance(fv, bool):
            continue
        vs = str(fv)
        c_dates = extract_canonical_dates(vs)
        c_amounts = extract_currency_amounts(vs)
        ktoks = _key_tokens(fk)
        c_events = extract_event_discriminators(f"{fk} {vs}")
        c_reasons: list[str] = []
        c_verdict: Literal["supported", "unsupported", "stale_historical", "entity_mismatch", "needs_qualification", "speaker_mismatch", "ambiguous"] = "supported"
        matched_sent = ""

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
            doc_match_hist = [p for p in historical_props if (not p.document_id or p.document_id == clm["source_doc_id"])]
            if doc_match_hist:
                scoped_hist = doc_match_hist

        # 1a. DATE claims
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
                _mark_key(fk, vs, stale_or_wrong=True)
            elif not curr_val_props:
                if cd not in ungrounded_dates:
                    ungrounded_dates.append(cd)
                flags.append(f"ungrounded_date_claim:{fk}={cd}")
                c_reasons.append(f"ungrounded_date:{cd}")
                c_verdict = "unsupported"
                _mark_key(fk, vs, stale_or_wrong=True)
            else:
                specific_toks = ktoks - {"date", "amount", "fee", "price", "cost", "sum", "total", "day", "days"}
                sel_props, all_ev_conflict = _select_matching_props(curr_val_props, specific_toks or ktoks, c_events)
                if all_ev_conflict:
                    flags.append(f"value_bound_to_different_event:{fk}={cd}")
                    c_reasons.append(f"event_mismatch_for_date:{cd}")
                    c_verdict = "entity_mismatch"
                    matched_sent = curr_val_props[0].text
                    _mark_key(fk, vs, stale_or_wrong=True)
                    continue
                if specific_toks:
                    # Generic entity-mismatch check: distinguish TRUE missing-predicate/entity mismatch
                    # from morphological paraphrases! If ANY specific key token appears in `scoped_curr`
                    # yet is MISSING from all `sel_props` (including same-doc anaphora context) when it
                    # looks like a non-generic predicate/entity word (e.g. `alpha` on Beta's sentence),
                    # check overlap strictly against entity-bearing tokens too!
                    non_verb_meta = specific_toks - {"payment", "payments", "paid", "claim", "claims", "claimed", "alleged", "alleges", "due", "receipt", "received", "filing", "filed", "settlement", "settled", "order", "notice", "date", "amount"}
                    missing_entity_toks = {
                        t for t in non_verb_meta
                        if not any(_token_matches_sentence(t, (p.tokens | p.context_tokens) if p.context_tokens else p.tokens) for p in sel_props)
                        and any(_token_matches_sentence(t, p.tokens) for p in scoped_curr)
                    }
                    if missing_entity_toks or not any(_predicate_overlap(specific_toks, p, include_context=True) > 0 for p in sel_props):
                        if missing_entity_toks or any(_predicate_overlap(specific_toks, p) > 0 for p in scoped_curr):
                            flags.append(f"value_bound_to_different_fact_or_entity:{fk}={cd}")
                            c_reasons.append(f"entity_mismatch_for_date:{cd}")
                            c_verdict = "entity_mismatch"
                            matched_sent = sel_props[0].text
                            _mark_key(fk, vs, stale_or_wrong=True)
                            continue
                matched_prop = sel_props[0]
                matched_sent = matched_prop.text
                res_v = _check_prop_allegation_and_speaker(clm, matched_prop, vs, c_reasons)
                if res_v:
                    c_verdict = res_v  # type: ignore[assignment]

        # 1b. CURRENCY / AMOUNT claims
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
                _mark_key(fk, vs, stale_or_wrong=True)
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
                _mark_key(fk, vs, stale_or_wrong=True)
            else:
                specific_toks = ktoks - {"date", "amount", "fee", "price", "cost", "sum", "total", "value"}
                sel_props, all_ev_conflict = _select_matching_props(curr_amt_props, specific_toks or ktoks, c_events)
                if all_ev_conflict:
                    flags.append(f"value_bound_to_different_event:{fk}={code} {num}")
                    c_reasons.append(f"event_mismatch_for_amount:{code} {num}")
                    c_verdict = "entity_mismatch"
                    matched_sent = curr_amt_props[0].text
                    _mark_key(fk, vs, stale_or_wrong=True)
                    continue
                if specific_toks:
                    non_verb_meta = specific_toks - {"payment", "payments", "paid", "claim", "claims", "claimed", "alleged", "alleges", "due", "receipt", "received", "filing", "filed", "settlement", "settled", "order", "notice", "date", "amount"}
                    missing_entity_toks = {
                        t for t in non_verb_meta
                        if not any(_token_matches_sentence(t, (p.tokens | p.context_tokens) if p.context_tokens else p.tokens) for p in sel_props)
                        and any(_token_matches_sentence(t, p.tokens) for p in scoped_curr)
                    }
                    if missing_entity_toks or not any(_predicate_overlap(specific_toks, p, include_context=True) > 0 for p in sel_props):
                        if missing_entity_toks or any(_predicate_overlap(specific_toks, p) > 0 for p in scoped_curr):
                            flags.append(f"value_bound_to_different_fact_or_entity:{fk}={code} {num}")
                            c_reasons.append(f"entity_mismatch_for_amount:{code} {num}")
                            c_verdict = "entity_mismatch"
                            matched_sent = sel_props[0].text
                            _mark_key(fk, vs, stale_or_wrong=True)
                            continue
                # Ambiguous conflicting speaker classes across tied matching propositions -> fail closed!
                distinct_speakers = {p.speaker_class for p in sel_props if p.speaker_class != "unspecified"}
                if len(distinct_speakers) > 1 and clm["status"] in {"verified", "asserted"}:
                    flags.append(f"speaker_attribution_ambiguous:{fk}")
                    c_reasons.append(f"ambiguous_speakers:{sorted(distinct_speakers)}")
                    c_verdict = "ambiguous"
                    _mark_key(fk, vs)
                    matched_sent = sel_props[0].text
                else:
                    matched_prop = sel_props[0]
                    matched_sent = matched_prop.text
                    res_v = _check_prop_allegation_and_speaker(clm, matched_prop, vs, c_reasons)
                    if res_v:
                        c_verdict = res_v  # type: ignore[assignment]

        # 1c. Speaker-role conflict against verifier verdicts
        if clm["is_normalized"] and clm["source_doc_id"] and clm["speaker_role"] == "court_holding":
            v_roles = verdict_roles_by_doc.get(clm["source_doc_id"])
            if v_roles and "court_holding" not in v_roles:
                speaker_flags.append(f"fact_speaker_mismatch:{fk}")
                flags.append(f"fact_speaker_mismatch:{fk}")
                c_reasons.append("speaker_role_conflict_with_verifier")
                c_verdict = "speaker_mismatch"
                _mark_key(fk, vs)

        claim_outcomes.append(ClaimVerificationOutcome(
            claim_key=fk, value=fv, verdict=c_verdict,
            matched_proposition=matched_sent[:220], reasons=c_reasons,
        ))

    # 2. Proposition- & event-scoped summary checks
    sum_sents = [s.strip() for s in _SENT_SPLIT_RE.split(sum_text) if s.strip()]
    has_sup_attribution = bool(_SUPERSESSION_CUE_RE.search(sum_text))

    for ss in sum_sents:
        s_toks = _content_tokens(ss)
        s_events = extract_event_discriminators(ss)
        s_is_hist = bool(_SUPERSESSION_CUE_RE.search(ss)) or has_sup_attribution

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

        if len(ss) < 12 or not s_toks:
            continue
        # Exclude event-conflicting propositions so Order B's caveat never attaches to Order A!
        non_conf = [p for p in current_props if not _events_conflict(s_events, p.event_ids)]
        if s_events:
            exact_ev = [p for p in non_conf if p.event_ids & s_events]
            if exact_ev:
                non_conf = exact_ev
        if not non_conf:
            continue
        scored = [(_predicate_overlap(s_toks, p), p) for p in non_conf]
        max_ov = max((sc for sc, _ in scored), default=0)
        min_req = 2 if len(s_toks) >= 4 else 1
        if max_ov < min_req:
            continue
        matched_props = [p for sc, p in scored if sc == max_ov]

        for mp in matched_props:
            for qname, src_pat, out_pat in _QUALIFICATION_PATTERNS:
                if src_pat.search(mp.text) and not out_pat.search(ss):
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
        removed_fact_values=removed_vals,
        claim_outcomes=claim_outcomes,
    )


def sanitize_summary_against_grounding(
    *,
    summary: str,
    report: FactualGroundingReport,
    retained_facts: dict[str, Any],
    retained_normalized_facts: dict[str, Any],
    active_texts: list[Any],
    superseded_texts: list[Any] | None = None,
) -> tuple[str, int]:
    """Rewrite/remove unsupported, stale, or overclaimed sentences from user-visible `summary`.

    Returns `(grounded_summary, removed_sentence_count)`.
    """
    if report.grounded:
        return summary, 0

    raw_sents = [s.strip() for s in _SENT_SPLIT_RE.split(summary or "") if s.strip()]
    bad_dates = set(report.stale_dates) | set(report.ungrounded_dates)
    bad_amount_pairs: set[tuple[str, str]] = set()
    for tag in [*report.stale_amounts, *report.ungrounded_amounts, *report.currency_mismatches]:
        parts = tag.split(" ", 1)
        if len(parts) == 2:
            bad_amount_pairs.add((parts[0], parts[1]))
    removed_key_toks: set[str] = set()
    for rk in report.stale_or_wrong_fact_keys:
        removed_key_toks.update(_key_tokens(rk))
    for rv in report.removed_fact_values:
        # Add only values that aren't ALSO legitimately present on a retained fact,
        # OR check per-sentence predicate overlap below!
        bad_dates.update(extract_canonical_dates(rv))
        bad_amount_pairs.update(extract_currency_amounts(rv))

    retained_key_tok_sets: list[set[str]] = [_key_tokens(k) for k in retained_facts.keys()]
    wrong_key_tok_sets: list[set[str]] = [_key_tokens(k) for k in report.stale_or_wrong_fact_keys]

    kept_sents: list[str] = []
    removed_n = 0
    for ss in raw_sents:
        s_toks = _content_tokens(ss)
        s_dates = extract_canonical_dates(ss)
        s_amts = set(extract_currency_amounts(ss))
        matches_wrong_key = any(kt and all(_token_matches_sentence(t, s_toks) for t in kt) for kt in wrong_key_tok_sets)
        matches_retained_only = (
            not matches_wrong_key
            and any(kt and all(_token_matches_sentence(t, s_toks) for t in kt) for kt in retained_key_tok_sets)
        )
        has_bad_date = bool(s_dates & bad_dates) and not bool(_SUPERSESSION_CUE_RE.search(ss)) and not (matches_retained_only and not (s_dates & (set(report.stale_dates) | set(report.ungrounded_dates))))
        has_bad_amt = bool(s_amts & bad_amount_pairs) and not bool(_SUPERSESSION_CUE_RE.search(ss)) and not (matches_retained_only and not (s_amts & {tuple(t.split(" ", 1)) for t in [*report.stale_amounts, *report.ungrounded_amounts, *report.currency_mismatches] if " " in t}))
        has_overclaim = bool(
            (report.speaker_attribution_flags and _OVERCLAIM_HOLDING_RE.search(ss))
            or ("unverified_allegation_presented_as_verified" in report.flags and _VERIFICATION_OVERCLAIM_RE.search(ss))
        )
        # Re-check individual sentence qualification/grounding against active sources
        sent_qual_bad = False
        if report.missing_qualifications and active_texts:
            s_rep = audit_output_grounding(
                summary=ss, active_texts=active_texts, superseded_texts=superseded_texts or [],
            )
            if s_rep.missing_qualifications or s_rep.stale_dates or s_rep.stale_amounts or s_rep.speaker_attribution_flags:
                sent_qual_bad = True
        if has_bad_date or has_bad_amt or has_overclaim or sent_qual_bad:
            removed_n += 1
        else:
            kept_sents.append(ss if ss.endswith((".", "!", "?")) else f"{ss}.")

    if removed_n == 0 and not report.stale_or_wrong_fact_keys and not report.missing_qualifications and not report.speaker_attribution_flags:
        return summary, 0

    parts: list[str] = []
    if kept_sents:
        parts.append(" ".join(kept_sents))
    elif retained_facts or retained_normalized_facts:
        # Build concise grounded partial summary strictly from validated retained facts!
        fact_bits: list[str] = []
        for fk, fv in retained_facts.items():
            nf_entry = retained_normalized_facts.get(fk) if isinstance(retained_normalized_facts, dict) else None
            st_lbl = ""
            if isinstance(nf_entry, dict) and nf_entry.get("status") in {"uncertain", "alleged", "disputed"}:
                st_lbl = f" ({nf_entry['status']})"
            fact_bits.append(f"{fk.replace('_', ' ')}: {fv}{st_lbl}")
        if fact_bits:
            parts.append("Validated partial findings: " + "; ".join(fact_bits) + ".")

    if not parts:
        parts.append("Unable to confirm the requested claims from active authorized evidence.")

    caveat_bits: list[str] = []
    if removed_n > 0:
        caveat_bits.append(f"{removed_n} unsupported/stale/overclaimed statement(s) were withheld or removed")
    if report.missing_qualifications:
        caveat_bits.append(f"required legal qualification(s) missing ({', '.join(report.missing_qualifications)})")
    if report.speaker_attribution_flags:
        caveat_bits.append("unverified or non-binding attribution requires qualification")
    if caveat_bits:
        parts.append("Uncertainty notice: " + "; ".join(caveat_bits) + ".")
    return " ".join(parts), removed_n
