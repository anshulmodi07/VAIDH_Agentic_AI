"""Centralized output provenance validator (P0-4 root remediation).

Validates ALL output citation/source structures through ONE single authority:
- `evidence_ids`
- `counter_evidence_ids`
- `rejected_evidence_ids` (sanitized against unauthorized ID leakage!)
- `normalized_facts[*]` (checks `source_doc_id` + `source_version` + `status`)
- `facts` (strips values tied to unauthorized `normalized_facts` entries!)

Hard security invariants:
- Checks existence, ACL (`can_read`), matter scope, and active version against BOTH the active
  context bundle AND the authoritative SQLite store.
- Unsupported facts (`verified` with missing/invalid provenance) MUST NEVER remain `verified`.
- Unauthorized source content, versions, matters, AND identifiers MUST NEVER be exposed through
  rejection metadata (`rejected_evidence_ids`, `schema_validation_errors`, or web `rejection_reasons`).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .acl import can_read
from .schemas import ActorScope
from .store import SQLiteStore

REDACTED_UNAUTHORIZED_SOURCE = "redacted:unauthorized_source"

RefStatus = Literal[
    "valid_active",
    "superseded",
    "unauthorized",
    "memory_ref",
    "unknown_version",
    "missing_or_hallucinated",
]


class ProvenanceValidationResult(BaseModel):
    evidence_ids: list[str] = Field(default_factory=list)
    counter_evidence_ids: list[str] = Field(default_factory=list)
    rejected_evidence_ids: list[str] = Field(default_factory=list)
    normalized_facts: dict[str, dict[str, Any]] = Field(default_factory=dict)
    facts: dict[str, Any] = Field(default_factory=dict)
    provenance_errors: list[str] = Field(default_factory=list)
    unauthorized_redacted_count: int = 0


def _classify_source_ref(
    raw_ref: str,
    *,
    actor: ActorScope,
    store: SQLiteStore,
    active_ver_map: dict[str, set[str]],
    permitted_superseded_exact: set[str],
    permitted_superseded_base_only: set[str],
) -> tuple[RefStatus, str]:
    """Classify one source reference against active context AND authoritative SQLite ACL/matter state.

    Returns `(status, canonical_id_or_redacted_marker)`.
    """
    s = str(raw_ref or "").strip()
    if not s:
        return "missing_or_hallucinated", ""
    if s == REDACTED_UNAUTHORIZED_SOURCE:
        return "unauthorized", REDACTED_UNAUTHORIZED_SOURCE
    if s.startswith("memory:"):
        return "memory_ref", s

    has_ver = ":" in s
    base, ver = (s.split(":", 1) if has_ver else (s, ""))

    # 1. Check active ACL-permitted context (matter active docs + retrieved public research hits)
    if base in active_ver_map:
        if not has_ver or ver in active_ver_map[base]:
            return "valid_active", base
        # Specified version is NOT active — check whether it's permitted superseded, unauthorized, or invented
        if f"{base}:{ver}" in permitted_superseded_exact:
            return "superseded", s
        rows = store.conn.execute(
            "SELECT matter, visibility FROM documents WHERE document_id = ? AND version = ?",
            (base, ver),
        ).fetchall()
        for r_matter, r_vis in rows:
            ok, _ = can_read(actor, r_matter, r_vis)
            if not ok:
                return "unauthorized", REDACTED_UNAUTHORIZED_SOURCE
        if rows:
            return "superseded", s
        return "unknown_version", s

    # 2. Check permitted superseded documents already within actor's read scope
    if s in permitted_superseded_exact or (not has_ver and base in permitted_superseded_base_only):
        return "superseded", s

    # 3. Check authoritative SQLite store for unauthorized existence (private / cross-matter!)
    #    NEVER leak matter, visibility, version, or raw identifier when ACL denies read!
    if has_ver:
        rows = store.conn.execute(
            "SELECT matter, visibility FROM documents WHERE document_id = ? AND version = ?",
            (base, ver),
        ).fetchall()
        if not rows:
            rows = store.conn.execute(
                "SELECT matter, visibility FROM documents WHERE document_id = ?",
                (base,),
            ).fetchall()
    else:
        rows = store.conn.execute(
            "SELECT matter, visibility FROM documents WHERE document_id = ?",
            (base,),
        ).fetchall()

    for r_matter, r_vis in rows:
        ok, _ = can_read(actor, r_matter, r_vis)
        if not ok:
            return "unauthorized", REDACTED_UNAUTHORIZED_SOURCE
    if rows:
        # Exists and readable by actor, yet absent from active_ver_map -> superseded/inactive version!
        return "superseded", s

    return "missing_or_hallucinated", s


def _add_unique(lst: list[str], val: str) -> None:
    if val and val not in lst:
        lst.append(val)


def validate_output_provenance(
    *,
    out: dict[str, Any],
    actor: ActorScope,
    store: SQLiteStore,
    active_docs: list[dict[str, Any]],
    superseded_docs: list[dict[str, Any]],
    research_hits: list[dict[str, Any]],
) -> ProvenanceValidationResult:
    """Centralized provenance, ACL, matter, and active-version enforcement over ALL output fields."""
    active_ver_map: dict[str, set[str]] = {}
    for d_act in active_docs:
        did = str(d_act.get("document_id") or "")
        ver = str(d_act.get("version") or "")
        if did:
            active_ver_map.setdefault(did, set()).add(ver)
    for rh in research_hits:
        rdid = str(rh.get("document_id") or "")
        if rdid:
            active_ver_map.setdefault(rdid, set()).add(str(rh.get("source_version") or "clean_v1"))

    permitted_sup_exact: set[str] = set()
    permitted_sup_base: set[str] = set()
    for d_sup in superseded_docs:
        sdid = str(d_sup.get("document_id") or "")
        sver = str(d_sup.get("version") or "")
        svis = str(d_sup.get("visibility") or "lawyer_private")
        smat = d_sup.get("matter", actor.matter)
        ok, _ = can_read(actor, smat, svis)
        if sdid and ok:
            permitted_sup_exact.add(f"{sdid}:{sver}")
            if sdid not in active_ver_map:
                permitted_sup_base.add(sdid)

    rej_acc: list[str] = []
    prov_errors: list[str] = []
    unauth_count = 0

    def _classify(ref: str) -> tuple[RefStatus, str]:
        return _classify_source_ref(
            ref,
            actor=actor,
            store=store,
            active_ver_map=active_ver_map,
            permitted_superseded_exact=permitted_sup_exact,
            permitted_superseded_base_only=permitted_sup_base,
        )

    # 1. Sanitize pre-existing LLM-supplied rejected_evidence_ids (redact unauthorized identifiers!)
    for raw_r in (out.get("rejected_evidence_ids") or []):
        rs = str(raw_r or "").strip()
        if not rs:
            continue
        status, marker = _classify(rs)
        if status == "unauthorized":
            unauth_count += 1
            _add_unique(rej_acc, REDACTED_UNAUTHORIZED_SOURCE)
        else:
            _add_unique(rej_acc, rs)

    # 2. Validate evidence_ids and counter_evidence_ids
    def _validate_id_list(raw_ids: list[Any]) -> list[str]:
        nonlocal unauth_count
        clean: list[str] = []
        for item in raw_ids:
            rs = str(item or "").strip()
            if not rs:
                continue
            status, marker = _classify(rs)
            if status == "valid_active":
                _add_unique(clean, marker)
            elif status == "unauthorized":
                unauth_count += 1
                _add_unique(rej_acc, REDACTED_UNAUTHORIZED_SOURCE)
            else:
                _add_unique(rej_acc, marker)
        return clean

    clean_ev = _validate_id_list(list(out.get("evidence_ids") or []))
    clean_cev = _validate_id_list(list(out.get("counter_evidence_ids") or []))

    # 3. Validate normalized_facts[*] provenance & verification status!
    raw_nf = out.get("normalized_facts") or {}
    clean_nf: dict[str, dict[str, Any]] = {}
    clean_facts: dict[str, Any] = dict(out.get("facts") or {})

    if isinstance(raw_nf, dict):
        for fact_key, entry in raw_nf.items():
            fk = str(fact_key)
            if not isinstance(entry, dict):
                prov_errors.append(f"fact_provenance_malformed:{fk}")
                continue
            e_copy = dict(entry)
            src_doc = str(e_copy.get("source_doc_id") or "").strip()
            src_ver = str(e_copy.get("source_version") or "").strip()
            f_status = str(e_copy.get("status") or "uncertain")

            if not src_doc:
                # Unsupported fact MUST NOT remain marked as verified!
                if f_status == "verified":
                    e_copy["status"] = "uncertain"
                    prov_errors.append(f"unverified_fact_missing_source:{fk}")
                clean_nf[fk] = e_copy
                continue

            combined_ref = f"{src_doc}:{src_ver}" if src_ver else src_doc
            status, marker = _classify(combined_ref)
            if status == "valid_active":
                # Canonicalize active doc_id; preserve active version if matched
                e_copy["source_doc_id"] = marker
                clean_nf[fk] = e_copy
            elif status == "unauthorized":
                unauth_count += 1
                # Strip ENTIRE fact entry from normalized_facts AND flat facts (zero content/ID leak!)
                clean_facts.pop(fk, None)
                _add_unique(rej_acc, REDACTED_UNAUTHORIZED_SOURCE)
                prov_errors.append(f"fact_source_rejected:{fk}:unauthorized")
            else:
                # Superseded, memory ref, unknown version, or hallucinated source:
                # Remove invalid provenance entry & never leave unsupported claim represented as verified!
                _add_unique(rej_acc, marker)
                prov_errors.append(f"fact_source_rejected:{fk}:{status}")

    return ProvenanceValidationResult(
        evidence_ids=clean_ev,
        counter_evidence_ids=clean_cev,
        rejected_evidence_ids=rej_acc,
        normalized_facts=clean_nf,
        facts=clean_facts,
        provenance_errors=prov_errors,
        unauthorized_redacted_count=unauth_count,
    )
