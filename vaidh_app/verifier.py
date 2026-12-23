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
from typing import Any

from .acl import can_read
from .llm import MeteredLLMClient
from .resources import CorpusResources, CapabilityUnavailableError
from .schemas import ActorScope, SourceAnchor, SpeakerRole, VerificationVerdict
from .store import SQLiteStore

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
            verdict.is_binding_court_holding = role_signal in {"court_holding", "court_reasoning", "statutory_rule"}
            verdict.overall_status = "supporting_evidence" if verdict.is_binding_court_holding else "needs_qualification"
            return verdict

        if self.llm is None or not self.llm.config.is_llm_configured():
            verdict.l2_checked = False
            verdict.l2_rationale = "Layer-2 semantic check skipped: LLM not configured."
            verdict.overall_status = "insufficient_evidence"
            return verdict

        window = self._context_window(full_text, anchor, pad=900)
        sys_prompt = (
            "You are a strict legal evidence verifier. Compare the CLAIM against the QUOTE and SURROUNDING CONTEXT ONLY. "
            "Do NOT rely on outside knowledge. Distinguish court holdings/reasoning from party arguments, lower-court rulings, "
            "and bare dispositive orders (e.g. 'appeal allowed, suit dismissed' alone does NOT establish a general legal rule!). "
            "Flag exceptions or qualifications omitted by the claim. Respond ONLY as JSON with keys: "
            "stance (supports|contradicts|partially_supports|irrelevant|insufficient), "
            "speaker_role (court_holding|court_reasoning|statutory_rule|precedent_not_relied_on|petitioner_arg|respondent_arg|lower_court|dispositive_order_only|client_assertion|court_notice|unknown), "
            "overstated (bool), missing_qualifications (list of short strings), rationale (string)."
        )
        user_prompt = (
            f"CLAIM: {claim_text}\n"
            f"RHETORICAL_ROLE_SIGNAL (non-binding aid): {role_signal}\n"
            f"QUOTE ({anchor.document_id}@{anchor.source_version}): {anchor.quote}\n"
            f"SURROUNDING_CONTEXT:\n{window}"
        )
        resp = self.llm.complete(system_prompt=sys_prompt, user_prompt=user_prompt, tier=tier, json_mode=True, kind="verify_l2")
        try:
            parsed = json.loads(resp.text)
            verdict.l2_checked = True
            verdict.l2_stance = parsed.get("stance", "insufficient")
            verdict.l2_speaker_role = parsed.get("speaker_role", role_signal)
            verdict.l2_overstated = bool(parsed.get("overstated", False))
            verdict.l2_missing_qualifications = list(parsed.get("missing_qualifications", []))
            verdict.l2_rationale = str(parsed.get("rationale", ""))
        except Exception as exc:
            verdict.l2_checked = False
            verdict.l2_rationale = f"l2_json_parse_error:{exc}"
            verdict.overall_status = "insufficient_evidence"
            return verdict

        # Strict speaker-attribution rule: ONLY court_holding/court_reasoning/statutory_rule are binding!
        binding_roles = {"court_holding", "court_reasoning", "statutory_rule"}
        verdict.is_binding_court_holding = verdict.l2_speaker_role in binding_roles

        if verdict.l2_stance == "contradicts":
            # Valid counter-evidence stays available for competing-hypothesis reasoning!
            verdict.overall_status = "counter_evidence"
        elif verdict.l2_stance == "irrelevant":
            verdict.overall_status = "irrelevant_evidence"
        elif verdict.l2_stance == "supports":
            if verdict.is_binding_court_holding and not verdict.l2_overstated and not verdict.l2_missing_qualifications:
                verdict.overall_status = "supporting_evidence"
            else:
                # Non-binding speaker role (party submission / lower court / dispositive only) OR overstated/missing quals!
                verdict.overall_status = "needs_qualification"
        elif verdict.l2_stance == "partially_supports":
            verdict.overall_status = "needs_qualification"
        else:
            verdict.overall_status = "insufficient_evidence"
        return verdict
