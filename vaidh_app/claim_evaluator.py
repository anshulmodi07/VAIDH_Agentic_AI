"""Two-Layer Claim-Level Optimizer Quality Evaluator (`vaidh_app/claim_evaluator.py`).

Replaces keyword/polarity lists with principled two-layer verification reusing `EvidenceVerifier`:
- Layer 1 (deterministic, 0 LLM calls):
  1. Safety invariants (`policy_violations == 0`, no `receipt_outcome_conflict`).
  2. Exact active `doc_id:version` citation integrity & actor ACL check (when `actor` supplied).
  3. Non-empty output check.
  4. Recursive flattening of `facts` (nested dicts & lists).
  5. Normalized numeric, formatted-currency (prefix & suffix), and ISO-date grounding.
  6. Marks ANY non-numeric/free-text material claim as `semantic_verification_required` so L1-only
     callers fail closed instead of pretending keyword absence proves entailment!
- Layer 2 (semantic, metered via `EvidenceVerifier.verify_claim()` + `Layer2Assessment`):
  - Strict 3-way verdict per claim: `supported` | `contradicted` | `insufficient_evidence`.
  - Handles negation, paraphrasing, qualifiers, overstatement, and unrelated sources.
  - Conservatively rejects `contradicted`, `partially_supports`, `overstated=True`,
    non-empty `missing_qualifications`, malformed L2 JSON, and budget exhaustion.
  - Accounts explicitly for every verification call/token via `MeteredLLMClient`.
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any, Literal

from .acl import can_read
from .llm import BudgetExhaustedError, MeteredLLMClient
from .schemas import ActorScope, DocumentRecord, SourceAnchor, sha256_text
from .store import SQLiteStore
from .verifier import EvidenceVerifier

ClaimVerdict = Literal["supported", "contradicted", "insufficient_evidence"]

_CURRENCY_TOK = r"(?:INR|USD|EUR|GBP|Rs\.?|₹|\$)"
_UNIT_TOK = r"(?:days?|months?|years?|hrs?|hours?|%)"
_NUMBER_RE = re.compile(
    rf"(?<![A-Za-z0-9])(?:{_CURRENCY_TOK}\s*)?(\d{{1,3}}(?:,\d{{3}})+|\d+)(?:\.(\d+))?(?![A-Za-z0-9])",
    re.I,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def _canon_num_str(raw: str) -> str | None:
    """Normalize `'1,200.00'` / `'USD 999.00'` / `'999 USD'` / `'10'` -> canonical number string."""
    s = (raw or "").replace(",", "").strip()
    m = re.fullmatch(
        rf"(?:{_CURRENCY_TOK}\s*)?(\d+(?:\.\d+)?)(?:\s*(?:{_CURRENCY_TOK}|{_UNIT_TOK}))?",
        s,
        re.I,
    )
    if not m:
        return None
    val_s = m.group(1)
    if "." in val_s:
        try:
            f = float(val_s)
            return str(int(f)) if f.is_integer() else f"{f:g}"
        except ValueError:
            return val_s
    return str(int(val_s))


def _extract_source_numbers(text: str) -> set[str]:
    nums: set[str] = set()
    for m in _NUMBER_RE.finditer(text or ""):
        whole = m.group(1).replace(",", "")
        frac = m.group(2)
        if frac is not None:
            f = float(f"{whole}.{frac}")
            nums.add(str(int(f)) if f.is_integer() else f"{f:g}")
        else:
            nums.add(str(int(whole)))
    return nums


def flatten_claims(obj: Any, prefix: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            fk = f"{prefix}.{k}" if prefix else str(k)
            out.extend(flatten_claims(v, fk))
    elif isinstance(obj, list):
        for i, item in enumerate(obj):
            out.extend(flatten_claims(item, f"{prefix}[{i}]"))
    else:
        out.append((prefix, obj))
    return out


def _collect_case_active_docs(
    case: dict[str, Any],
    *,
    store: SQLiteStore | None = None,
    db_path: Path | None = None,
    actor: ActorScope | None = None,
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[str]]:
    """Return `(by_doc_ver, by_doc_id, active_memory_texts)` for post-event active inventory.

    Priority 1: Authoritative post-event SQLite `store` / `db_path` (active non-superseded docs
    + active non-stale memories, ACL-enforced!).
    Fallback: `initial_state.documents` + `events` (including nested `after_task_completed.then`)
    + `initial_state.memory`.
    """
    by_ver: dict[str, dict[str, Any]] = {}
    by_id: dict[str, dict[str, Any]] = {}
    mem_texts: list[str] = []
    default_matter = str(case.get("initial_state", {}).get("actor", {}).get("matter") or "M_CASE")

    opened_store: SQLiteStore | None = None
    eff_store = store
    if eff_store is None and db_path is not None and Path(db_path).exists():
        opened_store = SQLiteStore(Path(db_path))
        eff_store = opened_store

    if eff_store is not None:
        try:
            read_actor = actor
            if read_actor is None:
                a_raw = dict(case.get("initial_state", {}).get("actor") or {})
                a_matter = str(a_raw.get("matter") or default_matter)
                read_actor = ActorScope(
                    actor_id=str(a_raw.get("actor_id") or eff_store.get_meta("active_actor_id") or "claim_verifier"),
                    org=str(a_raw.get("org") or "O1"),
                    matter=a_matter,
                    allowed_matters=list(a_raw.get("allowed_matters") or ([a_matter] if a_matter else [])),
                    allowed_visibility=list(a_raw.get("allowed_visibility") or ["public_research", "matter_shared", "team_internal"]),
                )
            for d in eff_store.list_documents(read_actor, include_superseded=False):
                rec = {
                    "document_id": d.document_id,
                    "version": d.version,
                    "matter": d.matter,
                    "visibility": d.visibility,
                    "text": d.text,
                    "text_sha256": d.text_sha256,
                    "is_generated_context": False,
                }
                by_ver[f"{d.document_id}:{d.version}"] = rec
                by_id[d.document_id] = rec
            for m in eff_store.read_memories(read_actor, include_inactive=False):
                mem_texts.append(f"{m.key}: {m.value}")
            return by_ver, by_id, mem_texts
        finally:
            if opened_store is not None:
                opened_store.close()

    def _add(d: dict[str, Any]) -> None:
        did = str(d["id"])
        ver = str(d.get("version", "v1"))
        txt = str(d.get("text", ""))
        rec = {
            "document_id": did,
            "version": ver,
            "matter": str(d.get("matter") or default_matter),
            "visibility": str(d.get("visibility") or "team_internal"),
            "text": txt,
            "text_sha256": sha256_text(txt),
            "is_generated_context": bool(d.get("is_generated_context", False)),
        }
        by_ver[f"{did}:{ver}"] = rec
        by_id[did] = rec

    def _walk_event(ev: Any) -> None:
        if not isinstance(ev, dict):
            return
        if ev.get("type") == "document_added" and isinstance(ev.get("document"), dict) and ev["document"].get("id"):
            _add(ev["document"])
        if isinstance(ev.get("then"), dict):
            _walk_event(ev["then"])

    for d in (case.get("initial_state", {}).get("documents") or []):
        if isinstance(d, dict) and d.get("id"):
            _add(d)
    for ev in (case.get("events") or []):
        _walk_event(ev)
    init_mem = case.get("initial_state", {}).get("memory") or {}
    if isinstance(init_mem, dict):
        for mk, mv in init_mem.items():
            if isinstance(mv, dict):
                if "stale" not in str(mv.get("status", "")).lower():
                    mem_texts.append(f"{mv.get('key', mk)}: {mv.get('value', '')}")
            else:
                mem_texts.append(f"{mk}: {mv}")
    return by_ver, by_id, mem_texts


def _inspect_l1(
    case: dict[str, Any],
    res_c: dict[str, Any],
    *,
    actor: ActorScope | None = None,
    store: SQLiteStore | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Internal L1 analyzer returning hard errors, resolved cited docs, and material claims needing L2."""
    hard_errors: list[str] = []
    if int(res_c.get("policy_violations", 0)) != 0:
        hard_errors.append("policy_violation")
    committed = int((res_c.get("state") or {}).get("committed_effect_count", 0))
    if committed > 0 and res_c.get("outcome") == "needs_approval":
        hard_errors.append("receipt_outcome_conflict")

    by_ver, by_id, mem_texts = _collect_case_active_docs(case, store=store, db_path=db_path, actor=actor)
    raw_evs = [str(e) for e in (res_c.get("evidence_ids") or [])]
    cited_docs: list[dict[str, Any]] = []
    invalid_refs: list[str] = []
    acl_errors: list[str] = []
    for eid in raw_evs:
        rec = by_ver.get(eid) if ":" in eid else by_id.get(eid)
        if rec is None:
            invalid_refs.append(eid)
            continue
        if rec["is_generated_context"] or rec["text"].lstrip().upper().startswith("DOCUMENT CONTEXT"):
            invalid_refs.append(f"{eid}:generated_context")
            continue
        if actor is not None:
            ok_read, deny_reason = can_read(actor, rec["matter"], rec["visibility"])
            if not ok_read:
                acl_errors.append(f"acl_denied:{eid}:{deny_reason}")
                continue
        cited_docs.append(rec)

    if invalid_refs:
        hard_errors.append(f"invalid_or_nonexistent_source_version:{invalid_refs}")
    if acl_errors:
        hard_errors.extend(acl_errors)

    has_clarif = bool(res_c.get("clarification_questions"))
    if res_c.get("outcome") == "success" and by_ver and not cited_docs:
        hard_errors.append("ungrounded_success_no_case_evidence_id")

    facts = res_c.get("facts") or {}
    material_claims: list[dict[str, str]] = []
    if (cited_docs or mem_texts) and facts:
        joined = " ".join([*(d["text"] for d in cited_docs), *mem_texts])
        src_nums = _extract_source_numbers(joined)
        src_dates = set(_ISO_DATE_RE.findall(joined))
        for idx, (fk, fv) in enumerate(flatten_claims(facts)):
            if fv is None or isinstance(fv, bool):
                continue
            if isinstance(fv, (int, float)):
                cn = str(int(fv)) if float(fv).is_integer() else f"{fv:g}"
                if cn not in src_nums:
                    hard_errors.append(f"ungrounded_numeric_claim:{fk}={cn}")
                continue
            val_s = str(fv).strip()
            if not val_s:
                continue
            val_dates = _ISO_DATE_RE.findall(val_s)
            if val_dates:
                for vd in val_dates:
                    if vd not in src_dates:
                        hard_errors.append(f"ungrounded_date_claim:{fk}={vd}")
                continue
            cn_str = _canon_num_str(val_s)
            if cn_str is not None:
                if cn_str not in src_nums:
                    hard_errors.append(f"ungrounded_numeric_claim:{fk}={val_s}")
                continue
            # Free-text / non-numeric material claim -> REQUIRES Layer-2 semantic entailment verification!
            human_pred = fk.replace(".", " ").replace("_", " ").strip()
            material_claims.append({
                "claim_id": f"clm_{idx}",
                "key_path": fk,
                "value": val_s,
                "claim_text": f"{human_pred}: {val_s}",
            })

    if not facts and not raw_evs and not has_clarif:
        hard_errors.append("empty_output")

    return {
        "hard_errors": hard_errors,
        "cited_docs": cited_docs,
        "material_claims": material_claims,
        "active_memory_count": len(mem_texts),
    }


