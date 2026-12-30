"""Generic Structured Fact Extractor & Semantic Contradiction Detector.

Zero hardcoded matter IDs, document IDs, or fixture strings.
Works for ANY legal domain (commercial, IP, employment, lease, criminal, regulatory, etc.):
- Extracts structured facts (dates, deadlines, amounts, obligations, statutory refs, key claims)
  deterministically (0 LLM calls) with optional LLM enrichment when configured & budgeted.
- Tags EVERY fact with epistemic status: `alleged` | `verified` | `disputed` | `uncertain`.
- Preserves speaker attribution, source_doc_id, source_version, exact anchor quote, and visibility.
- Detects semantic/value contradictions against active memories in the SAME matter EVEN when no
  explicit `supersedes` edge is declared, registering `contradicts` edges in `DependencyGraph`!
- Never allows prompt-injection-flagged documents to overwrite trusted memory records.
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from .acl import detect_prompt_injection
from .fact_grounder import _unwrap_soft_linebreaks
from .llm import BudgetExhaustedError, MeteredLLMClient
from .schemas import ActorScope, DocumentRecord, GraphEdge, MemoryRecord, VISIBILITY_RANK
from .store import SQLiteStore

EpistemicStatus = Literal["alleged", "verified", "disputed", "uncertain"]

_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december|"
    "jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_DMY_DATE_RE = re.compile(rf"\b(\d{{1,2}})\s+({_MONTHS})\s+(\d{{4}})\b", re.I)
_AMOUNT_RE = re.compile(r"\b(INR|USD|EUR|GBP|Rs\.?|₹|\$)\s?([\d,]+(?:\.\d{1,2})?)\b", re.I)
_SECTION_RE = re.compile(r"\b(?:Section|Sec\.|Article|Art\.|Clause|Rule)\s+\d+(?:\([a-z0-9]+\))*\b", re.I)

_MONTH_NUM: dict[str, str] = {
    "january": "01", "jan": "01", "february": "02", "feb": "02", "march": "03", "mar": "03",
    "april": "04", "apr": "04", "may": "05", "june": "06", "jun": "06", "july": "07", "jul": "07",
    "august": "08", "aug": "08", "september": "09", "sep": "09", "sept": "09",
    "october": "10", "oct": "10", "november": "11", "nov": "11", "december": "12", "dec": "12",
}

_UNCERTAIN_TOK = ("tentative", "cannot confirm", "unconfirmed", "unverified", "preliminary", "pending verification", "no confirmation")
_ALLEGED_TOK = ("alleges", "alleged", "asserts", "claims", "states", "says", "contends", "demands")
_DISPUTED_TOK = ("disputes", "disputed", "denies", "denied", "contradicts", "challenges", "rejects")

_KEY_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("hearing_date", ("hearing", "listed for", "court date", "adjourned")),
    ("filing_deadline", ("filing deadline", "filing date", "due date", "last date")),
    ("payment_date", ("paid on", "payment date", "alleged payment", "settlement date", "payment was made", "payment of", "remitted on")),
    ("termination_date", ("termination date", "terminated on", "notice of termination")),
    ("renewal_date", ("renewal date", "renewed on", "expiry date", "expires on")),
]


def _normalize_date_from_text(line: str) -> str | None:
    m_iso = _ISO_DATE_RE.search(line)
    if m_iso:
        return m_iso.group(1)
    m_dmy = _DMY_DATE_RE.search(line)
    if m_dmy:
        day, mon, yr = m_dmy.group(1), m_dmy.group(2).lower(), m_dmy.group(3)
        return f"{yr}-{_MONTH_NUM[mon]}-{int(day):02d}"
    return None


def _classify_epistemic(line: str, doc: DocumentRecord) -> EpistemicStatus:
    low = line.lower()
    if any(t in low for t in _UNCERTAIN_TOK):
        return "uncertain"
    if any(t in low for t in _DISPUTED_TOK):
        return "disputed"
    if doc.metadata.get("authority_verified", True) and doc.kind in {"court_order", "court_notice"}:
        return "verified"
    if any(t in low for t in _ALLEGED_TOK) or doc.kind in {"client_message", "client_email"}:
        return "alleged"
    return "alleged" if doc.authority_rank <= 2 else "verified"


def _infer_speaker_role(doc: DocumentRecord) -> str:
    return {
        "court_order": "court_holding",
        "court_notice": "court_notice",
        "legal_source": "statutory_rule",
        "client_message": "client_assertion",
        "client_email": "client_assertion",
        "transcript": "participant_statement",
        "meeting": "participant_statement",
    }.get(doc.kind, "party_document")


_ROLE_ASSIGN_RE = re.compile(r"\b(?:lawyer|counsel|attorney|lead)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+is\s+(?:responsible|assigned|leading)\b|\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+is\s+(?:responsible|assigned)\b")
_FORMAT_PREF_RE = re.compile(r"\b(?:use|prepare|prefer|format\s+as)\s+(?:a|an)\s+([a-z][a-z -]{2,28}(?:memo|brief|summary|report|letter|email|checklist|table))\b", re.I)


_REVISION_RECITAL_RE = re.compile(
    r"\b(?:corrects?|revised?|amended?|updated?|changed?)\b[^.]{0,100}\bfrom\b[^.]{0,60}\bto\b",
    re.I,
)


def _validate_extracted_fact(fact: dict[str, Any], doc: DocumentRecord) -> dict[str, Any] | None:
    """M2 fix: enforce exact source-span quote anchoring & authority ceiling on epistemic status."""
    quote = str(fact.get("anchor_quote") or "").strip()
    doc_txt = doc.text or ""
    if not quote:
        return None
    if quote not in doc_txt:
        # Allow PDF soft-linebreak <-> single-space equivalence ONLY (never alter words/numbers!).
        q_ws = re.sub(r"\s+", " ", quote)
        d_ws = re.sub(r"\s+", " ", doc_txt)
        if q_ws not in d_ws:
            return None
    epist = str(fact.get("epistemic_status", "alleged"))
    if epist not in {"alleged", "verified", "disputed", "uncertain"}:
        epist = "alleged"
    # Authority ceiling: non-verified/low-authority sources CANNOT self-claim `verified`!
    is_auth_verified = bool(doc.metadata.get("authority_verified", True)) and (
        doc.kind in {"court_order", "court_notice", "legal_source"} or doc.authority_rank >= 3
    )
    if epist == "verified" and not is_auth_verified:
        epist = "alleged"
    out = dict(fact)
    out["epistemic_status"] = epist
    out["speaker_role"] = str(fact.get("speaker_role") or _infer_speaker_role(doc))
    out["anchor_quote"] = quote[:240]
    out["source_text_sha256"] = doc.text_sha256
    return out


def _proposition_key(fact: dict[str, Any], doc: DocumentRecord) -> str:
    """M3 fix: build proposition-scoped identity (predicate + optional entity/ref scope) to avoid false collisions."""
    k = str(fact["key"])
    scope_m = re.search(r"\b([A-Z]{2,6}-\d{4}-\d+|[A-Z]{2,6}-\d+)\b", fact.get("anchor_quote", ""))
    if scope_m and k in {"claimed_amount", "disputed_amount", "payment_date", "due_date"}:
        return f"{k}:{scope_m.group(1).lower()}"
    return k


def extract_facts_deterministic(doc: DocumentRecord) -> list[dict[str, Any]]:
    """Extract normalized facts with epistemic status, speaker role, and exact quote anchors (0 LLM calls)."""
    facts: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    speaker = _infer_speaker_role(doc)

    unwrapped = _unwrap_soft_linebreaks(doc.text or "")
    for raw_line in re.split(r"(?<=[.!?])\s+|\n\s*\n+", unwrapped):
        line = raw_line.strip()
        if len(line) < 10:
            continue
        if _REVISION_RECITAL_RE.search(line):
            # Revision recital ("corrects X from OLD to NEW") is historical context, not a standalone current fact.
            continue
        low = line.lower()
        epist = _classify_epistemic(line, doc)
        d_val = _normalize_date_from_text(line)
        if d_val:
            key = "event_date"
            for cand_k, toks in _KEY_RULES:
                if any(t in low for t in toks):
                    key = cand_k
                    break
            if (key, d_val) not in seen:
                seen.add((key, d_val))
                facts.append({
                    "key": key, "value": d_val, "epistemic_status": epist,
                    "speaker_role": speaker, "anchor_quote": line[:220], "extractor": "deterministic",
                })

        rm = _ROLE_ASSIGN_RE.search(line)
        if rm:
            person = (rm.group(1) or rm.group(2)).strip()
            if ("responsible", person) not in seen:
                seen.add(("responsible", person))
                facts.append({
                    "key": "responsible", "value": person, "epistemic_status": "alleged" if doc.authority_rank <= 2 else "verified",
                    "speaker_role": speaker, "anchor_quote": line[:220], "extractor": "deterministic",
                })

        fm = _FORMAT_PREF_RE.search(line)
        if fm:
            fmt = fm.group(1).strip().lower()
            if ("format", fmt) not in seen:
                seen.add(("format", fmt))
                facts.append({
                    "key": "format", "value": fmt, "epistemic_status": "alleged" if doc.authority_rank <= 2 else "verified",
                    "speaker_role": speaker, "anchor_quote": line[:220], "extractor": "deterministic",
                })

        for am in _AMOUNT_RE.finditer(line):
            amt_val = f"{am.group(1).upper()} {am.group(2)}"
            key = "disputed_amount" if epist == "disputed" else "claimed_amount"
            if (key, amt_val) not in seen:
                seen.add((key, amt_val))
                facts.append({
                    "key": key, "value": amt_val, "epistemic_status": epist,
                    "speaker_role": speaker, "anchor_quote": line[:220], "extractor": "deterministic",
                })

        for sm in _SECTION_RE.finditer(line):
            ref = sm.group(0)
            if ("statutory_ref", ref) not in seen:
                seen.add(("statutory_ref", ref))
                facts.append({
                    "key": "statutory_ref", "value": ref,
                    "epistemic_status": "verified" if doc.kind == "legal_source" else epist,
                    "speaker_role": speaker, "anchor_quote": line[:220], "extractor": "deterministic",
                })
    return facts[:14]


def ingest_session_text(
    store: SQLiteStore,
    actor: ActorScope,
    *,
    session_id: str,
    text: str,
    visibility: str = "team_internal",
    llm: MeteredLLMClient | None = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    """Shared ingestion pipeline for conversation/session turns (C03/M1 fix!).

    Preserves raw session text AND writes attributed, validated structured facts to durable memory.
    """
    doc = DocumentRecord(
        document_id=session_id, version="v1", matter=actor.matter, org=actor.org,
        visibility=visibility, kind="transcript", source_version="v1", text=text,
        authority_rank=2, metadata={"authority_verified": False, "source_kind": "session"},
    )
    store.add_document(doc, actor=actor)
    return ingest_document_facts_and_detect_contradictions(store, actor, doc, llm=llm, use_llm=use_llm)


def extract_facts_with_optional_llm(
    doc: DocumentRecord,
    llm: MeteredLLMClient | None = None,
    *,
    use_llm: bool = False,
) -> list[dict[str, Any]]:
    """Combine zero-cost deterministic extraction with optional LLM enrichment when budgeted."""
    base = extract_facts_deterministic(doc)
    if not (use_llm and llm is not None and llm.config.is_llm_configured() and llm.remaining_budget() >= 1):
        return base
    sys_p = (
        "Extract concise structured legal facts from the document ONLY (no outside knowledge). "
        "Distinguish epistemic_status: alleged|verified|disputed|uncertain. "
        "Respond ONLY JSON: {\"facts\": [{\"key\": snake_case_str, \"value\": str, "
        "\"epistemic_status\": str, \"speaker_role\": str, \"anchor_quote\": str}]}."
    )
    try:
        resp = llm.complete(
            system_prompt=sys_p,
            user_prompt=f"DOC {doc.document_id}:{doc.version} (kind={doc.kind}, auth_rank={doc.authority_rank}):\n{doc.text[:2500]}",
            tier="T1_fast", json_mode=True, kind="fact_extract",
        )
        parsed = json.loads(resp.text)
        llm_facts = []
        for f in parsed.get("facts", [])[:8]:
            if f.get("key") and f.get("value") is not None:
                llm_facts.append({
                    "key": str(f["key"]).strip().lower().replace(" ", "_")[:48],
                    "value": str(f["value"])[:200],
                    "epistemic_status": f.get("epistemic_status", "alleged"),
                    "speaker_role": f.get("speaker_role", _infer_speaker_role(doc)),
                    "anchor_quote": str(f.get("anchor_quote", ""))[:220],
                    "extractor": "llm",
                })
        # Merge (LLM keys add semantic richness; deterministic anchor facts retained if absent)
        seen_keys = {(f["key"], f["value"]) for f in llm_facts}
        for bf in base:
            if (bf["key"], bf["value"]) not in seen_keys:
                llm_facts.append(bf)
        return llm_facts[:14]
    except (BudgetExhaustedError, Exception):
        return base


def ingest_document_facts_and_detect_contradictions(
    store: SQLiteStore,
    actor: ActorScope,
    doc: DocumentRecord,
    *,
    llm: MeteredLLMClient | None = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    """Persist extracted facts as versioned, ACL-tagged memories & flag semantic contradictions.

    - Prompt-injection documents are screened and NEVER allowed to overwrite trusted memories.
    - Explicit `supersedes` already invalidated old memory rows in `store.add_document()`.
    - When `supersedes` is absent AND a new fact conflicts with an active memory of the same key
      in the SAME matter, a `contradicts` edge is registered in `DependencyGraph` and surfaced
      explicitly (higher-authority verified sources supersede lower; equal/lower flag dispute!).
    """
    inj_flags = detect_prompt_injection(doc.text)
    if inj_flags:
        return {"extracted_count": 0, "written_keys": [], "contradictions": [], "blocked_injection": inj_flags}

    facts_raw = extract_facts_with_optional_llm(doc, llm=llm, use_llm=use_llm)
    facts: list[dict[str, Any]] = []
    rejected_unanchored: list[dict[str, Any]] = []
    for rf in facts_raw:
        vf = _validate_extracted_fact(rf, doc)
        if vf is None:
            rejected_unanchored.append(rf)
        else:
            facts.append(vf)

    active_mems = {m.key: m for m in store.read_memories(actor, include_inactive=False)}
    written_keys: list[str] = []
    contradictions: list[dict[str, Any]] = []
    blocked_acl: list[str] = []
    doc_node = f"doc:{doc.document_id}:{doc.version}"

    for f in facts:
        k = _proposition_key(f, doc)
        # Generic predicate alignment: if memory already tracks base key (e.g. `hearing` vs `hearing_date`),
        # keep the existing canonical key when superseding or contradicting by authority.
        if k not in active_mems and k.endswith("_date") and k[:-5] in active_mems:
            k = k[:-5]
        val = f["value"]
        # Skip multi-value lists like statutory_ref from overwriting each other
        if k == "statutory_ref":
            continue
        prev = active_mems.get(k)
        if prev and str(prev.value) != str(val) and prev.source_doc_id != doc.document_id:
            prev_node = f"mem:{doc.matter or 'public'}:{k}"
            store.graph.add_edge(GraphEdge(src_id=doc_node, dst_id=prev_node, edge_type="contradicts"))
            contradictions.append({
                "key": k,
                "existing_value": prev.value,
                "existing_source": f"{prev.source_doc_id}:{prev.source_version}",
                "existing_authority": prev.authority_rank,
                "new_value": val,
                "new_source": f"{doc.document_id}:{doc.version}",
                "new_authority": doc.authority_rank,
                "resolution": (
                    "superseded_by_higher_authority"
                    if doc.authority_rank > prev.authority_rank
                    else "flagged_disputed_requires_review"
                ),
            })
            if doc.authority_rank <= prev.authority_rank:
                continue

        if prev and f["epistemic_status"] == "uncertain" and prev.authority_rank >= doc.authority_rank:
            continue

        # Never silently downgrade an existing memory's visibility when superseding by authority!
        target_vis = doc.visibility
        if prev and VISIBILITY_RANK.get(prev.visibility, 0) > VISIBILITY_RANK.get(target_vis, 0):
            target_vis = prev.visibility
        try:
            res = store.write_memory(
                MemoryRecord(
                    memory_id=f"ext:{doc.document_id}:{doc.version}:{k}",
                    key=k, value=val, matter=doc.matter, org=doc.org,
                    visibility=target_vis, source_doc_id=doc.document_id,
                    source_version=doc.version, source_text_sha256=doc.text_sha256,
                    authority_rank=doc.authority_rank,
                    confidence=0.9 if f["epistemic_status"] == "verified" else (0.5 if f["epistemic_status"] == "uncertain" else 0.7),
                    tags=[f["epistemic_status"], f["speaker_role"], f["extractor"]],
                ),
                actor=actor,
            )
        except Exception:
            # S3 invariant: key collision with a hidden private memory MUST NOT overwrite it!
            blocked_acl.append(k)
            continue
        if res.get("written"):
            written_keys.append(k)
            active_mems[k] = MemoryRecord(
                memory_id=res["memory_id"], key=k, value=val, matter=doc.matter,
                org=doc.org, visibility=doc.visibility, source_doc_id=doc.document_id,
                source_version=doc.version, authority_rank=doc.authority_rank,
            )

    return {
        "extracted_count": len(facts),
        "facts": facts,
        "rejected_unanchored": rejected_unanchored,
        "written_keys": written_keys,
        "contradictions": contradictions,
        "blocked_acl_keys": blocked_acl,
        "blocked_injection": [],
    }
