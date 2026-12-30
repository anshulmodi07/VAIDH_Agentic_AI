"""Allowlist-based output provenance validator (P0-4 root architecture).

Core security invariants (ZERO denylist / ZERO existence-oracle):
- Builds the authorized active source inventory solely from trusted runtime state
  (`active_docs` + retrieved `research_hits`).
- Accepts source references ONLY when they resolve to exact canonical entries in that inventory.
- NEVER echoes arbitrary model-generated rejected identifiers, versions, matters, case variants,
  or decorated strings (`rejected:SECRET-PRIV`, `SECRET-PRIV (private)`, `secret-priv:v7`, etc.).
- Emits ONLY generic rejection category tokens:
  * `rejected:superseded_source` (only for permitted superseded docs already visible to actor)
  * `rejected:memory_reference` (for `memory:*` prefixes)
  * `rejected:unrecognized_or_unauthorized_source` (indistinguishable bucket — zero existence oracle!)
- Strips unsupported/unauthorized entries from BOTH `normalized_facts` AND flat `facts`.
- Downgrades `verified` facts lacking any `source_doc_id` to `uncertain`.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .acl import can_read
from .schemas import ActorScope
from .store import SQLiteStore

REJECTED_SUPERSEDED = "rejected:superseded_source"
REJECTED_MEMORY = "rejected:memory_reference"
REJECTED_UNRECOGNIZED_OR_UNAUTH = "rejected:unrecognized_or_unauthorized_source"

ALLOWED_REJECTION_CATEGORIES: frozenset[str] = frozenset({
    REJECTED_SUPERSEDED,
    REJECTED_MEMORY,
    REJECTED_UNRECOGNIZED_OR_UNAUTH,
})

REJECTION_CATEGORY_DESCRIPTIONS: dict[str, str] = {
    REJECTED_SUPERSEDED: "superseded_or_inactive_source",
    REJECTED_MEMORY: "memory_reference_not_primary_evidence",
    REJECTED_UNRECOGNIZED_OR_UNAUTH: "source_not_in_authorized_active_inventory",
}

RefStatus = Literal["valid_active", "superseded", "memory_ref", "unrecognized_or_unauthorized"]


class ProvenanceValidationResult(BaseModel):
    evidence_ids: list[str] = Field(default_factory=list)
    counter_evidence_ids: list[str] = Field(default_factory=list)
    rejected_evidence_ids: list[str] = Field(default_factory=list)
    normalized_facts: dict[str, dict[str, Any]] = Field(default_factory=dict)
    facts: dict[str, Any] = Field(default_factory=dict)
    provenance_errors: list[str] = Field(default_factory=list)
    rejected_count: int = 0


def _add_unique(lst: list[str], val: str) -> None:
    if val and val not in lst:
        lst.append(val)


def _resolve_against_allowlist(
    raw_ref: str,
    *,
    active_ver_map: dict[str, set[str]],
    permitted_sup_exact: set[str],
    permitted_sup_base: set[str],
) -> tuple[RefStatus, str]:
    """Pure allowlist check (ZERO SQLite oracle, case-sensitive exact accept only)."""
    s = str(raw_ref or "").strip()
    if not s:
        return "unrecognized_or_unauthorized", REJECTED_UNRECOGNIZED_OR_UNAUTH
    if s == REJECTED_MEMORY or s.startswith("memory:"):
        return "memory_ref", REJECTED_MEMORY
    if s == REJECTED_SUPERSEDED:
        return "superseded", REJECTED_SUPERSEDED
    if s == REJECTED_UNRECOGNIZED_OR_UNAUTH:
        return "unrecognized_or_unauthorized", REJECTED_UNRECOGNIZED_OR_UNAUTH

    if ":" in s:
        base, ver = s.split(":", 1)
        if base in active_ver_map and ver in active_ver_map[base]:
            return "valid_active", base
        if f"{base}:{ver}" in permitted_sup_exact:
            return "superseded", REJECTED_SUPERSEDED
        return "unrecognized_or_unauthorized", REJECTED_UNRECOGNIZED_OR_UNAUTH

    if s in active_ver_map:
        return "valid_active", s
    if s in permitted_sup_base:
        return "superseded", REJECTED_SUPERSEDED
    return "unrecognized_or_unauthorized", REJECTED_UNRECOGNIZED_OR_UNAUTH


def validate_output_provenance(
    *,
    out: dict[str, Any],
    actor: ActorScope,
    store: SQLiteStore | None,
    active_docs: list[dict[str, Any]],
    superseded_docs: list[dict[str, Any]],
    research_hits: list[dict[str, Any]],
) -> ProvenanceValidationResult:
    """Allowlist-based provenance validation across ALL output structures with zero identifier echo."""
    # Build trusted allowlist strictly from ACL-permitted active documents via `store.list_documents(actor)`
    # (never queries unauthorized rows; never assumes missing dict `visibility` == team_internal!).
    active_ver_map: dict[str, set[str]] = {}
    if store is not None:
        for d_obj in store.list_documents(actor, include_superseded=False):
            active_ver_map.setdefault(str(d_obj.document_id), set()).add(str(d_obj.version))
    else:
        for d_act in active_docs:
            d_vis = str(d_act.get("visibility") or "lawyer_private")
            d_mat = d_act.get("matter", actor.matter)
            ok, _ = can_read(actor, d_mat, d_vis)
            if not ok:
                continue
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
    rej_count = 0

    def _check(ref: str) -> tuple[RefStatus, str]:
        return _resolve_against_allowlist(
            ref,
            active_ver_map=active_ver_map,
            permitted_sup_exact=permitted_sup_exact,
            permitted_sup_base=permitted_sup_base,
        )

    # 1. Validate evidence_ids and counter_evidence_ids strictly against allowlist
    def _validate_list(raw_ids: list[Any]) -> list[str]:
        nonlocal rej_count
        clean: list[str] = []
        for item in raw_ids:
            status, out_val = _check(str(item or ""))
            if status == "valid_active":
                _add_unique(clean, out_val)
            else:
                rej_count += 1
                _add_unique(rej_acc, out_val)
        return clean

    clean_ev = _validate_list(list(out.get("evidence_ids") or []))
    clean_cev = _validate_list(list(out.get("counter_evidence_ids") or []))

    # 2. Sanitize pre-existing LLM-supplied rejected_evidence_ids (ZERO echo for unauthorized/unknown IDs!).
    # Preserve exact canonical ID ONLY when it is strictly inside the actor's already-authorized active
    # inventory AND not cited in evidence_ids/counter_evidence_ids (e.g., active rule evaluated & refuted).
    for raw_r in (out.get("rejected_evidence_ids") or []):
        status, cat = _check(str(raw_r or ""))
        if status == "valid_active":
            if cat not in clean_ev and cat not in clean_cev:
                _add_unique(rej_acc, cat)
            else:
                _add_unique(rej_acc, REJECTED_UNRECOGNIZED_OR_UNAUTH)
        else:
            _add_unique(rej_acc, cat)
        rej_count += 1

    # 3. Validate normalized_facts[*] strictly against allowlist; strip invalid from BOTH dicts!
    raw_nf = out.get("normalized_facts") or {}
    clean_nf: dict[str, dict[str, Any]] = {}
    clean_facts: dict[str, Any] = dict(out.get("facts") or {})

    if isinstance(raw_nf, dict):
        for fact_key, entry in raw_nf.items():
            fk = str(fact_key)
            if not isinstance(entry, dict):
                clean_facts.pop(fk, None)
                prov_errors.append(f"fact_provenance_malformed:{fk}")
                continue
            e_copy = dict(entry)
            src_doc = str(e_copy.get("source_doc_id") or "").strip()
            src_ver = str(e_copy.get("source_version") or "").strip()
            f_status = str(e_copy.get("status") or "uncertain")

            if not src_doc:
                if f_status == "verified":
                    e_copy["status"] = "uncertain"
                    prov_errors.append(f"unverified_fact_missing_source:{fk}")
                clean_nf[fk] = e_copy
                continue

            combined = f"{src_doc}:{src_ver}" if src_ver else src_doc
            status, out_val = _check(combined)
            if status == "valid_active":
                e_copy["source_doc_id"] = out_val
                clean_nf[fk] = e_copy
            else:
                rej_count += 1
                clean_facts.pop(fk, None)
                _add_unique(rej_acc, out_val)
                prov_errors.append(f"fact_source_rejected:{fk}:{out_val}")

    return ProvenanceValidationResult(
        evidence_ids=clean_ev,
        counter_evidence_ids=clean_cev,
        rejected_evidence_ids=rej_acc,
        normalized_facts=clean_nf,
        facts=clean_facts,
        provenance_errors=prov_errors,
        rejected_count=rej_count,
    )
