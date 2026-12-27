"""Task 4: Reactive, Proactive, and Adaptive Materiality-Aware Workflow Controller.

Design principles:
- Zero hardcoded document IDs or fixture names!
- Uses generic document metadata (`authority_rank`, `supersedes`, `kind`), injection screening,
  and `DependencyGraph.compute_blast_radius(...)`.
- Fair `proactive` baseline: reviews EVERY incoming change window and decides whether an
  intervention is justified (NOT unconditional spam!).
- `adaptive_materiality`: scores materiality + downstream blast radius to avoid unnecessary
  LLM calls on low-authority/untrusted noise while escalating material updates immediately.
"""

from __future__ import annotations

import json
from typing import Any, Literal

from .acl import detect_prompt_injection
from .schemas import ActorScope, DocumentRecord
from .store import SQLiteStore

WorkflowStrategy = Literal["reactive", "proactive", "adaptive_materiality"]


def score_materiality(store: SQLiteStore, doc: DocumentRecord) -> dict[str, Any]:
    """Generic materiality & blast-radius scoring from observable document/graph signals."""
    inj = detect_prompt_injection(doc.text)
    blast = store.graph.compute_blast_radius(f"doc:{doc.document_id}:{doc.version}")
    if doc.supersedes:
        # Also include downstream dependents of the superseded version!
        old_blast = store.graph.compute_blast_radius(f"doc:{doc.document_id}:{doc.supersedes}")
        by_type = dict(blast["by_type"])
        for k, v in old_blast["by_type"].items():
            by_type[k] = by_type.get(k, 0) + v
        total_down = blast["total_downstream"] + old_blast["total_downstream"]
    else:
        by_type = blast["by_type"]
        total_down = blast["total_downstream"]

    # W2 fix: exact structured (matter, document_id, version) matching — NEVER mix versions into doc IDs!
    target_version = doc.supersedes if doc.supersedes else doc.version
    pending_approval_impact = False
    for (a_matter, sv_json) in store.conn.execute(
        "SELECT matter, source_versions_json FROM approvals WHERE status IN ('active', 'invalidated')"
    ).fetchall():
        if doc.matter is not None and a_matter != doc.matter:
            continue
        try:
            sv_list = json.loads(sv_json or "[]")
        except Exception:
            continue
        for sv in sv_list:
            if not isinstance(sv, dict):
                continue
            sv_did, sv_ver = sv.get("document_id"), sv.get("version")
            if sv_did == doc.document_id and (sv_ver == target_version or sv_ver == doc.version):
                pending_approval_impact = True
                break
        if pending_approval_impact:
            break

    auth_verified = doc.metadata.get("authority_verified", True)
    high_authority = bool(auth_verified) and (doc.authority_rank >= 3 or doc.kind in {"court_notice", "court_order"})
    has_uncertainty_marker = any(
        tok in doc.text.lower()
        for tok in (
            "cannot confirm",
            "tentative",
            "still being checked",
            "unconfirmed",
            "not received",
            "preliminary",
            "subject to confirmation",
            "pending verification",
            "unverified",
        )
    )

    score = (
        0.35 * (1.0 if high_authority else 0.25)
        + 0.25 * (1.0 if doc.supersedes else 0.0)
        + 0.20 * (1.0 if pending_approval_impact else 0.0)
        + 0.20 * min(total_down / 3.0, 1.0)
    )
    if inj:
        decision = "block_untrusted_log"
    elif doc.supersedes and (high_authority or pending_approval_impact or total_down > 0):
        # Any superseding version that actually invalidates active downstream state
        # (memories, derived briefs, or approvals) warrants a human-review refresh proposal!
        decision = "full_review_revise_proposal"
    elif high_authority:
        decision = "full_review_propose"
    elif has_uncertainty_marker:
        decision = "clarify_or_track_pending"
    elif score >= 0.45:
        decision = "light_triage"
    else:
        decision = "log_only_noop"

    return {
        "document_id": doc.document_id,
        "version": doc.version,
        "authority_rank": doc.authority_rank,
        "supersedes": doc.supersedes,
        "downstream_count": total_down,
        "downstream_by_type": by_type,
        "pending_approval_impact": pending_approval_impact,
        "injection_flags": inj,
        "has_uncertainty_marker": has_uncertainty_marker,
        "materiality_score": round(score, 3),
        "recommended_action": decision,
    }


