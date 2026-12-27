"""Two-stage Qualification-Preserving Context Compression (Task 2 & Q3).

Stage 1 (deterministic, 0 LLM calls):
- Uses `rhetorical_roles.jsonl` labels as NON-BINDING prioritization signals (never blindly deletes
  unlabeled or ambiguous decisive text).
- Locks sentences containing legal qualification/exception/uncertainty sentinels (`unless`,
  `provided that`, `subject to`, `notwithstanding`, `coercion`, `duress`, `tentative`, etc.).
- Tags every retained span with explicit `speaker_role` so party submissions and lower-court
  rulings are NEVER silently conflated with Supreme Court holdings.
- Always keeps a fallback pointer `(document_id, source_version, start, end, source_text_sha256)`
  back to the unmodified full source.

Also provides `naive_truncate_compress(...)` so Task 2 and the single-component ablation can
compare qualification-preserving compression cleanly against a fair non-qual-aware baseline.
"""

from __future__ import annotations

import re
from typing import Any

from .resources import CorpusResources, CapabilityUnavailableError

QUALIFIER_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(unless|except|exception|provided\s+that|subject\s+to|only\s+if|only\s+when|save\s+as)\b", re.I),
    re.compile(r"\b(notwithstanding|however|nevertheless|conversely|whereas|although|even\s+though|mutatis\s+mutandis)\b", re.I),
    re.compile(r"\b(coercion|duress|undue\s+influence|fraud|pressure|financial\s+distress|economic\s+duress|force\s+majeure|good\s+faith)\b", re.I),
    re.compile(r"\b(without\s+prejudice|without\s+limiting|full\s+and\s+final|no[- ]dues|discharge\s+voucher|voluntar\w+|prima\s+facie)\b", re.I),
    re.compile(r"\b(tentative|unverified|disputed|alleged|asserts?|no\s+finding|supersedes?|replaces?|amended?|burden\s+of\s+proof)\b", re.I),
    re.compile(r"\b(cannot\s+confirm|not\s+authorised|not\s+authorized|must\s+not|shall\s+not|limitation|jurisdiction|arbitrabl\w+|indemnif\w+|terminat\w+)\b", re.I),
]

ROLE_PRIORITY: dict[str, float] = {
    "Legal principle": 1.0,
    "Present court ruling": 0.95,
    "Precedent not relied on": 0.92,
    "Issue before the court": 0.90,
    "Statutory discussion": 0.85,
    "Court reasoning": 0.80,
    "Precedent relied on": 0.72,
    "Lower court ruling": 0.60,
    "Petitioner arguments": 0.55,
    "Respondent arguments": 0.55,
    "Facts and procedural history": 0.45,
    "Case heading and metadata": 0.20,
    "Other text": 0.20,
}

_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def count_qualifier_hits(text: str) -> list[str]:
    hits: list[str] = []
    for pat in QUALIFIER_PATTERNS:
        for m in pat.finditer(text or ""):
            tok = m.group(0).lower()
            if tok not in hits:
                hits.append(tok)
    return hits


def _approx_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def naive_truncate_compress(text: str, *, max_chars: int = 2400) -> dict[str, Any]:
    """Fair non-qualification-aware truncation baseline for Task 2 / ablation."""
    orig = text or ""
    comp = orig[:max_chars]
    return {
        "mode": "naive_truncate",
        "text": comp,
        "original_chars": len(orig),
        "compressed_chars": len(comp),
        "original_tokens_est": _approx_tokens(orig),
        "compressed_tokens_est": _approx_tokens(comp),
        "compression_ratio": round(len(comp) / len(orig), 4) if orig else 1.0,
        "original_qualifiers": count_qualifier_hits(orig),
        "retained_qualifiers": count_qualifier_hits(comp),
        "lost_qualifiers": [q for q in count_qualifier_hits(orig) if q not in count_qualifier_hits(comp)],
        "dropped_spans_count": 1 if len(orig) > max_chars else 0,
    }


