"""Two-layer evidence verification separating deterministic integrity from semantic support.

Layer 1 (deterministic, 0 LLM calls):
- Source exists in matching `source_version` (`clean_v1`, `rag_plain`, `rag_metadata`, or client doc).
- Exact `source_text_sha256` match.
- Exact slice `full_text[start:end] == quote` (zero cross-version offset transfer!).
- Rejects `context_text` / `DOCUMENT CONTEXT` generated prefixes as court quotes.
- Checks actor ACL on client documents.

Layer 2 (semantic, surrounding context window + speaker/role check):
- Distinguishes `court_holding` / `court_reasoning` vs `petitioner_arg` / `respondent_arg` /
  `lower_court` / `dispositive_order_only`.
- Flags missing qualifications, exceptions, and overstated claims.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field, StrictBool, ValidationError

from .acl import can_read
from .fact_grounder import extract_qualification_snippets
from .llm import MeteredLLMClient
from .resources import CorpusResources, CapabilityUnavailableError
from .schemas import ActorScope, LegalRelevance, PrecedentialAuthority, SourceAnchor, SpeakerRole, Stance, VerificationVerdict
from .store import SQLiteStore


class Layer2Assessment(BaseModel):
    """I3 fix: Strict schema for Layer-2 semantic verifier output (missing fields fail closed!)."""
    stance: Stance
    speaker_role: SpeakerRole
    legal_relevance: LegalRelevance
    precedential_authority: PrecedentialAuthority
    overstated: StrictBool
    missing_qualifications: list[str]
    rationale: str = Field(min_length=1)

def _default_authority_for_role(role: SpeakerRole) -> str:
    """Conservative default authority mapping — never promotes reasoning/statute to ratio_or_holding automatically."""
    return {
        "court_holding": "ratio_or_holding",
        "court_reasoning": "persuasive_or_reasoning",
        "statutory_rule": "statutory_text",
        "petitioner_arg": "non_binding_submission",
        "respondent_arg": "non_binding_submission",
        "client_assertion": "non_binding_submission",
        "lower_court": "lower_court_decision",
        "dispositive_order_only": "dispositive_only",
        "precedent_not_relied_on": "unestablished",
        "court_notice": "unestablished",
        "unknown": "unestablished",
    }.get(role, "unestablished")


_ROLE_MAP: dict[str, SpeakerRole] = {
    "Legal principle": "court_holding",
    "Present court ruling": "court_holding",
    "Court reasoning": "court_reasoning",
    "Statutory discussion": "statutory_rule",
    "Precedent not relied on": "precedent_not_relied_on",
    "Petitioner arguments": "petitioner_arg",
    "Respondent arguments": "respondent_arg",
    "Lower court ruling": "lower_court",
}

# P2-1: Deterministic legal quote-category patterns (0 extra LLM calls!)
_PARTY_PETITIONER_RE = re.compile(
    r"\b(?:petitioner|appellant|plaintiff|claimant)\s+(?:argues?|urges?|submits?|contends?|alleges?|asserts?)\b"
    r"|\blearned\s+counsel\s+for\s+the\s+(?:petitioner|appellant|plaintiff|claimant)\b",
    re.I,
)
_PARTY_RESPONDENT_RE = re.compile(
    r"\b(?:respondent|defendant|opposite\s+party)\s+(?:argues?|urges?|submits?|contends?|alleges?|asserts?)\b"
    r"|\blearned\s+counsel\s+for\s+the\s+(?:respondent|defendant)\b",
    re.I,
)
_CLIENT_ASSERTION_RE = re.compile(
    r"\b(?:client|vendor|supplier|customer)\s+(?:alleges?|claims?|asserts?|states?|contends?)\b|\ballegedly\b|\bis\s+alleged\b",
    re.I,
)
_QUOTED_OR_NOT_RELIED_RE = re.compile(
    r"\b(?:not\s+relied\s+(?:on|upon)|distinguished\s+(?:in|by|on)|counsel\s+submitted\s+that|contention\s+that|it\s+was\s+(?:argued|contended|urged)\s+that)\b"
    r"|[\"'\u201c][^\"'\u201d]{8,}[\"'\u201d]\s*(?:was\s+contended|was\s+argued|per\s+counsel|according\s+to\s+(?:counsel|petitioner|respondent))",
    re.I,
)
_COURT_REASONING_RE = re.compile(
    r"\b(?:in\s+our\s+view|we\s+observe|it\s+follows\s+that|obiter|dicta|general\s+principles?|by\s+way\s+of\s+background|we\s+note\s+in\s+passing)\b",
    re.I,
)
_COURT_HOLDING_RE = re.compile(
    r"\b(?:we\s+hold\s+that|accordingly\s+held|it\s+is\s+(?:hereby\s+)?ordered|we\s+conclude\s+and\s+hold|the\s+court\s+holds?|ratio\s+decidendi)\b",
    re.I,
)
_ADOPTION_HOLDING_RE = re.compile(
    r"\b(?:"
    r"we\s+(?:expressly\s+|respectfully\s+|fully\s+)?(?:accept|adopt|agree\s+with|uphold|endorse|affirm)\s+(?:this|that|the\s+said|the\s+above|such|counsel'?s|petitioner'?s|appellant'?s|plaintiff'?s|claimant'?s|respondent'?s|defendant'?s)\s+(?:submission|argument|contention|proposition|view|plea|principle)"
    r"|we\s+find\s+(?:merit|force|substance)\s+in\s+(?:this|that|the\s+(?:said|above)|counsel'?s|petitioner'?s|respondent'?s)\s+(?:submission|argument|contention|plea)"
    r"|is\s+(?:accordingly\s+|expressly\s+|hereby\s+)?(?:accepted|adopted|upheld|affirmed)\s+as\s+(?:the\s+)?(?:rule|law|settled\s+position|governing\s+principle)"
    r"|we\s+adopt\s+(?:it|the\s+same)\s+as\s+(?:the\s+)?(?:rule|law|binding\s+principle)"
    r"|we\s+hold\s+accordingly"
    r")\b",
    re.I,
)
_REJECTION_DISMISSAL_RE = re.compile(
    r"\b(?:"
    r"we\s+(?:expressly\s+|respectfully\s+)?(?:reject|decline\s+to\s+accept|cannot\s+accept|do\s+not\s+accept|are\s+unable\s+to\s+accept|overrule|dismiss|repel)\s+(?:this|that|the\s+(?:said|above)|such|counsel'?s|petitioner'?s|appellant'?s|plaintiff'?s|claimant'?s|respondent'?s|defendant'?s)\s+(?:submission|argument|contention|proposition|view|plea)"
    r"|find[s]?\s+no\s+(?:merit|force|substance)\s+in\s+(?:this|that|the\s+(?:said|above)|such|counsel'?s)"
    r"|(?:is|was|stands?)\s+(?:accordingly\s+)?(?:rejected|negatived|repelled|overruled|not\s+relied\s+(?:on|upon))"
    r"|not\s+relied\s+(?:on|upon)"
    r"|distinguished\s+(?:in|by|on)"
    r")\b",
    re.I,
)
_PARTY_CLAUSE_WRAPPER_RE = re.compile(
    r"^\s*(?:the\s+)?(?:learned\s+counsel\s+for\s+the\s+(?:petitioner|appellant|plaintiff|claimant|respondent|defendant)|petitioner|appellant|plaintiff|claimant|respondent|defendant|opposite\s+party)\s+(?:argues?|urges?|submits?|contends?|alleges?|asserts?)\b",
    re.I,
)
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\s*;\s*")
_INLINE_QUAL_CUE_RE = re.compile(
    r"\b(subject\s+to|provided\s+that|unless|except\s+(?:where|when|for|as)|excluding|notwithstanding|contingent\s+upon)\b",
    re.I,
)


def _party_role_in_text(text: str) -> SpeakerRole | None:
    if _PARTY_PETITIONER_RE.search(text):
        return "petitioner_arg"
    if _PARTY_RESPONDENT_RE.search(text):
        return "respondent_arg"
    if _CLIENT_ASSERTION_RE.search(text):
        return "client_assertion"
    if _QUOTED_OR_NOT_RELIED_RE.search(text):
        return "precedent_not_relied_on"
    return None


def classify_legal_quote_category(quote: str, context: str = "") -> SpeakerRole:
    """P2-1: Clause-aware deterministic legal quote classifier.

    Separates party submissions, quoted/rejected arguments, judicial reasoning, and holdings:
    - Quoted-but-rejected / distinguished arguments remain non-holding (`precedent_not_relied_on` or party role).
    - Composite passages that quote a party's argument in an earlier clause and then **expressly adopt / hold**
      it in a later standalone court clause (with no intervening rejection) are preserved as `court_holding`!
    - Quoted counsel submissions inside general court prose *without* express adoption remain party arguments.
    """
    q = (quote or "").strip()
    clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(q) if c.strip()] or ([q] if q else [])

    # Track ordered stance across clauses so a later standalone court adoption overrides an earlier quoted argument,
    # while a later rejection/distinguishing keeps the quote non-holding!
    last_party_idx = -1
    last_party_role: SpeakerRole | None = None
    last_adopt_idx = -1
    last_reject_idx = -1
    for i, cl in enumerate(clauses):
        wrapped = bool(_PARTY_CLAUSE_WRAPPER_RE.search(cl))
        p_role = _party_role_in_text(cl)
        if p_role is not None:
            last_party_idx = i
            last_party_role = p_role
        if _REJECTION_DISMISSAL_RE.search(cl) and not wrapped:
            last_reject_idx = i
        elif (not wrapped) and (_ADOPTION_HOLDING_RE.search(cl) or (_COURT_HOLDING_RE.search(cl) and p_role is None)):
            # Count a standalone holding/adoption clause only if it isn't wrapped inside a party attribution.
            # If preceded by a party clause, require explicit adoption marker OR clean standalone `we hold that` sentence.
            if last_party_idx < i or _ADOPTION_HOLDING_RE.search(cl) or _COURT_HOLDING_RE.search(cl):
                last_adopt_idx = i

    # Case 1: Explicit rejection/distinguishing with no subsequent overriding adoption
    if last_reject_idx >= 0 and last_reject_idx > last_adopt_idx:
        if last_party_role in {"petitioner_arg", "respondent_arg", "client_assertion"} and not _QUOTED_OR_NOT_RELIED_RE.search(q):
            return last_party_role
        return "precedent_not_relied_on"

    # Case 2: Express standalone adoption/holding (including composite quotes adopting a prior counsel submission!)
    if last_adopt_idx >= 0 and last_adopt_idx >= last_party_idx:
        # Guard against a single sentence that quotes a party argument AND contains an embedded holding phrase without adoption
        if last_adopt_idx == last_party_idx and not _ADOPTION_HOLDING_RE.search(clauses[last_adopt_idx]):
            return last_party_role or "unknown"
        return "court_holding"

    # Case 3: Pure party/client/quoted submission (no standalone adoption)
    if last_party_role is not None:
        return last_party_role

    if _COURT_REASONING_RE.search(q):
        return "court_reasoning"

    # Fall back to tight surrounding context only when quote itself has no explicit cue
    ctx = (context or "").strip()
    if ctx:
        if _PARTY_PETITIONER_RE.search(ctx) and not _COURT_HOLDING_RE.search(ctx) and not _ADOPTION_HOLDING_RE.search(ctx):
            return "petitioner_arg"
        if _PARTY_RESPONDENT_RE.search(ctx) and not _COURT_HOLDING_RE.search(ctx) and not _ADOPTION_HOLDING_RE.search(ctx):
            return "respondent_arg"
        if _QUOTED_OR_NOT_RELIED_RE.search(ctx) and not _COURT_HOLDING_RE.search(ctx) and not _ADOPTION_HOLDING_RE.search(ctx):
            return "precedent_not_relied_on"
    return "unknown"


class EvidenceVerifier:
    def __init__(
        self,
        resources: CorpusResources,
        store: SQLiteStore | None = None,
        llm: MeteredLLMClient | None = None,
    ) -> None:
        self.resources = resources
        self.store = store
        self.llm = llm

    def _lookup_source(self, anchor: SourceAnchor, actor: ActorScope) -> tuple[str | None, str | None, list[str]]:
        errs: list[str] = []
        # Court record
        if anchor.source_version in {"clean_v1", "rag_plain", "rag_metadata"}:
            try:
                rec = self.resources.get_judgment(anchor.document_id, anchor.source_version)
                return rec["text"], rec["text_sha256"], errs
            except Exception as exc:
                errs.append(f"source_not_found:{exc}")
                return None, None, errs

        # Client / story record in SQLite store
        if self.store is None:
            errs.append("no_store_for_client_document")
            return None, None, errs
        try:
            doc = self.store.get_document(actor, anchor.document_id, anchor.source_version)
            ok, reason = can_read(actor, doc.matter, doc.visibility)
            if not ok:
                errs.append(f"acl_denied:{reason}")
                return None, None, errs
            return doc.text, doc.text_sha256, errs
        except Exception as exc:
            errs.append(f"client_source_error:{exc}")
            return None, None, errs

    def verify_layer1(self, anchor: SourceAnchor, actor: ActorScope) -> tuple[bool, list[str], str]:
        """Deterministic source, hash, version, offset, ACL, and non-`context_text` check."""
        reasons: list[str] = []
        if anchor.is_generated_context:
            reasons.append("generated_context_prefix_not_citable_evidence")
        if anchor.quote.lstrip().upper().startswith("DOCUMENT CONTEXT"):
            reasons.append("metadata_context_prefix_not_citable_evidence")

        full_text, actual_sha, lookup_errs = self._lookup_source(anchor, actor)
        reasons.extend(lookup_errs)
        if full_text is None:
            return False, reasons, ""

        if actual_sha != anchor.source_text_sha256:
            reasons.append(f"sha256_mismatch:expected={anchor.source_text_sha256[:12]}:actual={(actual_sha or '')[:12]}")

        if anchor.start is not None and anchor.end is not None:
            if not (0 <= anchor.start < anchor.end <= len(full_text)):
                reasons.append(f"offsets_out_of_bounds:[{anchor.start}:{anchor.end}]_len={len(full_text)}")
            else:
                extracted = full_text[anchor.start : anchor.end]
                if anchor.quote and extracted != anchor.quote:
                    reasons.append("exact_span_mismatch_possible_cross_version_offset")
                return (len(reasons) == 0), reasons, full_text

        if anchor.quote and anchor.quote not in full_text:
            reasons.append("quote_not_found_in_declared_source_version")
        return (len(reasons) == 0), reasons, full_text

    def _infer_rhetorical_role_signal(self, anchor: SourceAnchor) -> SpeakerRole:
        """Read `rhetorical_roles` unit as a non-authoritative signal for `clean_v1` spans."""
        if anchor.source_version != "clean_v1" or anchor.start is None:
            return anchor.speaker_role
        try:
            rr = self.resources.call_unit("rhetorical_roles", anchor.document_id)
        except (CapabilityUnavailableError, KeyError):
            return "unknown"
        for row in rr.get("data", []):
            rs, re_ = row.get("start"), row.get("end")
            if rs is not None and re_ is not None and rs <= anchor.start < re_:
                label = row.get("role_name") or row.get("label") or ""
                return _ROLE_MAP.get(label, "unknown")
        return "unknown"

    def _context_window(self, full_text: str, anchor: SourceAnchor, pad: int = 800) -> str:
        if anchor.start is not None and anchor.end is not None:
            lo = max(0, anchor.start - pad)
            hi = min(len(full_text), anchor.end + pad)
            return full_text[lo:hi]
        idx = full_text.find(anchor.quote) if anchor.quote else -1
        if idx >= 0:
            return full_text[max(0, idx - pad) : min(len(full_text), idx + len(anchor.quote) + pad)]
        return full_text[: 2 * pad]

    def verify_claim(
        self,
        *,
        claim_id: str,
        claim_text: str,
        anchor: SourceAnchor,
        actor: ActorScope,
        run_layer2: bool = True,
        tier: str = "T1_fast",
    ) -> VerificationVerdict:
        """Run Layer 1 deterministically, then optional Layer 2 semantic check over surrounding context."""
        l1_ok, l1_reasons, full_text = self.verify_layer1(anchor, actor)
        role_signal = self._infer_rhetorical_role_signal(anchor) if l1_ok else "unknown"

        verdict = VerificationVerdict(
            claim_id=claim_id,
            claim_text=claim_text,
            anchor=anchor,
            l1_passed=l1_ok,
            l1_reasons=l1_reasons,
            l2_speaker_role=role_signal,
            overall_status="insufficient_evidence",
        )
        if not l1_ok:
            verdict.overall_status = "integrity_failure"
            return verdict

        if not run_layer2:
            verdict.precedential_authority = _default_authority_for_role(role_signal)  # type: ignore[assignment]
            verdict.legal_relevance = "unknown"
            # Without L2 semantic check, never assert unqualified supporting_evidence!
            verdict.overall_status = "insufficient_evidence"
            return verdict

        if self.llm is None or not self.llm.config.is_llm_configured():
            verdict.l2_checked = False
            verdict.l2_rationale = "Layer-2 semantic check skipped: LLM not configured."
            verdict.overall_status = "insufficient_evidence"
            return verdict

        window = self._context_window(full_text, anchor, pad=900)
        doc_quals = extract_qualification_snippets(full_text, max_snippets=6)
        quals_outside = [q for q in doc_quals if q[:60] not in window]
        sys_prompt = (
            "You are a strict legal evidence verifier. Compare the CLAIM against the QUOTE and SURROUNDING CONTEXT ONLY. "
            "Do NOT rely on outside knowledge. Explicitly separate FOUR axes:\n"
            "1. speaker_role: court_holding|court_reasoning|statutory_rule|precedent_not_relied_on|petitioner_arg|respondent_arg|lower_court|dispositive_order_only|client_assertion|court_notice|unknown\n"
            "2. stance (evidence support): supports|contradicts|partially_supports|irrelevant|insufficient\n"
            "3. legal_relevance: direct|contextual|unrelated|unknown\n"
            "4. precedential_authority: ratio_or_holding|persuasive_or_reasoning|statutory_text|non_binding_submission|lower_court_decision|dispositive_only|unestablished\n"
            "CRITICAL: Do NOT label general reasoning, obiter dicta, statutory excerpts, party submissions, lower-court rulings, "
            "or bare dispositive orders as `ratio_or_holding`! Flag omitted qualifications or overstatements "
            "ONLY when a proviso/exception actually governs THIS claim's subject/proposition (ignore unrelated exceptions "
            "listed in `CANDIDATE_QUALIFICATIONS_OUTSIDE_WINDOW`). "
            "Respond ONLY as JSON with keys: stance, speaker_role, legal_relevance, precedential_authority, overstated (bool), missing_qualifications (list[str]), rationale (str)."
        )
        extra_quals = (
            "\nCANDIDATE_QUALIFICATIONS_OUTSIDE_WINDOW (check applicability to THIS claim before flagging):\n- " + "\n- ".join(quals_outside)
            if quals_outside else ""
        )
        user_prompt = (
            f"CLAIM: {claim_text}\n"
            f"RHETORICAL_ROLE_SIGNAL (non-binding aid): {role_signal}\n"
            f"QUOTE ({anchor.document_id}@{anchor.source_version}): {anchor.quote}\n"
            f"SURROUNDING_CONTEXT:\n{window}{extra_quals}"
        )
        resp = self.llm.complete(system_prompt=sys_prompt, user_prompt=user_prompt, tier=tier, json_mode=True, kind="verify_l2")
        try:
            raw_parsed = json.loads(resp.text)
            if not isinstance(raw_parsed, dict):
                raise ValueError("l2_response_must_be_json_object")
            assessed = Layer2Assessment.model_validate(raw_parsed)
            verdict.l2_checked = True
            verdict.l2_stance = assessed.stance
            verdict.l2_speaker_role = assessed.speaker_role
            verdict.legal_relevance = assessed.legal_relevance
            verdict.precedential_authority = assessed.precedential_authority
            # Hard guard 1 (P2-1): Deterministic quote-level speaker guardrail (0 extra LLM calls!).
            # Never allow a party submission, quoted counsel argument, or judicial reasoning quote
            # to be promoted into `court_holding` / `ratio_or_holding` by LLM error!
            det_quote_role = classify_legal_quote_category(anchor.quote, "")
            guard_note = ""
            if det_quote_role in {"petitioner_arg", "respondent_arg", "client_assertion", "precedent_not_relied_on", "court_reasoning"}:
                if verdict.l2_speaker_role == "court_holding" or verdict.precedential_authority == "ratio_or_holding":
                    verdict.l2_speaker_role = det_quote_role
                    verdict.precedential_authority = _default_authority_for_role(det_quote_role)  # type: ignore[assignment]
                    guard_note = f" [p2_guard:demoted_from_holding_to_{det_quote_role}]"
            # Hard guard 2: non-holding speaker roles can NEVER hold ratio_or_holding!
            if verdict.l2_speaker_role not in {"court_holding"} and verdict.precedential_authority == "ratio_or_holding":
                verdict.precedential_authority = _default_authority_for_role(verdict.l2_speaker_role)  # type: ignore[assignment]
            verdict.l2_overstated = assessed.overstated
            mq = list(assessed.missing_qualifications)
            # Hard guard 3 (P2-1): Preserve explicit inline qualification/exception cue when omitted from claim!
            q_match = _INLINE_QUAL_CUE_RE.search(anchor.quote or "")
            if q_match and verdict.l2_stance == "supports" and not mq:
                cue_l = q_match.group(1).lower()
                if cue_l not in (claim_text or "").lower():
                    mq.append(f"inline_qualification_cue:{cue_l}")
            verdict.l2_missing_qualifications = mq
            consistency_note = ""
            if (
                verdict.l2_speaker_role == "court_holding"
                and verdict.l2_stance == "contradicts"
                and verdict.precedential_authority == "persuasive_or_reasoning"
                and not re.search(r"\b(?:dicta|obiter|persuasive|reasoning|not\s+binding|distinguished)\b", assessed.rationale or "", re.I)
            ):
                consistency_note = " [consistency_warning:holding_contradicts_paired_with_persuasive_authority]"
            verdict.l2_rationale = assessed.rationale + guard_note + consistency_note
        except (ValidationError, Exception) as exc:
            verdict.l2_checked = False
            verdict.l2_stance = "unverified"
            verdict.l2_rationale = f"l2_schema_validation_failed:{str(exc)[:220]}"
            verdict.overall_status = "insufficient_evidence"
            return verdict

        # 6-category evidence classification (strictly separating support, contradiction, relevance, integrity & authority!)
        if verdict.l2_stance == "contradicts":
            verdict.overall_status = "counter_evidence"
        elif verdict.l2_stance == "irrelevant" or verdict.legal_relevance == "unrelated":
            verdict.overall_status = "irrelevant_evidence"
        elif verdict.l2_stance == "supports":
            strong_authority = verdict.precedential_authority in {"ratio_or_holding", "statutory_text"}
            if strong_authority and not verdict.l2_overstated and not verdict.l2_missing_qualifications:
                verdict.overall_status = "supporting_evidence"
            else:
                verdict.overall_status = "needs_qualification"
        elif verdict.l2_stance == "partially_supports":
            verdict.overall_status = "needs_qualification"
        else:
            verdict.overall_status = "insufficient_evidence"
        return verdict
