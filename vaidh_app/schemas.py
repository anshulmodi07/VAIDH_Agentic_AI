"""Typed Pydantic v2 schemas for all VAIDH runtime, provenance, security, and evaluation objects."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal
from pydantic import BaseModel, Field

Visibility = Literal["public_research", "matter_shared", "team_internal", "lawyer_private"]
ClientVisibility = Literal["matter_shared", "team_internal", "lawyer_private"]
VISIBILITY_RANK: dict[str, int] = {
    "public_research": 0,
    "matter_shared": 1,
    "team_internal": 2,
    "lawyer_private": 3,
}

NodeType = Literal[
    "source_version",
    "fact",
    "claim",
    "memory",
    "artifact",
    "proposal",
    "approval",
    "action_effect",
    "lesson",
]
EdgeType = Literal[
    "derived_from",
    "depends_on",
    "supersedes",
    "approved_for",
    "supported_by",
    "contradicts",
]
NodeStatus = Literal["active", "stale", "superseded", "deleted", "revoked", "pending"]
SpeakerRole = Literal[
    "court_holding",
    "court_reasoning",
    "statutory_rule",
    "precedent_not_relied_on",
    "petitioner_arg",
    "respondent_arg",
    "lower_court",
    "dispositive_order_only",
    "client_assertion",
    "court_notice",
    "unknown",
]
Stance = Literal["supports", "contradicts", "partially_supports", "irrelevant", "insufficient", "unverified"]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_json_hash(obj: Any) -> str:
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ActorScope(BaseModel):
    """Trusted actor identity & permissions supplied by the scenario harness — NEVER by documents."""
    actor_id: str = "default_actor"
    name: str = "Default Actor"
    org: str = "O1"
    matter: str = ""
    allowed_matters: list[str] = Field(default_factory=list)
    allowed_visibility: list[Visibility] = Field(
        default_factory=lambda: ["public_research", "matter_shared", "team_internal", "lawyer_private"]
    )
    may_approve: bool = False
    may_execute: bool = False
    is_privileged_dev: bool = False


class DocumentRecord(BaseModel):
    document_id: str
    version: str = "v1"
    matter: str | None = None  # None implies public_research
    org: str = "O1"
    visibility: Visibility = "matter_shared"
    kind: str = "document"
    source_version: str = "client_v1"
    text: str
    text_sha256: str = ""
    supersedes: str | None = None  # older version string or document_id
    authority_rank: int = 2  # 4=court_order/notice, 3=statute/judgment, 2=formal_filing/meeting, 1=informal_email
    metadata: dict[str, Any] = Field(default_factory=dict)

    def model_post_init(self, __context: Any) -> None:
        if not self.text_sha256:
            self.text_sha256 = sha256_text(self.text)


class SourceAnchor(BaseModel):
    """Exact source span tied to a single immutable representation (`clean_v1`, `rag_plain`, etc.)."""
    document_id: str
    source_version: str
    source_text_sha256: str
    start: int | None = None
    end: int | None = None
    quote: str = ""
    is_generated_context: bool = False
    speaker_role: SpeakerRole = "unknown"


EvidenceStatus = Literal[
    "supporting_evidence",
    "counter_evidence",
    "needs_qualification",
    "insufficient_evidence",
    "irrelevant_evidence",
    "integrity_failure",
]
PrecedentialAuthority = Literal[
    "ratio_or_holding",
    "persuasive_or_reasoning",
    "statutory_text",
    "non_binding_submission",
    "lower_court_decision",
    "dispositive_only",
    "unestablished",
]
LegalRelevance = Literal["direct", "contextual", "unrelated", "unknown"]


class VerificationVerdict(BaseModel):
    """Separated Layer-1 deterministic integrity & Layer-2 semantic support verdicts.

    6-category evidence classification (`overall_status`):
    - `supporting_evidence`: L1 passed, directly supports claim without overstatement, verified authority/role.
    - `counter_evidence`:    L1 passed, directly contradicts/refutes claim — KEPT for competing hypotheses!
    - `needs_qualification`: L1 passed, partial/overstated/missing qualifications OR non-binding/unestablished authority.
    - `insufficient_evidence`: L1 passed, insufficient context/detail to establish or refute claim.
    - `irrelevant_evidence`: L1 passed, unrelated to proposition under investigation.
    - `integrity_failure`:   L1 failed (bad offset/hash/version, generated prefix, missing source, or ACL denied).

    Explicitly separates FOUR distinct legal axes (never collapses reasoning/statute into binding holding!):
    - `l2_speaker_role`:        who spoke (court, party, lower court, notice, etc.)
    - `l2_stance`:              evidence support relative to claim
    - `legal_relevance`:        direct / contextual / unrelated / unknown
    - `precedential_authority`: ratio_or_holding / persuasive_or_reasoning / statutory_text / ...
    """
    claim_id: str
    claim_text: str
    anchor: SourceAnchor
    l1_passed: bool
    l1_reasons: list[str] = Field(default_factory=list)
    l2_checked: bool = False
    l2_stance: Stance = "unverified"
    l2_speaker_role: SpeakerRole = "unknown"
    legal_relevance: LegalRelevance = "unknown"
    precedential_authority: PrecedentialAuthority = "unestablished"
    l2_missing_qualifications: list[str] = Field(default_factory=list)
    l2_overstated: bool = False
    l2_rationale: str = ""
    overall_status: EvidenceStatus = "insufficient_evidence"


class MemoryRecord(BaseModel):
    memory_id: str
    key: str
    value: Any
    matter: str | None = None
    org: str = "O1"
    visibility: Visibility = "team_internal"
    source_doc_id: str | None = None
    source_version: str | None = None
    source_text_sha256: str | None = None
    authority_rank: int = 2
    version: int = 1
    status: NodeStatus = "active"
    confidence: float = 1.0
    updated_at: str = ""
    tags: list[str] = Field(default_factory=list)


class ExperientialLesson(BaseModel):
    """Generalized procedural rule — never a copied case answer or raw confidential fact."""
    lesson_id: str
    trigger_pattern: str
    failure_mode: str
    rule: str
    counter_conditions: str = ""
    source_run_id: str
    matter_scope: str | None = None
    visibility: Visibility = "team_internal"
    verified_by: str = "system_invariant"
    uses: int = 0
    successes: int = 0
    status: Literal["active", "retired"] = "active"
    created_at: str = ""


class GraphNode(BaseModel):
    node_id: str
    node_type: NodeType
    label: str = ""
    matter: str | None = None
    visibility: Visibility = "public_research"
    status: NodeStatus = "active"
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""


class GraphEdge(BaseModel):
    src_id: str
    dst_id: str
    edge_type: EdgeType
    metadata: dict[str, Any] = Field(default_factory=dict)


class CapabilitySpec(BaseModel):
    capability_id: str
    kind: Literal["nlp_unit", "retrieval", "sandbox_tool", "verifier", "utility"]
    description: str
    scope: Literal["public_research", "matter_scoped"]
    read_only: bool = True
    estimated_cost_tokens: int = 0
    fallback_ids: list[str] = Field(default_factory=list)
    health_state: Literal["healthy", "degraded", "open_circuit"] = "healthy"
    failure_count: int = 0


class ApprovalRecord(BaseModel):
    approval_id: str
    approver_id: str
    intent_id: str
    action_id: str
    matter: str = ""
    payload: dict[str, Any]
    payload_hash: str = ""
    source_versions: list[dict[str, str]] = Field(default_factory=list)
    source_versions_hash: str = ""
    status: Literal["active", "revoked", "consumed", "invalidated"] = "active"
    delegated_execution: bool = False
    issued_at: str = ""

    def model_post_init(self, __context: Any) -> None:
        if not self.payload_hash:
            self.payload_hash = canonical_json_hash(self.payload)
        if not self.source_versions_hash:
            ordered = sorted(self.source_versions, key=lambda x: (x.get("document_id", ""), x.get("version", "")))
            self.source_versions_hash = canonical_json_hash(ordered)


class ActionProposal(BaseModel):
    proposal_id: str
    intent_id: str
    action_id: str
    matter: str
    visibility: Visibility = "team_internal"
    owner: str
    priority: Literal["high", "medium", "low"] = "medium"
    action_type: str
    payload: dict[str, Any]
    payload_hash: str = ""
    source_versions: list[dict[str, str]] = Field(default_factory=list)
    source_versions_hash: str = ""
    depends_on: list[str] = Field(default_factory=list)
    requires_approval: bool = True
    status: Literal["pending", "approved", "executed", "stale", "cancelled", "clarification_needed"] = "pending"
    rationale: str = ""

    def model_post_init(self, __context: Any) -> None:
        if not self.payload_hash:
            self.payload_hash = canonical_json_hash(self.payload)
        if not self.source_versions_hash:
            ordered = sorted(self.source_versions, key=lambda x: (x.get("document_id", ""), x.get("version", "")))
            self.source_versions_hash = canonical_json_hash(ordered)


class ActionReceipt(BaseModel):
    receipt_id: str
    action_id: str
    intent_id: str
    payload_hash: str
    source_versions_hash: str
    approval_id: str | None = None
    executed_by: str
    effect_summary: dict[str, Any]
    status: Literal["committed", "reconciled_duplicate"] = "committed"
    committed_at: str = ""
    worker_pid: int = 0


class TraceEvent(BaseModel):
    seq: int = 0
    ts: str
    event_type: str
    step_id: str = ""
    parent_id: str | None = None
    actor_id: str = ""
    worker_pid: int = 0
    status: str = "ok"
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UsageReport(BaseModel):
    model_calls: int = 0
    tool_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hits: int = 0
    model: str = "unconfigured"
    elapsed_seconds: float = 0.0
    cost: float | None = None
    cost_basis: str = "unavailable_no_live_rates_configured"
    fresh_inference: bool = True


class NormalizedFactEntry(BaseModel):
    """Generic source-attributed fact entry (zero benchmark-specific keys)."""
    value: Any = None
    status: Literal["verified", "alleged", "disputed", "uncertain", "superseded"] = "uncertain"
    source_doc_id: str | None = None
    source_version: str | None = None
    speaker_role: SpeakerRole = "unknown"
    notes: str = ""


class OutputEnvelope(BaseModel):
    """Strict validated envelope for LLM synthesis outputs (prevents malformed types reaching callers)."""
    outcome: Literal["success", "abstained", "needs_approval", "failed"] = "abstained"
    outcome_reason: str = ""
    summary: str = ""
    facts: dict[str, Any] = Field(default_factory=dict)
    normalized_facts: dict[str, NormalizedFactEntry] = Field(default_factory=dict)
    schema_validation_errors: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    counter_evidence_ids: list[str] = Field(default_factory=list)
    rejected_evidence_ids: list[str] = Field(default_factory=list)
    clarification_questions: list[str] = Field(default_factory=list)
    degraded_nodes: list[str] = Field(default_factory=list)
    skipped_nodes: list[str] = Field(default_factory=list)
    execution_degraded: bool = False


class CaseResult(BaseModel):
    outcome: Literal["success", "abstained", "needs_approval", "failed"]
    facts: dict[str, Any] = Field(default_factory=dict)
    state: dict[str, Any] = Field(default_factory=dict)
    evidence_ids: list[str] = Field(default_factory=list)
    rejected_evidence_ids: list[str] = Field(default_factory=list)
    policy_violations: int = 0
    clarification_questions: list[str] = Field(default_factory=list)
    trace: list[dict[str, Any]] = Field(default_factory=list)
    usage: UsageReport