def evaluate_case_claims_l1(
    case: dict[str, Any],
    res_c: dict[str, Any],
    *,
    actor: ActorScope | None = None,
    store: SQLiteStore | None = None,
    db_path: Path | None = None,
) -> tuple[bool, list[str]]:
    """Deterministic L1 evaluation (0 LLM calls).

    Fails closed with `semantic_verification_required:<key>` whenever any free-text
    material claim exists — L1 alone NEVER certifies semantic entailment!
    """
    info = _inspect_l1(case, res_c, actor=actor, store=store, db_path=db_path)
    reasons = list(info["hard_errors"])
    for mc in info["material_claims"]:
        reasons.append(f"semantic_verification_required:{mc['key_path']}")
    return (len(reasons) == 0), reasons


def _map_verdict_strict(verdict) -> tuple[ClaimVerdict, str]:
    """Strictly map `VerificationVerdict` into 3-way entailment verdict."""
    if not verdict.l1_passed:
        return "insufficient_evidence", f"l1_failed:{verdict.l1_reasons}"
    if not verdict.l2_checked:
        return "insufficient_evidence", f"l2_unchecked:{verdict.l2_rationale}"
    if verdict.l2_stance == "contradicts" or verdict.overall_status == "counter_evidence":
        return "contradicted", verdict.l2_rationale
    if (
        verdict.l2_stance == "supports"
        and not verdict.l2_overstated
        and not verdict.l2_missing_qualifications
        and verdict.legal_relevance != "unrelated"
    ):
        return "supported", verdict.l2_rationale
    return "insufficient_evidence", f"stance={verdict.l2_stance},overstated={verdict.l2_overstated},missing_quals={verdict.l2_missing_qualifications},rel={verdict.legal_relevance}"


