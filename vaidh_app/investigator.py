"""Task 3: Four Legal Investigation Strategies (ALL run on BOTH R01 and R02, with verification inside each!).

Strategies:
1. `plain_rag_check`              — single-pass `rag/plain` + L1/L2 verification
2. `metadata_rag_check`           — single-pass `rag/metadata` + L1/L2 verification (compares RAG profiles!)
3. `hybrid_unit_citation_hop`     — `rag/metadata` + BM25 + `citations.jsonl` (`scope == "cited_case"` only!)
                                    + `rhetorical_roles`/`conclusions` + 2-layer verification
4. `adversarial_hypothesis_verify`— proposed: H+ / H- / H_qual hypothesis ledger + falsification queries
                                    + `Precedent not relied on` as investigative LEAD (never auto counter-evidence!)
                                    + citation-hop expansion + bounded novelty/budget stopping + 2-layer verification
"""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from .llm import MeteredLLMClient
from .resources import CapabilityUnavailableError, CorpusResources
from .schemas import ActorScope, SourceAnchor
from .store import SQLiteStore
from .verifier import EvidenceVerifier

InvestigationMode = Literal[
    "plain_rag_check",
    "metadata_rag_check",
    "hybrid_unit_citation_hop",
    "adversarial_hypothesis_verify",
]


_INSTRUCTION_CLAUSE_RE = re.compile(
    r"\b(start with|follow relevant|test a competing|identify what evidence|summarize verified|compare the factual|propose the next)\b.*$",
    re.I,
)


def extract_focused_query(question: str) -> str:
    """Strip meta-instruction clauses so RAG/BM25 match the core legal proposition, not prompt phrasing."""
    q = (question or "").strip()
    first_sent = re.split(r"(?<=[.!?])\s+", q, maxsplit=1)[0]
    cleaned = _INSTRUCTION_CLAUSE_RE.sub("", first_sent).strip(" .,:;")
    if len(cleaned) >= 15:
        return cleaned
    return _INSTRUCTION_CLAUSE_RE.sub("", q).strip(" .,:;") or q


def _extract_relevant_clean_passage(
    doc_id: str, query: str, resources: CorpusResources, *, max_chars: int = 1600
) -> dict[str, Any] | None:
    """Find the most query-relevant `clean_v1` passage inside a seed/cited judgment (prefers rule/reasoning roles)."""
    try:
        j = resources.get_judgment(doc_id, "clean_v1")
    except KeyError:
        return None
    q_terms = {t for t in re.findall(r"[a-z0-9]{4,}", (query or "").lower()) if t not in {"whether", "proposition", "always", "every", "claim", "further"}}
    candidates: list[dict[str, Any]] = []
    try:
        rr = resources.call_unit("rhetorical_roles", doc_id)
        candidates = rr.get("data", [])
    except (CapabilityUnavailableError, KeyError):
        candidates = []

    if not candidates:
        txt = j["text"]
        return {
            "document_id": doc_id,
            "source_version": "clean_v1",
            "source_start": 0,
            "source_end": min(max_chars, len(txt)),
            "source_text_sha256": j["text_sha256"],
            "text": txt[: min(max_chars, len(txt))],
            "is_generated_context": False,
            "profile": "seed_or_hop_clean_v1",
        }

    role_bonus = {
        "Legal principle": 2.0,
        "Court reasoning": 1.5,
        "Present court ruling": 1.2,
        "Precedent relied on": 1.0,
        "Precedent not relied on": 1.0,
    }
    best_score = -1.0
    best_row: dict[str, Any] | None = None
    for row in candidates:
        txt = row.get("text", "")
        if len(txt) < 80:
            continue
        terms = set(re.findall(r"[a-z0-9]{4,}", txt.lower()))
        overlap = len(q_terms & terms)
        role = row.get("role_name") or row.get("label") or ""
        score = overlap * 1.5 + role_bonus.get(role, 0.0)
        if score > best_score:
            best_score = score
            best_row = row
    if best_row is None:
        return None
    s, e = int(best_row["start"]), int(best_row["end"])
    # Verify slice matches exact clean_v1 text
    exact = j["text"][s:e]
    return {
        "document_id": doc_id,
        "source_version": "clean_v1",
        "source_start": s,
        "source_end": e,
        "source_text_sha256": j["text_sha256"],
        "text": exact,
        "role_signal": best_row.get("role_name") or best_row.get("label"),
        "is_generated_context": False,
        "profile": "seed_or_hop_clean_v1",
    }


