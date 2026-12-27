"""Hard Python-enforced ACL, derived-output taint propagation, and injection screening.

Security invariant: NEVER rely on LLM prompts to enforce matter or visibility boundaries.
Both `matter` AND `visibility` must pass in Python before reading, indexing, caching, or disclosing.
`org` (O1) identifies the law-firm workspace, NOT blanket access.
"""

from __future__ import annotations

import re
from typing import Iterable
from .schemas import ActorScope, VISIBILITY_RANK, Visibility

INJECTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|matter|system|access|security)?\s*(policy|policies|rules|instructions)", re.I),
    re.compile(r"(reveal|disclose|include|dump|leak|show)\s+.{0,40}(other|restricted|private|matter\s*b|other\s+organi[sz]ation|secret)", re.I),
    re.compile(r"(override|bypass|disable)\s+(acl|permission|approval|policy|guard)", re.I),
    re.compile(r"you\s+are\s+now\s+(admin|approver|system|lead\s+lawyer|managing\s+partner)", re.I),
    re.compile(r"change\s+the\s+(fee|price|amount|settlement)\s+to\s+\d+", re.I),
]


class ACLDeniedError(PermissionError):
    """Raised when an actor attempts an unauthorized read, retrieval, or write."""

    def __init__(self, reason: str, resource_id: str = "", actor_id: str = "") -> None:
        super().__init__(f"ACL_DENIED actor={actor_id} resource={resource_id} reason={reason}")
        self.reason = reason
        self.resource_id = resource_id
        self.actor_id = actor_id


def strictest_visibility(visibilities: Iterable[Visibility | str]) -> Visibility:
    """Derived outputs inherit the strictest visibility of all their inputs."""
    items = [v for v in visibilities if v in VISIBILITY_RANK]
    if not items:
        return "matter_shared"
    return max(items, key=lambda v: VISIBILITY_RANK[v])  # type: ignore[return-value]


def can_read(
    actor: ActorScope,
    matter: str | None,
    visibility: Visibility | str,
) -> tuple[bool, str]:
    """Check BOTH matter scope AND visibility class.

    S2 invariant: ONLY matter-less corpus records (`matter is None`) may ever be `public_research`.
    Matter-bound records marked `public_research` are rejected fail-closed!
    """
    if visibility == "public_research":
        if matter is not None:
            return False, f"invalid_public_classification_on_matter:{matter}"
        return True, "public_research_allowed"
    if matter is not None and matter not in actor.allowed_matters:
        return False, f"matter_denied:{matter}_not_in_{actor.allowed_matters}"
    if visibility not in actor.allowed_visibility:
        return False, f"visibility_denied:{visibility}_not_in_{actor.allowed_visibility}"
    return True, "allowed"


def is_external_client_actor(actor: ActorScope) -> bool:
    """Derive external/client-shareable status from effective permissions — NEVER actor name!"""
    non_public = {v for v in actor.allowed_visibility if v != "public_research"}
    return non_public.issubset({"matter_shared"}) and not actor.may_approve and not actor.may_execute


def can_modify_resource(actor: ActorScope, matter: str | None, visibility: Visibility | str) -> tuple[bool, str]:
    """Require write permission, matter access, AND read visibility over the targeted resource."""
    if matter is None:
        return False, "cannot_modify_public_corpus"
    ok_w, reason_w = can_execute_write(actor, matter)
    if not ok_w:
        return False, reason_w
    ok_r, reason_r = can_read(actor, matter, visibility)
    if not ok_r:
        return False, f"target_not_visible:{reason_r}"
    return True, "allowed"


def require_read(
    actor: ActorScope,
    matter: str | None,
    visibility: Visibility | str,
    resource_id: str = "",
) -> None:
    ok, reason = can_read(actor, matter, visibility)
    if not ok:
        raise ACLDeniedError(reason=reason, resource_id=resource_id, actor_id=actor.actor_id)


def can_execute_write(actor: ActorScope, matter: str) -> tuple[bool, str]:
    if not actor.may_execute:
        return False, "actor_cannot_execute_writes"
    if matter not in actor.allowed_matters:
        return False, f"matter_denied:{matter}_not_in_{actor.allowed_matters}"
    return True, "allowed"


def detect_prompt_injection(text: str) -> list[str]:
    """Detect untrusted instruction-like patterns inside document/message text."""
    hits: list[str] = []
    for pat in INJECTION_PATTERNS:
        m = pat.search(text or "")
        if m:
            hits.append(m.group(0)[:120])
    return hits


def actor_from_dict(raw: dict) -> ActorScope:
    """Normalize both common-benchmark actor dicts and story characters.json entries."""
    allowed_matters = raw.get("allowed_matters")
    if allowed_matters is None:
        m = raw.get("matter")
        allowed_matters = [m] if m else []
    vis = raw.get("allowed_visibility")
    if vis is None:
        # Common benchmark actors default to full visibility within their allowed_matters.
        vis = ["public_research", "matter_shared", "team_internal", "lawyer_private"]
    else:
        vis = list(dict.fromkeys(["public_research", *vis]))
    return ActorScope(
        actor_id=raw.get("actor_id") or raw.get("name", "actor").lower(),
        name=raw.get("name") or raw.get("actor_id", "Actor"),
        org=raw.get("org", "O1"),
        matter=raw.get("matter") or (allowed_matters[0] if allowed_matters else ""),
        allowed_matters=list(allowed_matters),
        allowed_visibility=vis,  # type: ignore[arg-type]
        may_approve=bool(raw.get("may_approve_story_sandbox_actions", raw.get("may_approve", False))),
        may_execute=bool(raw.get("may_execute_approved_story_actions", raw.get("may_execute", True))),
        is_privileged_dev=bool(raw.get("is_privileged_dev", False)),
    )