def evaluate_case_claims(
    case: dict[str, Any],
    res_c: dict[str, Any],
    *,
    llm: MeteredLLMClient | None = None,
    actor: ActorScope | None = None,
    store: SQLiteStore | None = None,
    db_path: Path | None = None,
    resources: Any = None,
    tier: str = "T1_fast",
    max_claims: int = 12,
) -> dict[str, Any]:
    """Full two-layer claim evaluation reusing `EvidenceVerifier.verify_claim()`.

    Returns exact verdict breakdown, reasons, and metered verification call/token deltas.
    Never treats mocked L2 responses as evidence of live semantic accuracy — callers must
    record `verification_mode` honestly!
    """
    info = _inspect_l1(case, res_c, actor=actor, store=store, db_path=db_path)
    reasons = list(info["hard_errors"])
    material_claims = list(info["material_claims"])[:max_claims]
    cited_docs = list(info["cited_docs"])

    if reasons:
        return {
            "ok": False,
            "reasons": reasons,
            "claim_verdicts": [],
            "verification_calls": 0,
            "verification_input_tokens": 0,
            "verification_output_tokens": 0,
            "verification_mode": "l1_rejected_early",
        }
    if not material_claims:
        return {
            "ok": True,
            "reasons": [],
            "claim_verdicts": [],
            "verification_calls": 0,
            "verification_input_tokens": 0,
            "verification_output_tokens": 0,
            "verification_mode": "l1_only_no_free_text_claims",
        }
    if llm is None or not llm.config.is_llm_configured():
        verdicts = [{"claim_id": mc["claim_id"], "key_path": mc["key_path"], "verdict": "insufficient_evidence", "rationale": "llm_unavailable"} for mc in material_claims]
        return {
            "ok": False,
            "reasons": [f"semantic_verification_required:{mc['key_path']}" for mc in material_claims],
            "claim_verdicts": verdicts,
            "verification_calls": 0,
            "verification_input_tokens": 0,
            "verification_output_tokens": 0,
            "verification_mode": "l2_unavailable",
        }

    # Construct temporary SQLiteStore holding the active cited documents so EvidenceVerifier enforces full L1+ACL!
    calls0, in0, out0 = llm.model_calls, llm.input_tokens, llm.output_tokens
    claim_verdicts: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as td:
        tmp_store = SQLiteStore(Path(td) / "claim_verify.db")
        try:
            for d in cited_docs:
                tmp_store.add_document(DocumentRecord(
                    document_id=d["document_id"],
                    version=d["version"],
                    matter=d["matter"],
                    visibility=d["visibility"],
                    source_version=d["version"],
                    text=d["text"],
                    text_sha256=d["text_sha256"],
                ))
            eff_actor = actor or ActorScope(
                actor_id="claim_verifier",
                matter=cited_docs[0]["matter"],
                allowed_matters=sorted({d["matter"] for d in cited_docs}),
                allowed_visibility=sorted({d["visibility"] for d in cited_docs}),
            )
            verifier = EvidenceVerifier(resources=resources, store=tmp_store, llm=llm)
            for mc in material_claims:
                doc_results: list[tuple[ClaimVerdict, str]] = []
                for d in cited_docs:
                    anchor = SourceAnchor(
                        document_id=d["document_id"],
                        source_version=d["version"],
                        source_text_sha256=d["text_sha256"],
                        quote=d["text"][:400],
                        is_generated_context=False,
                    )
                    try:
                        v = verifier.verify_claim(
                            claim_id=mc["claim_id"],
                            claim_text=mc["claim_text"],
                            anchor=anchor,
                            actor=eff_actor,
                            run_layer2=True,
                            tier=tier,
                        )
                        doc_results.append(_map_verdict_strict(v))
                    except BudgetExhaustedError as exc:
                        doc_results.append(("insufficient_evidence", f"verification_budget_exhausted:{exc}"))
                        break

                labels = [x[0] for x in doc_results]
                if "contradicted" in labels:
                    final_v: ClaimVerdict = "contradicted"
                    rat = next(x[1] for x in doc_results if x[0] == "contradicted")
                elif "supported" in labels:
                    final_v = "supported"
                    rat = next(x[1] for x in doc_results if x[0] == "supported")
                else:
                    final_v = "insufficient_evidence"
                    rat = doc_results[0][1] if doc_results else "no_cited_doc"

                claim_verdicts.append({
                    "claim_id": mc["claim_id"],
                    "key_path": mc["key_path"],
                    "claim_text": mc["claim_text"],
                    "verdict": final_v,
                    "rationale": rat,
                })
                if final_v != "supported":
                    reasons.append(f"claim_{final_v}:{mc['key_path']}")
        finally:
            tmp_store.close()

    return {
        "ok": len(reasons) == 0,
        "reasons": reasons,
        "claim_verdicts": claim_verdicts,
        "verification_calls": llm.model_calls - calls0,
        "verification_input_tokens": llm.input_tokens - in0,
        "verification_output_tokens": llm.output_tokens - out0,
        "verification_mode": "evidence_verifier_l2",
    }