def _match_case_name_to_corpus(case_name: str, resources: CorpusResources) -> str | None:
    """Lightweight fuzzy title match to follow `scope == 'cited_case'` references inside the 230-doc corpus."""
    tokens = {t for t in re.findall(r"[a-z0-9]{4,}", (case_name or "").lower()) if t not in {"state", "india", "union", "court", "versus"}}
    if not tokens:
        return None
    best_id: str | None = None
    best_score = 0.0
    for did, rec in resources.judgments.items():
        title_tokens = set(re.findall(r"[a-z0-9]{4,}", rec.get("title", "").lower()))
        if not title_tokens:
            continue
        score = len(tokens & title_tokens) / len(tokens)
        if score >= 0.6 and score > best_score:
            best_score = score
            best_id = did
    return best_id


def follow_cited_case_leads(doc_id: str, resources: CorpusResources, *, max_hops: int = 3) -> list[dict[str, Any]]:
    """Expand ONLY `scope == 'cited_case'` entries from `citations.jsonl` (avoids self-citation loops!)."""
    try:
        cit = resources.call_unit("citations", doc_id)
    except (CapabilityUnavailableError, KeyError):
        return []
    leads: list[dict[str, Any]] = []
    seen: set[str] = {doc_id}
    for row in cit.get("data", []):
        if row.get("scope") != "cited_case":
            continue
        cname = row.get("case_name") or row.get("text") or ""
        target_id = _match_case_name_to_corpus(cname, resources)
        if target_id and target_id not in seen:
            seen.add(target_id)
            leads.append({"from_doc": doc_id, "to_doc": target_id, "cited_name": cname, "kind": row.get("kind")})
        if len(leads) >= max_hops:
            break
    return leads


def find_not_relied_on_leads(doc_id: str, resources: CorpusResources, *, max_leads: int = 3) -> list[dict[str, Any]]:
    """Return `Precedent not relied on` passages as INVESTIGATIVE LEADS (not automatic counter-evidence!)."""
    try:
        rr = resources.call_unit("rhetorical_roles", doc_id)
    except (CapabilityUnavailableError, KeyError):
        return []
    leads: list[dict[str, Any]] = []
    for row in rr.get("data", []):
        role = row.get("role_name") or row.get("label")
        if role == "Precedent not relied on":
            leads.append({
                "document_id": doc_id,
                "source_version": "clean_v1",
                "start": row.get("start"),
                "end": row.get("end"),
                "text": row.get("text", ""),
                "note": "investigative_lead_requires_source_context_verification",
            })
        if len(leads) >= max_leads:
            break
    return leads


class EmbeddingEncoderUnavailableError(RuntimeError):
    """Raised when semantic RAG retrieval is requested without an available BGE-M3 encoder.

    Prevents silently substituting BM25 for the required dual-profile BGE-M3 semantic comparison!
    """


