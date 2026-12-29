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


def rrf_fuse_ranked_lists(
    ranked_lists: list[tuple[str, list[dict[str, Any]]]],
    *,
    k: int = 60,
    top_n: int = 5,
) -> list[dict[str, Any]]:
    """Generic Reciprocal Rank Fusion over plain RAG, metadata RAG, and BM25 rankings.

    Zero question-specific or fixture-specific rules: score(doc) = sum(1 / (k + rank_i)).
    Preserves the highest-ranked actual passage chunk (never `context_text`!) per document_id.
    """
    scores: dict[str, float] = {}
    best_passage: dict[str, dict[str, Any]] = {}
    sources_map: dict[str, list[str]] = {}
    for src_name, items in ranked_lists:
        seen_in_src: set[str] = set()
        rank = 0
        for item in items:
            did = item["document_id"]
            if did in seen_in_src:
                continue
            seen_in_src.add(did)
            rank += 1
            scores[did] = scores.get(did, 0.0) + (1.0 / (k + rank))
            sources_map.setdefault(did, []).append(f"{src_name}@{rank}")
            # Keep first chunk passage with exact offsets & source_version (never generated context!)
            if did not in best_passage and "text" in item and "source_start" in item:
                best_passage[did] = dict(item)
    fused: list[dict[str, Any]] = []
    for did, sc in sorted(scores.items(), key=lambda x: -x[1])[:top_n]:
        entry = dict(best_passage.get(did, {"document_id": did, "source_version": "clean_v1"}))
        entry["rrf_score"] = round(sc, 6)
        entry["rrf_sources"] = sources_map[did]
        entry["profile"] = "rrf_dual_bm25"
        fused.append(entry)
    return fused


def _build_falsification_query(
    focused_q: str,
    llm: MeteredLLMClient | None = None,
    *,
    max_model_calls: int = 10,
    round_num: int = 2,
    prior_findings_note: str = "",
) -> tuple[str, str]:
    """Generic proposition-driven falsification query (zero domain/story hardcoding!).

    Uses 1 lightweight T1 LLM call when budgeted to derive competing legal exceptions &
    counter-arguments for ANY proposition; falls back to domain-neutral exception markers.
    """
    if llm is not None and llm.config.is_llm_configured() and (max_model_calls - llm.model_calls) >= 2:
        try:
            resp = llm.complete(
                system_prompt=(
                    "Generate ONE concise legal-search falsification query (8-18 words) to find Supreme Court "
                    "passages that LIMIT, QUALIFY, DISTINGUISH, or REFUTE the given proposition. "
                    "Do NOT assume contract law or any specific topic. Respond ONLY JSON: {\"query\": str}."
                ),
                user_prompt=f"PROPOSITION: {focused_q}\nROUND: {round_num}\nPRIOR_NOTE: {prior_findings_note[:300]}",
                tier="T1_fast", json_mode=True, kind="inv_falsify_query",
            )
            q_out = str(json.loads(resp.text).get("query", "")).strip()
            if len(q_out) >= 10:
                return q_out, "llm_proposition_driven"
        except Exception:
            pass
    return f"{focused_q} exception subject to limitation distinguished contrary not absolute", "generic_exception_markers"