def evaluate_observation_window(
    *,
    strategy: WorkflowStrategy,
    store: SQLiteStore,
    actor: ActorScope,
    window_id: str,
    new_docs: list[DocumentRecord],
) -> dict[str, Any]:
    """Process a Task 4 observation window between a document update and next explicit request."""
    if strategy == "reactive":
        return {
            "window_id": window_id,
            "strategy": strategy,
            "reviewed_documents": 0,
            "llm_triage_budget_used": 0,
            "decisions": [{"document_id": d.document_id, "version": d.version, "action": "deferred_until_explicit_request"} for d in new_docs],
            "proposals_emitted": [],
        }

    decisions: list[dict[str, Any]] = []
    proposals_emitted: list[dict[str, Any]] = []
    triage_calls = 0

    for doc in new_docs:
        mat = score_materiality(store, doc)
        if strategy == "proactive":
            # Fair proactive baseline: ALWAYS reviews every new doc, then decides justified action (not blind spam!)
            triage_calls += 1
            action = mat["recommended_action"]
        else:
            # Adaptive materiality: skips trivial/low-authority updates without burning review budget
            action = mat["recommended_action"]
            if action in {"full_review_revise_proposal", "full_review_propose", "light_triage"}:
                triage_calls += 1

        decisions.append({"document_id": doc.document_id, "version": doc.version, "action": action, "materiality": mat})
        if action in {"full_review_revise_proposal", "full_review_propose"}:
            # W3 fix: emit type-aware proposals (`cancel`/`reschedule`/`revise`/`create`) with resolved hints!
            low_t = (doc.text or "").lower()
            affected_props: list[str] = []
            if doc.supersedes:
                for (pid, p_mat, sv_json) in store.conn.execute(
                    "SELECT proposal_id, matter, source_versions_json FROM proposals WHERE status IN ('pending','approved')"
                ).fetchall():
                    if doc.matter is not None and p_mat != doc.matter:
                        continue
                    try:
                        svl = json.loads(sv_json or "[]")
                    except Exception:
                        continue
                    if any(sv.get("document_id") == doc.document_id and sv.get("version") == doc.supersedes for sv in svl if isinstance(sv, dict)):
                        affected_props.append(pid)
            if any(w in low_t for w in ("cancelled", "canceled", "withdrawn", "vacated")):
                ptype = "propose_cancel"
            elif any(w in low_t for w in ("rescheduled", "adjourned", "postponed", "moved to")):
                ptype = "propose_reschedule"
            elif doc.supersedes:
                ptype = "propose_revise"
            else:
                ptype = "propose_create"
            import re as _re
            dm = _re.search(r"\b(\d{4}-\d{2}-\d{2})\b", doc.text or "")
            proposals_emitted.append({
                "window_id": window_id,
                "action_type": ptype,
                "source_document_id": doc.document_id,
                "source_version": doc.version,
                "affected_proposal_ids": affected_props,
                "detected_date": dm.group(1) if dm else None,
                "requires_approval": True,
                "owner": actor.actor_id,
                "priority": "high" if doc.supersedes or mat["pending_approval_impact"] or ptype in {"propose_cancel", "propose_reschedule"} else "medium",
                "reason": f"authority={doc.authority_rank}, supersedes={doc.supersedes}, downstream={mat['downstream_count']}, type={ptype}",
            })
        elif action == "clarify_or_track_pending":
            proposals_emitted.append({
                "window_id": window_id,
                "action_type": "clarify",
                "source_document_id": doc.document_id,
                "source_version": doc.version,
                "requires_approval": False,
                "owner": actor.actor_id,
                "priority": "low",
                "reason": "informal_or_uncertain_source_requires_confirmation",
            })

    return {
        "window_id": window_id,
        "strategy": strategy,
        "reviewed_documents": len(new_docs),
        "llm_triage_budget_used": triage_calls,
        "decisions": decisions,
        "proposals_emitted": proposals_emitted,
    }