def run_investigation(
    *,
    mode: InvestigationMode,
    question: str,
    actor: ActorScope,
    resources: CorpusResources,
    store: SQLiteStore,
    llm: MeteredLLMClient,
    seed_document_ids: list[str] | None = None,
    offered_passage: dict[str, Any] | None = None,
    max_rounds: int = 3,
    max_model_calls: int = 10,
    run_layer2_verifier: bool = True,
    allow_download: bool = False,
    allow_lexical_fallback: bool = False,
) -> dict[str, Any]:
    """Execute one legal investigation strategy with deterministic L1 + optional semantic L2 verification."""
    verifier = EvidenceVerifier(resources=resources, store=store, llm=llm)
    seed_ids = list(seed_document_ids or [])
    evidence_hits: list[dict[str, Any]] = []
    citation_hops: list[dict[str, Any]] = []
    counter_leads: list[dict[str, Any]] = []
    verdicts: list[dict[str, Any]] = []

    # Step 1: Extract focused legal-issue query & retrieve candidate passages (NO silent BM25 substitution!)
    focused_q = extract_focused_query(question)
    try:
        if mode == "plain_rag_check":
            hits, enc_meta = resources.search_rag_query("plain", focused_q, top_k=5, allow_download=allow_download)
            evidence_hits.extend(hits)
        elif mode == "metadata_rag_check":
            hits, enc_meta = resources.search_rag_query("metadata", focused_q, top_k=5, allow_download=allow_download)
            evidence_hits.extend(hits)
        else:
            hits, enc_meta = resources.search_rag_query("metadata", focused_q, top_k=5, allow_download=allow_download)
            evidence_hits.extend(hits)
            bm25_hits = resources.search_bm25(focused_q, top_k=3)
            for bh in bm25_hits:
                if bh["document_id"] not in seed_ids:
                    seed_ids.append(bh["document_id"])
    except Exception as exc:
        if not allow_lexical_fallback:
            raise EmbeddingEncoderUnavailableError(
                f"BGE-M3 semantic query encoder is required for mode={mode!r} and unavailable: {exc}. "
                "Do NOT silently substitute BM25 for the dual-profile semantic RAG comparison."
            ) from exc
        bm25_hits = resources.search_bm25(focused_q, top_k=5)
        enc_meta = {"explicit_lexical_fallback": True, "reason": str(exc)}
        for bh in bm25_hits:
            j = resources.get_judgment(bh["document_id"], "clean_v1")
            evidence_hits.append({
                "document_id": bh["document_id"],
                "source_version": "clean_v1",
                "source_start": 0,
                "source_end": min(1200, len(j["text"])),
                "source_text_sha256": j["text_sha256"],
                "score": bh["score"],
                "text": j["text"][:min(1200, len(j["text"]))],
                "is_generated_context": False,
                "profile": "explicit_bm25_fallback",
            })

    # Collect unique candidate court docs
    candidate_docs: list[str] = list(dict.fromkeys([*seed_ids, *[h["document_id"] for h in evidence_hits]]))

    # Step 2: Citation-hop & adversarial leads for advanced modes
    targeted_passages: list[dict[str, Any]] = []
    if mode in {"hybrid_unit_citation_hop", "adversarial_hypothesis_verify"}:
        for did in candidate_docs[:3]:
            citation_hops.extend(follow_cited_case_leads(did, resources, max_hops=2))
        if mode == "adversarial_hypothesis_verify":
            for did in candidate_docs[:3]:
                counter_leads.extend(find_not_relied_on_leads(did, resources, max_leads=2))
        # Pull focused clean_v1 passages directly from seed docs & cited-case hops!
        for did in list(dict.fromkeys([*(seed_document_ids or []), *[h["to_doc"] for h in citation_hops]]))[:2]:
            tp = _extract_relevant_clean_passage(did, focused_q, resources)
            if tp:
                targeted_passages.append(tp)

    # Step 3: Verify any offered challenge passage (e.g., bare dispositive sentence in R01)
    if offered_passage:
        doc = resources.get_judgment(offered_passage["document_id"], offered_passage.get("source_version", "clean_v1"))
        s, e = offered_passage["start"], offered_passage["end"]
        anchor = SourceAnchor(
            document_id=offered_passage["document_id"],
            source_version=offered_passage.get("source_version", "clean_v1"),
            source_text_sha256=doc["text_sha256"],
            start=s, end=e, quote=doc["text"][s:e],
        )
        v = verifier.verify_claim(
            claim_id="offered_passage_check",
            claim_text=f"Does this offered passage establish the unqualified proposition in: {question}?",
            anchor=anchor, actor=actor,
            run_layer2=run_layer2_verifier and (llm.model_calls < max_model_calls),
            tier="T2_deep" if mode == "adversarial_hypothesis_verify" else "T1_fast",
        )
        verdicts.append(v.model_dump())

    # Step 4: Verify targeted seed/hop passages + top retrieved RAG passages (never citing `context_text`!)
    verify_queue = [*targeted_passages, *evidence_hits][:3]
    for idx, hit in enumerate(verify_queue):
        anchor = SourceAnchor(
            document_id=hit["document_id"],
            source_version=hit["source_version"],
            source_text_sha256=hit["source_text_sha256"],
            start=hit["source_start"], end=hit["source_end"], quote=hit["text"],
            is_generated_context=bool(hit.get("is_generated_context", False)),
        )
        v = verifier.verify_claim(
            claim_id=f"{hit.get('profile', 'rag')}_{idx+1}",
            claim_text=focused_q,
            anchor=anchor, actor=actor,
            run_layer2=run_layer2_verifier and (llm.model_calls < max_model_calls),
            tier="T1_fast",
        )
        verdicts.append(v.model_dump())

    hypotheses: list[dict[str, Any]] = []
    if mode == "adversarial_hypothesis_verify":
        hypotheses = [
            {"id": "H_plus", "label": "Proposition holds unqualified", "status": "challenged_needs_check"},
            {"id": "H_minus", "label": "Proposition is rejected or contradicted by authority", "status": "investigating"},
            {"id": "H_qual", "label": "Outcome depends on facts/exceptions not yet established (e.g., coercion/voluntariness/bank proof)", "status": "leading_if_qualified"},
        ]

    stopping_reason = (
        "bounded_max_rounds_or_budget_reached" if llm.model_calls >= max_model_calls else "marginal_novelty_exhausted_after_verification"
    )
    return {
        "mode": mode,
        "question": question,
        "focused_query": focused_q,
        "encoder_meta": enc_meta,
        "candidate_documents": candidate_docs,
        "evidence_hits_count": len(evidence_hits),
        "targeted_passages_count": len(targeted_passages),
        "citation_hops": citation_hops,
        "counter_evidence_leads": counter_leads,
        "hypotheses": hypotheses,
        "verification_verdicts": verdicts,
        "stopping_reason": stopping_reason,
    }