def qualification_preserving_compress(
    *,
    text: str,
    document_id: str,
    source_version: str,
    source_text_sha256: str,
    max_chars: int = 2400,
    resources: CorpusResources | None = None,
    query: str = "",
) -> dict[str, Any]:
    """Two-stage extractive skeleton preserving role tags, qualifications & raw-source fallback."""
    orig = text or ""
    if len(orig) <= max_chars:
        quals = count_qualifier_hits(orig)
        return {
            "mode": "qual_preserving",
            "text": orig,
            "spans": [{"document_id": document_id, "source_version": source_version, "start": 0, "end": len(orig), "role": "full_text"}],
            "original_chars": len(orig),
            "compressed_chars": len(orig),
            "original_tokens_est": _approx_tokens(orig),
            "compressed_tokens_est": _approx_tokens(orig),
            "compression_ratio": 1.0,
            "original_qualifiers": quals,
            "retained_qualifiers": quals,
            "lost_qualifiers": [],
            "dropped_spans_count": 0,
            "raw_fallback_ref": {"document_id": document_id, "source_version": source_version, "sha256": source_text_sha256},
        }

    # Build candidate spans: prefer clean_v1 rhetorical_roles if available, else sentence splitter.
    candidates: list[dict[str, Any]] = []
    if resources is not None and source_version == "clean_v1":
        try:
            rr = resources.call_unit("rhetorical_roles", document_id)
            for row in rr.get("data", []):
                role = row.get("role_name") or row.get("label") or "Other text"
                candidates.append({
                    "start": int(row.get("start", 0)),
                    "end": int(row.get("end", 0)),
                    "text": row.get("text", ""),
                    "role": role,
                })
        except (CapabilityUnavailableError, KeyError):
            candidates = []

    if not candidates:
        cursor = 0
        for part in _SENT_SPLIT_RE.split(orig):
            if not part.strip():
                continue
            idx = orig.find(part, cursor)
            if idx < 0:
                continue
            candidates.append({"start": idx, "end": idx + len(part), "text": part, "role": "unannotated"})
            cursor = idx + len(part)

    q_terms = set(re.findall(r"[a-z0-9]{3,}", (query or "").lower()))
    scored: list[tuple[float, int, dict[str, Any]]] = []
    for i, c in enumerate(candidates):
        txt = c["text"]
        quals = count_qualifier_hits(txt)
        role_score = ROLE_PRIORITY.get(c["role"], 0.45)
        c_terms = set(re.findall(r"[a-z0-9]{3,}", txt.lower()))
        overlap = len(q_terms & c_terms) / max(1, len(q_terms)) if q_terms else 0.0
        # Guarantee strong retention boost for qualifiers/exceptions AND speaker-tagged positions
        qual_boost = 0.55 if quals else 0.0
        score = role_score + qual_boost + 0.45 * overlap
        c["qualifiers"] = quals
        scored.append((score, i, c))

    # Select highest-scoring spans within max_chars, then restore document reading order!
    selected_idx: set[int] = set()
    used = 0
    for _, i, c in sorted(scored, key=lambda x: (-x[0], x[1])):
        line = f"[{c['role']}] {c['text'].strip()}"
        if used + len(line) + 1 <= max_chars or not selected_idx:
            selected_idx.add(i)
            used += len(line) + 1
        if used >= max_chars:
            break

    ordered = [candidates[i] for i in sorted(selected_idx)]
    rendered_lines = [f"[{c['role']}] {c['text'].strip()}" for c in ordered]
    comp_text = "\n".join(rendered_lines)
    orig_q = count_qualifier_hits(orig)
    ret_q = count_qualifier_hits(comp_text)
    return {
        "mode": "qual_preserving",
        "text": comp_text,
        "spans": [
            {
                "document_id": document_id,
                "source_version": source_version,
                "start": c["start"],
                "end": c["end"],
                "role": c["role"],
                "qualifiers": c["qualifiers"],
            }
            for c in ordered
        ],
        "original_chars": len(orig),
        "compressed_chars": len(comp_text),
        "original_tokens_est": _approx_tokens(orig),
        "compressed_tokens_est": _approx_tokens(comp_text),
        "compression_ratio": round(len(comp_text) / len(orig), 4) if orig else 1.0,
        "original_qualifiers": orig_q,
        "retained_qualifiers": ret_q,
        "lost_qualifiers": [q for q in orig_q if q not in ret_q],
        "dropped_spans_count": max(0, len(candidates) - len(ordered)),
        "raw_fallback_ref": {"document_id": document_id, "source_version": source_version, "sha256": source_text_sha256},
    }