def _match_case_name_to_corpus(case_name: str, resources: CorpusResources) -> str | None:
    """Fuzzy title + year match to follow `scope == 'cited_case'` references inside the 230-doc corpus."""
    tokens = {t for t in re.findall(r"[a-z0-9]{4,}", (case_name or "").lower()) if t not in {"state", "india", "union", "court", "versus", "limited", "others"}}
    if not tokens:
        return None
    years = set(re.findall(r"\b(19\d{2}|20\d{2})\b", case_name or ""))
    best_id: str | None = None
    best_score = 0.0
    for did, rec in resources.judgments.items():
        title = rec.get("title", "")
        title_tokens = set(re.findall(r"[a-z0-9]{4,}", title.lower()))
        if not title_tokens:
            continue
        overlap = len(tokens & title_tokens) / len(tokens)
        if overlap < 0.5:
            continue
        year_bonus = 0.25 if (years and str(rec.get("decision_date", ""))[:4] in years) else 0.0
        score = overlap + year_bonus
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
    round_trace: list[dict[str, Any]] = []
    rrf_rankings_meta: dict[str, list[str]] = {}
    try:
        if mode == "plain_rag_check":
            hits, enc_meta = resources.search_rag_query("plain", focused_q, top_k=5, allow_download=allow_download)
            evidence_hits.extend(hits)
            round_trace.append({"step": "round_1_retrieve", "method": "plain_rag", "query": focused_q, "doc_ids": [h["document_id"] for h in hits]})
        elif mode == "metadata_rag_check":
            hits, enc_meta = resources.search_rag_query("metadata", focused_q, top_k=5, allow_download=allow_download)
            evidence_hits.extend(hits)
            round_trace.append({"step": "round_1_retrieve", "method": "metadata_rag", "query": focused_q, "doc_ids": [h["document_id"] for h in hits]})
        else:
            # Generic dual-profile RRF combining BOTH plain RAG, metadata RAG, and BM25!
            plain_hits, enc_meta = resources.search_rag_query("plain", focused_q, top_k=5, allow_download=allow_download)
            meta_hits, _ = resources.search_rag_query("metadata", focused_q, top_k=5, allow_download=allow_download)
            bm25_hits = resources.search_bm25(focused_q, top_k=5)
            # Attach clean_v1 excerpt for BM25-only winners if neither dense profile returned a chunk
            bm25_enriched: list[dict[str, Any]] = []
            for bh in bm25_hits:
                tp = _extract_relevant_clean_passage(bh["document_id"], focused_q, resources)
                bm25_enriched.append(tp if tp else bh)
            rrf_rankings_meta = {
                "plain": [h["document_id"] for h in plain_hits],
                "metadata": [h["document_id"] for h in meta_hits],
                "bm25": [h["document_id"] for h in bm25_hits],
            }
            fused = rrf_fuse_ranked_lists(
                [("plain", plain_hits), ("metadata", meta_hits), ("bm25", bm25_enriched)],
                k=60, top_n=5,
            )
            evidence_hits.extend(fused)
            round_trace.append({
                "step": "round_1_rrf_retrieve",
                "method": "rrf(plain+metadata+bm25)",
                "query": focused_q,
                "rankings": rrf_rankings_meta,
                "fused_docs": [(h["document_id"], h["rrf_score"], h["rrf_sources"]) for h in fused],
            })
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

    # I2 fix: reserve minimum semantic verification budget BEFORE spending calls on query generation!
    min_verify_reserve = min(2, max_model_calls) if run_layer2_verifier else 0
    # Step 2: Citation-hop & genuinely interleaved adversarial falsification/verification loop!
    targeted_passages: list[dict[str, Any]] = []
    falsification_passages: list[dict[str, Any]] = []
    f_fused: list[dict[str, Any]] = []
    verified_keys: set[tuple[str, str, int | None, int | None]] = set()
    if mode in {"hybrid_unit_citation_hop", "adversarial_hypothesis_verify"}:
        for did in candidate_docs[:3]:
            citation_hops.extend(follow_cited_case_leads(did, resources, max_hops=2))
        round_trace.append({"step": "citation_hop_expand", "hops": citation_hops})

        for did in list(dict.fromkeys([*(seed_document_ids or []), *[h["to_doc"] for h in citation_hops]]))[:2]:
            tp = _extract_relevant_clean_passage(did, focused_q, resources)
            if tp:
                targeted_passages.append(tp)

        if mode == "adversarial_hypothesis_verify":
            # I1 fix: Verify primary candidate FIRST so follow-up falsification reacts to actual verified findings!
            primary_cand = targeted_passages[0] if targeted_passages else (evidence_hits[0] if evidence_hits else None)
            prior_note = ""
            if primary_cand and "source_start" in primary_cand and "text" in primary_cand:
                p_anchor = SourceAnchor(
                    document_id=primary_cand["document_id"],
                    source_version=primary_cand["source_version"],
                    source_text_sha256=primary_cand["source_text_sha256"],
                    start=primary_cand["source_start"], end=primary_cand["source_end"],
                    quote=primary_cand["text"], is_generated_context=bool(primary_cand.get("is_generated_context", False)),
                )
                pv = verifier.verify_claim(
                    claim_id="round1_primary_check",
                    claim_text=focused_q,
                    anchor=p_anchor, actor=actor,
                    run_layer2=run_layer2_verifier and (llm.model_calls < max_model_calls),
                    tier="T1_fast",
                )
                verdicts.append(pv.model_dump())
                verified_keys.add((p_anchor.document_id, p_anchor.source_version, p_anchor.start, p_anchor.end))
                prior_note = f"round1_status={pv.overall_status} stance={pv.l2_stance} missing_quals={pv.l2_missing_qualifications[:3]}"
                round_trace.append({"step": "round_1_preliminary_verify", "doc_id": p_anchor.document_id, "status": pv.overall_status, "stance": pv.l2_stance})

            # Actual bounded iterative loop honoring `max_rounds`, novelty, AND verification budget reserve!
            seen_adv_docs: set[str] = set(candidate_docs)
            effective_rounds = max(2, min(int(max_rounds), 3))
            for round_num in range(2, effective_rounds + 1):
                remaining = max(0, max_model_calls - llm.model_calls)
                # I2: Do NOT spend query-gen LLM call if remaining calls <= verification reserve!
                allow_qgen_llm = remaining > min_verify_reserve
                if remaining < 1:
                    round_trace.append({"step": f"round_{round_num}_skipped_budget", "remaining_calls": remaining})
                    break
                fq, fq_method = _build_falsification_query(
                    focused_q,
                    llm=llm if allow_qgen_llm else None,
                    max_model_calls=max_model_calls,
                    round_num=round_num, prior_findings_note=prior_note,
                )
                f_plain, _ = resources.search_rag_query("plain", fq, top_k=3, allow_download=allow_download)
                f_meta, _ = resources.search_rag_query("metadata", fq, top_k=3, allow_download=allow_download)
                f_fused = rrf_fuse_ranked_lists([("f_plain", f_plain), ("f_meta", f_meta)], k=60, top_n=3)
                new_docs = [fh["document_id"] for fh in f_fused if fh["document_id"] not in seen_adv_docs]
                novelty = round(len(new_docs) / max(1, len(f_fused)), 3)
                for fh in f_fused:
                    if fh["document_id"] not in candidate_docs:
                        candidate_docs.append(fh["document_id"])
                    seen_adv_docs.add(fh["document_id"])
                for did in candidate_docs[:4]:
                    for lead in find_not_relied_on_leads(did, resources, max_leads=2):
                        if not any(existing["document_id"] == lead["document_id"] and existing["start"] == lead["start"] for existing in counter_leads):
                            counter_leads.append(lead)
                round_trace.append({
                    "step": f"round_{round_num}_adversarial_falsification",
                    "falsification_query": fq,
                    "query_method": fq_method,
                    "verify_reserve_preserved": not allow_qgen_llm,
                    "new_docs_found": new_docs,
                    "novelty_ratio": novelty,
                    "not_relied_on_leads_count": len(counter_leads),
                })
                prior_note = f"round={round_num} new_docs={new_docs} leads={len(counter_leads)} prev={prior_note[:100]}"
                if round_num >= 2 and novelty == 0.0 and len(counter_leads) > 0:
                    break
            # Queue up to 2 DISTINCT counter-leads (or falsification RRF hits) for adversarial verification!
            for cl in counter_leads[:2]:
                cl_doc = resources.get_judgment(cl["document_id"], "clean_v1")
                falsification_passages.append({
                    "document_id": cl["document_id"],
                    "source_version": "clean_v1",
                    "source_start": int(cl["start"]),
                    "source_end": int(cl["end"]),
                    "source_text_sha256": cl_doc["text_sha256"],
                    "text": cl_doc["text"][int(cl["start"]):int(cl["end"])],
                    "is_generated_context": False,
                    "profile": "adversarial_counter_lead",
                })
            if not falsification_passages and f_fused and "source_start" in f_fused[0]:
                fh0 = dict(f_fused[0])
                fh0["profile"] = "adversarial_falsification_hit"
                falsification_passages.append(fh0)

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
            claim_text=f"Does this offered passage establish the unqualified proposition in: {focused_q}?",
            anchor=anchor, actor=actor,
            run_layer2=run_layer2_verifier and (llm.model_calls < max_model_calls),
            tier="T2_deep" if mode == "adversarial_hypothesis_verify" else "T1_fast",
        )
        verdicts.append(v.model_dump())

    # Step 4: Distinct verification queue per mode!
    if mode == "adversarial_hypothesis_verify":
        # Adversarial explicitly tests: seed/hop holding + up to 2 counter-leads + top RRF hit
        verify_queue = [*targeted_passages[:1], *falsification_passages[:2], *evidence_hits[:1]]
    else:
        verify_queue = [*targeted_passages, *evidence_hits][:3]

    for idx, hit in enumerate(verify_queue):
        if "source_start" not in hit or "text" not in hit:
            continue
        k_anchor = (hit["document_id"], hit["source_version"], hit["source_start"], hit["source_end"])
        if k_anchor in verified_keys:
            continue
        verified_keys.add(k_anchor)
        anchor = SourceAnchor(
            document_id=hit["document_id"],
            source_version=hit["source_version"],
            source_text_sha256=hit["source_text_sha256"],
            start=hit["source_start"], end=hit["source_end"], quote=hit["text"],
            is_generated_context=bool(hit.get("is_generated_context", False)),
        )
        can_l2 = run_layer2_verifier and (llm.model_calls < max_model_calls)
        try:
            v = verifier.verify_claim(
                claim_id=f"{hit.get('profile', 'rag')}_{idx+1}",
                claim_text=focused_q,
                anchor=anchor, actor=actor,
                run_layer2=can_l2,
                tier="T2_deep" if (mode == "adversarial_hypothesis_verify" and idx == 1) else "T1_fast",
            )
        except Exception as exc:
            if type(exc).__name__ != "BudgetExhaustedError":
                raise
            # Graceful degrade under tight budget/retry exhaustion: record L1-only unchecked verdict
            v = verifier.verify_claim(
                claim_id=f"{hit.get('profile', 'rag')}_{idx+1}",
                claim_text=focused_q,
                anchor=anchor, actor=actor,
                run_layer2=False,
            )
            v.l2_rationale = f"budget_exhausted_during_verify_l2:{exc}"
        verdicts.append(v.model_dump())

    # Step 5: Dynamic hypothesis update & stopping decision (adversarial ONLY!)
    # LOGIC INVARIANT: Refuting H_plus (an unqualified universal rule) NEVER proves H_minus
    # (the opposite absolute rule)! Preserve unresolved hypotheses, qualifications & missing evidence.
    hypotheses: list[dict[str, Any]] = []
    if mode == "adversarial_hypothesis_verify":
        has_counter = any(v["overall_status"] == "counter_evidence" for v in verdicts)
        has_support = any(v["overall_status"] == "supporting_evidence" for v in verdicts)
        has_qual = any(v["overall_status"] == "needs_qualification" for v in verdicts)
        insuf_count = sum(1 for v in verdicts if v["overall_status"] == "insufficient_evidence")
        missing_quals = [
            q_item
            for v in verdicts
            for q_item in v.get("l2_missing_qualifications", [])
        ]
        hypotheses = [
            {
                "id": "H_plus",
                "label": "Proposition holds unqualified",
                "status": "refuted_as_unqualified_rule" if has_counter else ("supported_preliminary" if has_support else "unresolved"),
            },
            {
                "id": "H_minus",
                "label": "Opposite universal rule holds (proposition always fails)",
                # Refuting H_plus does NOT prove H_minus!
                "status": "not_proven_refuting_H_plus_does_not_prove_H_minus" if has_counter else "not_established",
            },
            {
                "id": "H_qual",
                "label": "Outcome depends on facts, exceptions, or qualifications not yet established",
                "status": "leading_unresolved_facts_required" if (has_counter or has_qual or insuf_count > 0) else "open_inquiry",
                "open_qualifications": list(dict.fromkeys(missing_quals)),
                "insufficient_evidence_count": insuf_count,
            },
        ]
        round_trace.append({
            "step": "hypothesis_update",
            "hypotheses": hypotheses,
            "has_counter": has_counter,
            "note": "Refuting H_plus leaves H_minus unproved and H_qual open pending missing evidence.",
        })
        stopping_reason = (
            "stopped_unqualified_H_plus_refuted_H_qual_open" if has_counter
            else ("stopped_budget_floor_reached" if llm.model_calls >= max_model_calls else "stopped_falsification_round_exhausted")
        )
    else:
        stopping_reason = (
            "stopped_budget_floor_reached" if llm.model_calls >= max_model_calls else "stopped_single_pass_verification_complete"
        )
    round_trace.append({"step": "stop_decision", "reason": stopping_reason, "model_calls_used": llm.model_calls})

    sem_verified_count = sum(1 for v in verdicts if v.get("l2_checked"))
    verified_counter = any(
        v.get("l1_passed") and v.get("l2_checked") and v.get("overall_status") == "counter_evidence"
        for v in verdicts
    )
    verified_support = any(
        v.get("l1_passed") and v.get("l2_checked") and v.get("overall_status") == "supporting_evidence"
        for v in verdicts
    )
    open_quals_all = list(dict.fromkeys(
        q_item
        for v in verdicts
        if v.get("l1_passed") and v.get("l2_checked")
        for q_item in v.get("l2_missing_qualifications", [])
    ))
    has_open_qual = bool(open_quals_all) or any(
        v.get("l1_passed") and v.get("l2_checked") and v.get("overall_status") == "needs_qualification"
        for v in verdicts
    ) or any(
        h.get("id") == "H_qual" and str(h.get("status", "")).startswith("leading_")
        for h in hypotheses
    )
    if verified_counter and has_open_qual:
        inv_outcome = "qualified_finding"
        inv_outcome_reason = "h_plus_refuted_h_qual_open"
    elif verified_counter:
        inv_outcome = "qualified_finding"
        inv_outcome_reason = "verified_counter_evidence_found"
    elif verified_support:
        inv_outcome = "supported_finding"
        inv_outcome_reason = "verified_supporting_evidence_found"
    else:
        inv_outcome = "abstained"
        inv_outcome_reason = "no_verified_decisive_evidence"

    return {
        "mode": mode,
        "question": question,
        "focused_query": focused_q,
        "encoder_meta": enc_meta,
        "rrf_rankings": rrf_rankings_meta,
        "candidate_documents": candidate_docs,
        "retrieved_candidates_count": len(candidate_docs),
        "semantically_verified_count": sem_verified_count,
        "unchecked_candidates_count": max(0, len(verdicts) - sem_verified_count),
        "evidence_hits_count": len(evidence_hits),
        "targeted_passages_count": len(targeted_passages),
        "falsification_passages_count": len(falsification_passages),
        "citation_hops": citation_hops,
        "counter_evidence_leads": counter_leads,
        "hypotheses": hypotheses,
        "verification_verdicts": verdicts,
        "round_trace": round_trace,
        "stopping_reason": stopping_reason,
        "investigation_outcome": inv_outcome,
        "investigation_outcome_reason": inv_outcome_reason,
    }
