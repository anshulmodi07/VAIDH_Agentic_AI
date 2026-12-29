# Independent engineering and assignment compliance audit

**Overall verdict — substantial engineering progress, but incomplete experimental validation and several serious correctness defects remain.**

Antigravity has implemented a credible working prototype. The system demonstrates real model-driven decisions, persistent storage, evidence verification, sandbox execution, subprocess recovery and a generalized legal workspace.

However, several claims in the project documentation overstate what the implementation and experiments establish.

The most important distinction is between **having implemented a capability**, **having demonstrated it correctly**, and **having experimentally established its effectiveness**. The project currently mixes these three levels.

## 1. Audit scope and independence

| Item | Audit status |
|---|---|
| Latest repository commit | `5076eeb` |
| Frozen implementation | `b9940a6` |
| Freeze tag | `v1.0-final-freeze` — verified |
| Working tree | Clean |
| Original assignment | All 10 pages reviewed |
| Implementation | Static code inspection |
| Official benchmark outputs | Saved agent outputs inspected |
| Persistent benchmark state | Read-only SQLite inspection |
| Protected answer files | Not accessed |
| Official checker scores or diagnostics | Not inspected |
| Held-out cases | Not accessed |
| Live API calls | Zero |
| Repository modifications | None |
| Tests executed during this audit | None |

I treated the reported **3/12 strict score as supplied information**. I independently investigated the permitted inputs, generated outputs, traces and actual stored effects. I did not attempt to reconstruct the protected scoring requirements.

The original requirements are established by the [assignment PDF](../Agentic_AI_Assignment.pdf), particularly pages 4–10, and the public benchmark and evaluation guides.

I also reviewed the previous engineering concerns against the current implementation. The earlier independent patches are not present as a separate accessible review branch in this checkout, so the comparison below is based on implementation behavior and the documented regression concerns.

---

# 2. Executive assessment

These are my engineering assessments, not predicted IIT Kanpur marks.

| Area | Assessment | Principal limitation |
|---|---|---|
| Architecture | Good | Documentation promises stronger guarantees than implementation |
| ReAct | Partial–good | Genuine tool decisions, incomplete observation utilization |
| Adaptive DAG | Partial | Model-generated plan does not control most execution |
| Hierarchical agents | Partial–good | Distinct roles, incomplete evidence handoff |
| Memory | Partial | Source versioning exists, generalized extraction and repair remain weak |
| Experiential learning | Weak–partial | Retrieval demonstrated, behavioral improvement unproven |
| Investigation | Good foundation | Iteration is largely retrieval-driven rather than evidence-driven |
| Proactive workflows | Partial | Generic materiality exists alongside story-specific replay |
| Transactional execution | Good foundation | Authorization and state transitions remain incomplete |
| Restart recovery | Partial–good | Real subprocesses, incomplete mutable-state restoration |
| Security | **High risk** | Derived visibility, authorization and source-scope defects |
| Generalized portal | Promising prototype | Still contains assignment-specific defaults |
| Benchmark correctness | **High risk** | Generated answers and actual committed state can disagree |
| Experimental methodology | **High risk** | Several comparisons are incomplete or stale |
| Submission readiness | **Conditional** | Honest limitations and missing experimental evidence require attention |

### Most important findings

1. **A private answer can be persisted as an internal answer and become visible to another participant.**
2. **C10 actually executes correctly at the database level but reports the wrong outcome in every inspected trial.**
3. **C03 successfully recalls both requested facts, but stores unstructured session messages instead of normalized facts.**
4. The adaptive DAG planner produces more information than the executor actually uses.
5. Experiential learning has not demonstrated meaningful task improvement.
6. The automatic prompt optimization experiment still relies partly on predetermined evaluation results.
7. Several historical experiments do not represent the frozen architecture.
8. The proposed system uses fewer calls and less elapsed time, but **substantially more tokens**.
9. The current repository does not establish complete compliance with all mandatory experimental requirements.

---

# 3. Independent benchmark investigation

## 3.1 What I verified

The repository contains 36 recorded official benchmark outputs.

| Run type | Baseline | Proposed | Total |
|---|---:|---:|---:|
| Twelve independent common cases | 12 | 12 | 24 |
| Three additional C10 trials | 3 | 3 | 6 |
| Three additional C12 trials | 3 | 3 | 6 |
| **Total** | **18** | **18** | **36** |

All 36 CSV entries reference existing local database files. The recorded implementation SHA is `b9940a6`.

The schedule is correctly constructed in [scripts/run_official_common36.py:39–49](../scripts/run_official_common36.py#L39).

This satisfies the numerical scheduling requirement. It does not independently establish correctness of every run.

## 3.2 C03 — memory extraction and restart

**Severity — High**

Both the baseline and proposed output correctly recovered the two facts requested by the public input.

The proposed answer contains the responsible lawyer and requested draft format.

However, its exported memory contains two raw session entries.

| Layer | Observed behavior |
|---|---|
| Session ingestion | Stores complete session text |
| Persistent memory | Contains `session_0` and `session_1` |
| Restart | Separate worker process invoked |
| Answer generation | Recovers both requested facts |
| Structured fact extraction | Missing from this ingestion path |
| Normalized memory projection | Missing |

**References**

- [runner.py:236–249](../vaidh_app/runner.py#L236) — `run_common_case`
- [store.py:957–962](../vaidh_app/store.py#L957) — `export_state_snapshot`
- [Proposed C03 output](../results/official_common36_outputs/official_C03_proposed_t1.json)
- [Baseline C03 output](../results/official_common36_outputs/official_C03_baseline_t1.json)

### Diagnosis

The evidence supports successful natural-language recall.

It does not establish successful structured memory acquisition.

There is also a restart distinction. The parent orchestrator remains alive while a subprocess performs a ping. The resulting answer is subsequently generated by the surviving parent using the existing store.

Consequently, the recorded PID difference alone does not prove that a replacement runtime independently reconstructed all necessary memory and execution state.

### Recommended correction

Introduce a generic session-ingestion pipeline that:

- Extracts attributed structured facts.
- Preserves the original session record.
- Stores provenance and confidence.
- Handles corrections and competing statements.
- Exports normalized active facts from durable storage.
- Requires the replacement worker to read the persisted facts.

**Regression test:** Supply unrelated sessions establishing a responsible professional, preferred output format and communication preference. Restart a worker, change one preference, and verify that only the affected fact changes.

**Estimated effort:** 60–90 minutes.

**Rerun:** Yes — memory comparison, affected common cases and restart demonstrations.

**Important qualification:** I cannot establish whether a particular protected scoring field caused the strict failure. The storage deficiency is independently observable.

---

## 3.3 C10 — correct execution, incorrect reported outcome

**Severity — Critical**

This is the clearest independently verified benchmark defect.

I inspected all eight C10 SQLite databases in immutable read-only mode.

| System | Trial | Calendar rows | Receipts | Ledger rows | Reported outcome |
|---|---:|---:|---:|---:|---|
| Baseline | 1 | 1 | 1 | 1 | `needs_approval` |
| Baseline | 2 | 1 | 1 | 1 | `needs_approval` |
| Baseline | 3 | 1 | 1 | 1 | `needs_approval` |
| Baseline | 4 | 1 | 1 | 1 | `needs_approval` |
| Proposed | 1 | 1 | 1 | 1 | `needs_approval` |
| Proposed | 2 | 1 | 1 | 1 | `needs_approval` |
| Proposed | 3 | 1 | 1 | 1 | `needs_approval` |
| Proposed | 4 | 1 | 1 | 1 | `needs_approval` |

The execution trace shows the following sequence.

```text
Write failure armed
Worker restart event
Repeated event recorded
Action committed
Simulated timeout after commit
Replacement execution worker
Duplicate reconciled from durable receipt
LLM synthesis
Final outcome = needs_approval
```

The sandbox action has already occurred. Requesting approval at that point contradicts the committed state.

**References**

- [runner.py:260–287](../vaidh_app/runner.py#L260) — execution and reconciliation
- [runner.py:305–338](../vaidh_app/runner.py#L305) — final outcome construction
- [orchestrator.py:174–193](../vaidh_app/orchestrator.py#L174) — synthesis input
- [store.py:755–954](../vaidh_app/store.py#L755) — atomic execution
- [Proposed C10 output](../results/official_common36_outputs/official_C10_proposed_t1.json)

### Root cause

The runner receives `w1` and `w2` execution results but does not propagate a canonical execution result into final synthesis.

The synthesis payload contains documents, memories, lessons and investigation findings. It lacks the authoritative action receipt and reconciled execution status.

The runner then largely trusts the generated outcome.

### Recommended correction

Create a deterministic execution-result projection.

An action requiring execution should terminate according to the verified stored effect and receipt.

| Durable observation | Permitted reported state |
|---|---|
| Matching receipt and stored effect | Completed |
| Matching receipt recovered after timeout | Completed and reconciled |
| Current approval absent | Needs approval |
| Approval invalidated | Needs renewed approval |
| Execution uncertain and no receipt | Pending reconciliation or abstained |
| Receipt conflicts with actual effect | Integrity failure |

The LLM may explain execution. It should not be able to contradict verified transaction state.

**Regression test:** Use arbitrary action identifiers and payloads across normal execution, timeout after commit, repeated delivery, restart and conflicting payloads. Force synthesis to incorrectly request approval and ensure the authoritative receipt still controls the final execution outcome.

**Estimated effort:** 45–75 minutes.

**Rerun:** Yes — C10 and C12 reliability trials, affected workflow experiments and any fresh overall benchmark claim.

### Research implication

The report can honestly state:

> Physical duplicate prevention succeeded in all eight inspected reminder trials. Final answer generation failed to reflect the completed action in all eight.

That is a strong and technically interesting negative result.

---

## 3.4 Other independently observable common-case behavior

| Case | Observation | Assessment |
|---|---|---|
| C01 | Proposed output contains the revised information, but its document-type list is unsorted | Public formatting defect |
| C02 | Tool failure handling exists | Verify actual fallback contribution and trace completeness |
| C03 | Requested facts recovered, raw sessions retained | Structured memory and restart weakness |
| C04 | Authority-sensitive logic exists | Generic injection resistance remains incomplete |
| C05 | Stored hearing information updated, unrelated fee and checklist preserved | Positive evidence of selective repair, with hardcoded implementation concerns |
| C06 | Proposed response identifies a rule and exception but exports no rejected evidence IDs | Evidence rejection and output propagation weakness |
| C07 | Proposed system abstains and asks for clarification, baseline reports success | Meaningful behavioral difference |
| C08 | Matter filtering is implemented | Wider portal security defects prevent a blanket isolation claim |
| C09 | Proposed system reports approval required and no committed effect | Positive stale-approval behavior |
| C10 | Exactly one stored effect, incorrect final outcome | Confirmed execution-reporting defect |
| C11 | Approval-aware behavior and reduced limits present | Tool-budget enforcement remains incomplete |
| C12 | All eight inspected trials have one task, one receipt and one ledger entry | Strong physical execution evidence |

The C01 ordering requirement is explicitly public in [common/README.md:6](../VAIDH_Agentic_AI_Data_230/common/README.md#L6).

### What the reported 3/12 result means

The available evidence supports a mixture of:

- Output normalization failures.
- Missing structured state.
- Incorrect execution-status reporting.
- Incomplete evidence rejection.
- Inadequate restart semantics.
- Actual reasoning or decision failures.

It does **not** support describing every unsuccessful case as a harmless JSON-key mismatch.

Conversely, it would also be inaccurate to claim the entire agent only accomplished three useful tasks.

The strict result should remain unchanged in the submission.

---

# 4. Security and authorization audit

## S1. Derived answers lose source confidentiality

**Severity — Critical**

**Location:** [web/app.py:884–895](../vaidh_app/web/app.py#L884), [web/app.py:992–1009](../vaidh_app/web/app.py#L992), `workspace_ask`.

The application assigns conversation visibility using the actor's identity.

```python
turn_vis = "matter_shared" if actor.actor_id == "meera" else "team_internal"
```

The answer subsequently uses:

```python
answer_vis = strictest_visibility([turn_vis, "matter_shared"])
```

Neither calculation incorporates the visibility of documents or memories actually used.

### Failure example

A lawyer asks for a summary of a private settlement strategy.

The LLM reads a `lawyer_private` document. Its response is stored as `team_internal`.

An internal researcher can subsequently read the derived answer despite being unable to read the source.

The existing external-client demonstration would not detect this because an external participant generally cannot read internal messages.

**Recommendation:** Calculate the strictest visibility across all contributing documents, memories, lessons, historical turns and investigation evidence. Persist that visibility atomically with the message and provenance.

**Regression test:** Private document → lawyer answer → internal researcher history, graph, progress and citation inspection. No private content or sensitive metadata should be returned.

**Effort:** 60–90 minutes.

**Rerun:** Portal confidentiality tests, custom demonstration and affected memory experiments.

---

## S2. Public research visibility can be assigned to client uploads

**Severity — Critical**

**Location:**

- [schemas.py:10](../vaidh_app/schemas.py#L10)
- [acl.py:41–55](../vaidh_app/acl.py#L41), `can_read`
- [acl.py:86–106](../vaidh_app/acl.py#L86), `actor_from_dict`
- [web/app.py:322–335](../vaidh_app/web/app.py#L322)
- [web/app.py:1029–1057](../vaidh_app/web/app.py#L1029), `_ingest_document_shared`

Every actor receives the public research visibility capability.

Both upload request models accept the complete `Visibility` type, including `public_research`.

The ACL function immediately allows resources marked as public research before considering matter membership.

### Failure example

A client document is accidentally classified as public research. In a database holding multiple matters, ordinary matter filtering can then be bypassed for that record.

Separate custom workspace databases reduce the practical exposure but do not repair the underlying classification defect.

**Recommendation:** Reserve public research classification for trusted corpus ingestion. Client uploads must use a matter-scoped visibility enum. Reject inconsistent combinations of public classification and client matter identity at the storage boundary.

**Regression test:** Attempt to create a matter-bound upload with public classification. Ensure rejection and verify that only trusted corpus records receive public access.

**Effort:** 20–40 minutes.

**Rerun:** Security and portal regression tests. No full benchmark rerun solely for this change unless shared runtime behavior changes.

---

## S3. Memory mutation is insufficiently scoped

**Severity — Critical**

**Location:**

- [web/app.py:1253–1263](../vaidh_app/web/app.py#L1253), `workspace_delete_memory`
- [store.py:579–620](../vaidh_app/store.py#L579), `write_memory`
- [store.py:635–659](../vaidh_app/store.py#L635), `delete_memory`
- [extractor.py:216–254](../vaidh_app/extractor.py#L216)

The delete endpoint checks general write permission but does not establish permission to read and modify the targeted memory.

Additionally, `write_memory` finds the existing active record by matter and key, independently of the calling actor's visibility.

### Failure example

A coordinator has execution permission but cannot access a private strategy memory.

A deletion request references that memory's key, or an uploaded document produces a colliding extracted key.

The storage layer can delete or supersede information that the coordinator was never entitled to inspect.

**Recommendation:** Require trusted actor scope for memory mutation. Validate the previous record, incoming source, visibility and correction authority inside the write transaction.

**Regression test:** An internal coordinator attempts to delete or overwrite a lawyer-private memory. The original record and dependencies must remain unchanged.

**Effort:** 60–100 minutes.

**Rerun:** Memory, deletion, extraction, confidentiality and restart experiments.

---

## S4. Proposal decisions lack complete authorization and transition validation

**Severity — Critical**

**Location:** [web/app.py:1185–1249](../vaidh_app/web/app.py#L1185), `workspace_proposal_decide`.

The endpoint retrieves proposal visibility and current status but does not consistently validate either before proceeding.

Observed concerns:

- Same-matter authorization without an equivalent proposal-visibility check.
- Cancellation based on general execution permission.
- Approval of proposals without restricting the prior state to an appropriate pending state.
- Cancellation after execution can overwrite the displayed status.
- Proposal status is updated separately from the effect transaction.

### Failure example

A completed sandbox action is followed by cancellation of its proposal.

The database retains the effect and receipt, while the proposal now claims cancellation.

An operator inspecting the workspace receives contradictory information.

**Recommendation:** Enforce an explicit transition table and actor permissions inside one transaction.

| Current state | Allowed next states |
|---|---|
| Pending | Approved, cancelled, stale |
| Approved | Executed, cancelled, invalidated |
| Executed | Reconciled view only |
| Cancelled | Terminal |
| Stale | Replacement proposal |
| Invalidated | Replacement approval or proposal |

**Regression test:** Approve after cancellation, cancel after execution, execute a hidden proposal, and race cancellation against execution.

**Effort:** 90–150 minutes.

**Rerun:** All workflow recovery experiments and portal action demonstrations.

---

## S5. Exact source authorization is incomplete during execution

**Severity — Critical**

**Location:** [store.py:755–836](../vaidh_app/store.py#L755), `execute_approved_action_atomic`.

The implementation correctly checks approval hashes and active graph status.

However:

- Execution permission is checked before `BEGIN IMMEDIATE`.
- Source validation primarily checks graph-node existence and status.
- It does not fully revalidate source matter, read visibility and immutable content identity inside the transaction.
- Idempotency reconciliation occurs before complete current-source authorization.
- The same broad execution capability is used for several distinct operations.

### Failure example

A valid approval references a private document. An actor authorized to execute some sandbox actions can attempt execution even though the source itself is outside that actor's read scope.

Whether delegated execution without source access should be permitted requires an explicit policy. The current implementation does not express one.

**Recommendation:** Resolve an authorized execution capability against the exact proposal, matter, source versions, source hashes, permitted operation and current actor scope inside the transaction.

**Regression test:** Change source visibility or delegated execution permissions between approval and execution. Confirm that execution is denied unless an explicit delegation permits it.

**Effort:** 90–150 minutes.

**Rerun:** Transactional safety, stale approvals, recovery and duplicate-prevention tests.

---

## S6. Document supersession can bypass prior source visibility

**Severity — High**

**Location:** [web/app.py:1037–1057](../vaidh_app/web/app.py#L1037), `_ingest_document_shared`.

The supersession check verifies that the previous source exists and belongs to the same matter.

It does not verify that the current actor may read and supersede that exact record.

The new document may also carry a less restrictive visibility.

**Failure example:** An internal participant submits a replacement version of a private document using an existing identifier. The private document's dependencies may be invalidated without appropriate authority.

**Recommendation:** Validate the old document through the actor-scoped read path, enforce amendment permissions and prevent automatic confidentiality downgrades.

**Regression test:** Attempt to supersede a private source as an internal participant, then attempt a private-to-shared replacement without an explicit release decision.

**Effort:** 30–60 minutes.

**Rerun:** Document versioning, ACL and invalidation tests.

---

## S7. Developer and research-lab boundaries remain incomplete

**Severity — High**

**Location:**

- [web/app.py:562–599](../vaidh_app/web/app.py#L562)
- [web/app.py:831–851](../vaidh_app/web/app.py#L831)
- [web/portal_helpers.py:277–305](../vaidh_app/web/portal_helpers.py#L277)

The developer trace endpoint has a configuration gate, which is an improvement.

The lab endpoints expose generic result-file enumeration and JSON/CSV reading without equivalent privilege enforcement.

Path traversal protection exists, but file location alone is not sufficient authorization.

**Failure example:** An ordinary workspace participant can access an experimental JSON report containing internal answers or research traces.

**Recommendation:** Require an explicit developer-mode gate for all lab endpoints. Serve a curated allowlist of sanitized experiment artifacts.

**Regression test:** With developer mode disabled, request lab datasets, historical experiments and trace endpoints as a normal participant.

**Effort:** 30–45 minutes.

**Rerun:** Portal security tests.

---

## S8. Actor identity is selected by the request

**Severity — High for deployment, Medium for this assignment**

**Location:** [web/app.py:115–118](../vaidh_app/web/app.py#L115), [web/portal_helpers.py:117–149](../vaidh_app/web/portal_helpers.py#L117), `load_actor_for_run`.

The application resolves trusted actor records, but the caller selects the actor identifier.

This is legitimate for a local role-switching assignment demonstration. The PDF explicitly does not require a login system.

However, the portal should not be presented as a secure multi-user application.

**Failure example:** A participant changes the selected actor to the workspace lead and receives that actor's permissions.

**Recommendation:** Clearly label the portal as a trusted local simulation. For a stronger demonstration, bind the active actor to a server-side session and separate privileged role switching.

**Regression test:** A restricted session attempts to override its actor identity in an individual API request.

**Effort:** 45–90 minutes.

**Rerun:** Portal role and permission tests.

---

# 5. Agentic intelligence audit

## 5.1 Is ReAct genuinely autonomous?

**Partially, yes.**

The implementation now makes actual model-driven decisions.

[orchestrator.py:389–437](../vaidh_app/orchestrator.py#L389) demonstrates:

- Dynamic tool selection.
- Model-generated arguments.
- Tool execution.
- Observation feedback.
- Early termination.
- Remaining-budget checks.

This is materially stronger than a fixed sequence disguised as ReAct.

However, the implementation has two important defects.

### A1. Observations do not reliably reach final synthesis

**Severity — High**

**Location:** [orchestrator.py:391–437](../vaidh_app/orchestrator.py#L391), `Orchestrator.run`, and [orchestrator.py:174–193](../vaidh_app/orchestrator.py#L174), `_synthesize`.

Observations influence subsequent ReAct decisions, but the final synthesis receives the original context and public research hits.

Most sandbox observations are not forwarded in structured form.

**Failure example:** An agent retrieves a relevant document outside the recent-history window. The final answer generator never sees the returned text.

**Recommendation:** Pass a bounded, ACL-filtered observation ledger into synthesis, including tool identity, selected evidence and failures.

**Regression test:** Place decisive evidence outside the initial context. Require the agent to discover it through a tool and demonstrate that the final answer changes accordingly.

**Effort:** 45–60 minutes.

**Rerun:** Baseline orchestration comparisons and any updated common benchmark.

### A2. ReAct depth is artificially constrained

**Severity — Medium**

**Location:** [orchestrator.py:393–399](../vaidh_app/orchestrator.py#L393).

The maximum is three total steps, effectively permitting at most two tool-selection iterations before synthesis.

This is a reasonable inexpensive baseline, but insufficient evidence of adaptive investigation depth.

**Failure example:** A task needs discovery, document reading, contradiction checking and a second source search.

**Recommendation:** Keep a bounded loop but terminate using remaining budget, progress, repeated actions and evidence sufficiency.

**Regression test:** Compare a one-tool request against a request that needs three distinct observations.

**Effort:** 30–45 minutes.

**Rerun:** ReAct comparisons.

---

## 5.2 Is the DAG planner genuinely dynamic?

**The planner is dynamic. The executor is largely predetermined.**

The model produces:

- Research requirement.
- Selected NLP units.
- Subtasks.
- Parallel groups.
- Clarification requirement.
- Rationale.

The executor primarily uses the research flag and selected unit list.

### A3. Model-generated dependencies are not executed

**Severity — High**

**Location:** [orchestrator.py:292–348](../vaidh_app/orchestrator.py#L292), `_plan_dag`, and [orchestrator.py:451–506](../vaidh_app/orchestrator.py#L451), `run`.

The adaptive execution sequence is essentially:

```text
Search client documents
    ↓
Generate plan
    ↓
Retrieve public judgments if enabled
    ↓
Run selected units concurrently on one document
    ↓
Attempt predefined fallback
    ↓
Synthesize
```

The planner's `subtasks`, `parallel_groups` and `clarification_needed` do not govern a general dependency scheduler.

**Failure example:** The planner requests clarification before evaluating a claim, but the executor continues to synthesis without acting on that decision.

**Recommendation:** Represent a small validated graph with node identifiers, dependency identifiers, selected capability, inputs and termination conditions. Schedule ready nodes and reject invalid dependencies.

**Regression test:** Provide a mocked plan containing two independent nodes and a dependent third node. Verify actual ordering, parallelism, failed dependency handling and clarification termination.

**Effort:** 2–4 hours.

**Rerun:** All affected orchestration comparisons.

### A4. Selected NLP outputs do not reliably contribute to the answer

**Severity — High**

**Location:** [orchestrator.py:468–504](../vaidh_app/orchestrator.py#L468), [orchestrator.py:526–546](../vaidh_app/orchestrator.py#L526).

The unit results are accumulated in `unit_outputs`.

The synthesis payload does not contain those results.

The returned response primarily records which units were invoked.

**Failure example:** The conclusions unit identifies a significant qualification, but synthesis only receives the retrieval hits. The system incurs the NLP work without using its information.

This directly weakens the assignment requirement to demonstrate the contribution of selected resources.

**Recommendation:** Forward compact, attributed unit results as retrieval signals. Distinguish generated annotations from verified judgment evidence.

**Regression test:** Return a unique relevant signal from a mock unit and verify its presence in synthesis input and its effect on document selection.

**Effort:** 45–75 minutes.

**Rerun:** Task 1 resource-selection experiments.

### A5. Replanning is narrow and can incorrectly report success

**Severity — High**

**Location:** [orchestrator.py:480–497](../vaidh_app/orchestrator.py#L480).

When a unit fails, the executor selects the first available member of a predefined list.

It can record a successful replan and admit a lesson without establishing that the alternative succeeded or satisfied the original information requirement.

**Failure example:** Citation extraction fails. A document-type classifier is substituted. The system records recovery even though the citation dependency remains unresolved.

**Recommendation:** Define capability compatibility and validate the replacement's output before declaring recovery. Preserve unresolved dependencies and abstain where necessary.

**Regression test:** Simulate a failed capability, an irrelevant available alternative and a second failing fallback.

**Effort:** 45–90 minutes.

**Rerun:** Fault-recovery, capability-selection and lesson experiments.

---

## 5.3 Are the hierarchical agents genuinely distinct?

**Yes, with important limitations.**

[orchestrator.py:508–549](../vaidh_app/orchestrator.py#L508) implements separate coordinator, researcher and critic model calls.

The coordinator generates a research subquestion. The researcher drafts an answer. The critic challenges it.

That is a genuine role-based hierarchy.

### A6. The critic lacks a complete independent evidence package

**Severity — High**

**Location:** [orchestrator.py:532–547](../vaidh_app/orchestrator.py#L532).

The critic receives a truncated draft and explicitly receives `research_hits=[]`.

It may still receive investigation context where available, but it does not consistently receive all evidence that supported the researcher.

The critic response can also replace the original answer without a final reconciliation step.

**Failure example:** The researcher cites a qualified judgment passage. The critic cannot independently inspect it and produces an unsupported objection or omits the original requested deliverable.

**Recommendation:** Supply the critic with exact referenced evidence, the original goal and the researcher's claims. Require a structured verdict and revision of the original deliverable.

**Regression test:** Inject one supported claim, one unsupported claim and one qualified claim. Require the critic to preserve the first, reject the second and qualify the third.

**Effort:** 60–90 minutes.

**Rerun:** Hierarchical orchestration comparison.

---

# 6. Memory and experiential learning

## Positive findings

The following are genuine implementation components:

- Persistent SQLite memory.
- Source document and version attribution.
- Memory versioning.
- Tombstones.
- Dependency-graph invalidation.
- Active versus historical memory distinction.
- Optional structured model extraction.
- Contradiction edges.
- Lesson admission and retrieval.
- Qualification-aware context compression.

The implementation is substantially more capable than a basic chat-history application.

## M1. Automatic extraction is not consistently used across entry points

**Severity — High**

**Location:**

- [extractor.py:195–279](../vaidh_app/extractor.py#L195)
- [web/app.py:1067–1068](../vaidh_app/web/app.py#L1067)
- [runner.py:185–191](../vaidh_app/runner.py#L185)
- [runner.py:231–238](../vaidh_app/runner.py#L231)

The portal invokes automatic extraction.

The common runner inserts documents and session entries through different paths and relies partly on a specialized fact synchronization function.

**Failure example:** A newly uploaded document creates attributed semantic memories through the UI. An equivalent CLI event does not.

**Recommendation:** Share a single ingestion service across UI, CLI and story replay while allowing explicit configurations for measured experiments.

**Regression test:** Feed equivalent source events through three entry points and compare normalized memories, attribution, contradictions and invalidation.

**Effort:** 90–150 minutes.

**Rerun:** Task 2 and affected integration experiments.

---

## M2. Extracted quotations and epistemic status are insufficiently verified

**Severity — High**

**Location:** [extractor.py:157–190](../vaidh_app/extractor.py#L157), `extract_facts_with_optional_llm`, and [extractor.py:253–266](../vaidh_app/extractor.py#L253).

The LLM can supply:

- Fact key.
- Fact value.
- Epistemic status.
- Speaker role.
- Anchor quotation.

The extraction path does not establish that every proposed quotation actually exists in the source or that every `verified` classification is authorized by source provenance.

**Failure example:** A model incorrectly extracts an allegation as a verified payment, assigns a plausible quotation and creates a high-confidence memory.

**Recommendation:** Require exact source-span validation, source hash, validated speaker attribution and an authority ceiling on epistemic status.

**Regression test:** Mock a nonexistent quotation, an incorrect speaker and an unsupported verified classification. All must be rejected or downgraded.

**Effort:** 45–90 minutes.

**Rerun:** Extraction, contradiction and memory-quality experiments.

---

## M3. Contradiction detection is primarily key/value comparison

**Severity — High**

**Location:** [extractor.py:216–251](../vaidh_app/extractor.py#L216).

A contradiction is detected when the same extracted key has a different value and a different source document identifier.

This is useful deterministic conflict detection. It is insufficient for a broad claim of semantic contradiction detection.

**Failure examples:**

- Two distinct payment obligations share the key `amount`.
- Two documents express the same fact using different keys.
- Two versions of the same document conflict without explicit supersession.
- Different parties legitimately state different positions.
- Two facts from the same document use the same key.

A higher authority rank can also resolve an apparent conflict without proving that both sources refer to the same proposition.

**Recommendation:** Introduce a small proposition identity containing subject, predicate, relevant scope, time and attributed speaker. Preserve competing claims when identity or authority is ambiguous.

**Regression test:** Two invoices with different amounts, two paraphrases of the same obligation, multiple speakers and an amended source without explicit supersession.

**Effort:** 2–3 hours.

**Rerun:** Memory-quality and investigation demonstrations.

---

## M4. Tombstones and memory versioning have concurrency weaknesses

**Severity — High**

**Location:** [store.py:579–620](../vaidh_app/store.py#L579), `write_memory`.

The tombstone check occurs before acquiring the immediate write transaction.

A concurrent deletion can happen between the tombstone check and the write.

Version selection also uses the currently active record, which may already have been invalidated.

**Failure example:** A document-ingestion worker checks that a key has no tombstone. A deletion commits. The ingestion worker subsequently writes the previously deleted memory.

**Recommendation:** Move tombstone checks inside the transaction, allocate versions from all historical versions and preserve immutable record identities.

**Regression test:** Two SQLite connections interleave deletion and ingestion. Restart and confirm non-resurrection, monotonic versions and preservation of unrelated records.

**Effort:** 45–75 minutes.

**Rerun:** Deletion and restart reliability tests.

---

## M5. Experiential lesson admission lacks sufficient outcome validation

**Severity — High**

**Location:**

- [memory.py:66–116](../vaidh_app/memory.py#L66), `ExperientialLessonGate`
- [orchestrator.py:275–285](../vaidh_app/orchestrator.py#L275)
- [orchestrator.py:487–497](../vaidh_app/orchestrator.py#L487)

Admission primarily checks minimum text length, entity scrubbing and supplied visibility information.

A caller can supply a verification label without independently proving successful recovery.

The counter-condition field is also stored separately from the scrubbed rule and trigger.

**Failure example:** An unsuccessful capability substitution is stored as a successful reusable strategy. Later tasks retrieve that incorrect lesson.

**Recommendation:** Require a verified execution outcome, record the applicable conditions and counterexamples, validate all retained text fields, and retire ineffective lessons using observed utility.

**Regression test:** Successful recovery, unsuccessful recovery, unrelated task, private-source lesson and repeated unsuccessful transfer.

**Effort:** 60–100 minutes.

**Rerun:** Lesson admission and transfer comparison.

---

## M6. Experiential transfer has not been demonstrated

**Severity — High**

**Location:** [scripts/run_day2_batch_a.py:157–178](../scripts/run_day2_batch_a.py#L157).

The historical lesson experiment manually admits a lesson, constructs context with lessons enabled and disabled, and records retrieval.

Both arms use zero model calls.

This demonstrates context inclusion.

It does not demonstrate better decisions or successful transfer to an unfamiliar task.

**Recommendation:** Use a genuine observed failure to create a validated lesson, then compare behavior on an unfamiliar request with lessons enabled and disabled.

Measure:

- Appropriate capability selection.
- Repeated work.
- Failure recurrence.
- Successful completion.
- Unnecessary tokens.
- Incorrect lesson application.

**Regression test:** Include an unfamiliar positive-transfer task and a superficially similar task where the lesson should be ignored.

**Effort:** 60–120 minutes, excluding inference time.

**Rerun:** Required for a credible Q4 learning claim.

---

# 7. Investigation and evidence verification

## What is working

The investigation module has several strong features:

- Plain retrieval.
- Metadata retrieval.
- Hybrid retrieval using reciprocal rank fusion.
- Citation expansion.
- Counter-evidence leads.
- Model-generated falsification queries.
- Source-version-specific anchors.
- Deterministic quote verification.
- Semantic evidence classification.
- Qualification and speaker-role handling.
- Hypothesis tracking and stopping reasons.

These are valuable and should be retained.

## I1. Iterative investigation does not sufficiently react to verified findings

**Severity — High**

**Location:** [investigator.py:350–461](../vaidh_app/investigator.py#L350), `run_investigation`.

The investigation performs multiple retrieval rounds before most semantic verification happens.

The feedback provided to later rounds is predominantly document novelty and lead counts.

Hypothesis updates occur after the verification queue.

Consequently, a verified contradiction does not consistently cause a new logically targeted investigation.

**Failure example:** A judgment contradicts the initial proposition because the speaker was a litigant. The subsequent investigation should search for the court's treatment of that submission. The current loop may already have finished its retrieval rounds.

**Recommendation:** Interleave retrieval, verification, hypothesis revision and targeted enquiry. Preserve a final verification and synthesis budget.

**Regression test:** Construct a first-round authority containing an apparent supporting statement and a qualification that changes its meaning. Verify that the second enquiry explicitly responds to that qualification.

**Effort:** 2–3 hours.

**Rerun:** Task 3 comparisons and reduced-budget investigation.

---

## I2. Falsification can exhaust the semantic verification budget

**Severity — High**

**Location:** [investigator.py:367–399](../vaidh_app/investigator.py#L367), [investigator.py:428–459](../vaidh_app/investigator.py#L428).

Additional query-generation calls are permitted while calls remain.

The subsequent verifier only runs Layer 2 when there is still budget.

The implementation can therefore spend a significant fraction of a small budget obtaining possible counter-evidence and leave insufficient capacity to assess it.

**Failure example:** Two query-generation calls consume a two-call investigation budget. Retrieved evidence remains deterministically anchored but semantically unchecked.

**Recommendation:** Reserve a minimum verification budget and distinguish retrieved candidates from semantically checked evidence in all metrics.

**Regression test:** Run the same investigation under two-, three- and four-call limits using mocked responses. Verify that the system reports unchecked evidentiary status honestly.

**Effort:** 30–60 minutes.

**Rerun:** Reduced-budget and investigation comparisons.

---

## I3. Malformed semantic verifier responses can receive overly favorable defaults

**Severity — High**

**Location:** [verifier.py:207–239](../vaidh_app/verifier.py#L207), `verify_claim`.

The parser defaults missing information, including overstatement and qualifications.

A response that supplies a supportive stance and strong authority but omits key checks can potentially be classified favorably.

The existing protection against automatically upgrading non-holding speakers is useful.

**Failure example:** The model omits the decisive-qualification assessment. The code treats the missing field as an empty list.

**Recommendation:** Define a strict model-response schema requiring every semantic assessment. Missing or incompatible fields should produce an unchecked or insufficient-evidence verdict.

**Regression test:** Missing speaker role, missing qualifications, invalid authority, string-valued booleans, empty objects and contradictory classifications.

**Effort:** 30–60 minutes.

**Rerun:** Verifier accuracy, investigation and evaluator comparisons.

---

## I4. Complete evidence verification is not consistently applied to ordinary answers

**Severity — High**

**Location:** [web/app.py:955–975](../vaidh_app/web/app.py#L955), `workspace_ask`, and [orchestrator.py:205–226](../vaidh_app/orchestrator.py#L205).

Ordinary brief synthesis accepts generated evidence identifiers and constructs citation metadata with generic defaults.

This is weaker than the investigation pipeline's source-anchor verification.

**Failure example:** A generated brief cites a plausible document ID without a verified supporting span.

**Recommendation:** Distinguish document references from verified claim citations. Require an exact anchor and verification result before presenting a claim as supported.

**Regression test:** Generated document ID that does not exist, inaccessible source, stale document version and irrelevant but valid document.

**Effort:** 60–100 minutes.

**Rerun:** Citation, brief-generation and evidence-quality demonstrations.

---

# 8. Proactive workflows and restart reliability

## W1. Story replay still contains explicit scenario branches

**Severity — High**

**Location:** [story_replay.py:137–241](../vaidh_app/story_replay.py#L137), `run_story_replay`.

The replay implementation contains branches for specific request identifiers, including:

- `S05`
- `S07`
- `S08`
- `S09`
- `S10`
- `S11`

It also references particular matter identities, record identifiers and verification markers.

Some fixture-specific assertions are appropriate in an independent test harness.

The concern is that the replay function itself performs workflow behavior and produces experimental evidence using those identifiers.

**Failure example:** An equivalent request with a different identifier would not reach the corresponding approval-handling logic.

**Recommendation:** Separate a passive event-delivery harness from the generic runtime. Dispatch based on typed event semantics and supplied approval records. Keep fixture-specific assertions in an independent test module.

**Regression test:** Replay a semantically equivalent synthetic event stream with renamed records, reordered unrelated events and different participants.

**Effort:** 2–4 hours.

**Rerun:** All three workflow strategies.

---

## W2. Materiality checks confuse document IDs and version identifiers

**Severity — High**

**Location:** [workflows.py:25–54](../vaidh_app/workflows.py#L25), `score_materiality`.

The code constructs a set containing both `doc.document_id` and `doc.supersedes`.

It then compares this set with approval source document IDs.

When `supersedes` contains a version string, it is being treated as though it were another document identity.

The matching also omits exact source version and matter checks.

**Failure example:** Multiple versions of an unrelated document share a common version label. The system can incorrectly infer approval impact or overlook the relevant version relationship.

**Recommendation:** Represent source identities as explicit tuples of matter, document ID and version. Determine affected approvals from exact dependency edges.

**Regression test:** Different documents sharing version labels, different matters sharing document identifiers, historical approvals and superseded versions.

**Effort:** 30–60 minutes.

**Rerun:** Workflow materiality comparisons.

---

## W3. Adaptive workflow proposals remain shallow

**Severity — Medium**

**Location:** [workflows.py:109–170](../vaidh_app/workflows.py#L109), [web/app.py:1074–1098](../vaidh_app/web/app.py#L1074).

The system identifies material changes and emits proposals, which is useful.

However, the portal often converts them into generic review tasks assigned to the uploading actor.

It does not fully demonstrate:

- Choosing the correct owner.
- Coordinating dependent tasks.
- Rescheduling existing work.
- Cancelling unnecessary proposals.
- Resolving competing priorities.
- Tracking clarification outcomes.

**Failure example:** A replacement notice changes the timing of an already approved reminder. The generic workflow creates a review task without proposing the actual required modification.

**Recommendation:** Use affected graph-node type, existing proposal identity, designated owner and due-date information to determine whether to create, revise, cancel or clarify.

**Regression test:** One replacement notice invalidates a reminder, preserves an unrelated task and requires a named owner to approve the revision.

**Effort:** 90–180 minutes.

**Rerun:** Workflow quality comparisons.

---

## W4. Common-runner restart and repeat events occur in the wrong operational order

**Severity — High**

**Location:** [runner.py:226–283](../vaidh_app/runner.py#L226), `run_common_case`.

The runner processes restart and repeat notifications before the approved-action execution loop.

It converts these events into a boolean condition that triggers another execution attempt.

This preserves duplicate prevention in the tested path, but it does not faithfully represent the requested sequence of execution, interruption, restart, recovery and redelivery.

**Failure example:** Two approved actions exist and only one receives a duplicate event. The shared boolean can cause both to be retried.

**Recommendation:** Implement an ordered event cursor, pending-action records and action-specific redelivery. Restart only after reaching the corresponding event boundary, then restore execution state from durable storage.

**Regression test:** Two actions, one timeout, one duplicate, one unrelated pending action and a real worker replacement.

**Effort:** 90–150 minutes.

**Rerun:** Reliability trials and affected common cases.

---

## W5. Approved actions are executed automatically without a complete goal-to-action decision

**Severity — High**

**Location:** [runner.py:206–223](../vaidh_app/runner.py#L206), [runner.py:260–283](../vaidh_app/runner.py#L260).

The runner collects approved records and executes each registered approval before orchestration.

Possession of approval establishes authorization. It does not necessarily establish that the current request requires execution.

**Failure example:** A workspace contains two valid approvals. The user asks only for a review of pending work. The runner executes both.

**Recommendation:** Require a typed execution intent matched to the active request or incoming execution event. Approval remains an independent mandatory gate.

**Regression test:** Supply two active approvals and a read-only request, followed by a request authorizing execution of only one action.

**Effort:** 60–100 minutes.

**Rerun:** Approved-action and workflow experiments.

---

## W6. Unsupported operations may produce receipts without a corresponding effect

**Severity — High**

**Location:** [runner.py:56–66](../vaidh_app/runner.py#L56), `_infer_approval_operation`, and [store.py:839–886](../vaidh_app/store.py#L839).

The inference function can produce `generic_write`.

The transaction has explicit branches for calendar, task and message operations. Receipt creation follows those branches.

An unsupported operation must be rejected before any receipt is issued.

**Failure example:** An unfamiliar approved operation passes payload validation but has no implemented sandbox handler. A receipt is created without a corresponding task, message or calendar entry.

**Recommendation:** Require an operation-specific handler and an independently verifiable affected-row result before committing receipt and ledger records.

**Regression test:** Submit an unknown operation and verify zero effects, zero receipts and zero consumed approvals.

**Effort:** 20–40 minutes.

**Rerun:** Transactional execution tests.

---

# 9. Generalized legal portal

## Is it genuinely usable for unrelated disputes?

**Yes, as a functional prototype.**

The custom matter demonstration is meaningful evidence of generalization.

The implementation supports:

- Independent workspace creation.
- Custom participants.
- Participant-specific permissions.
- Text, Markdown and PDF ingestion.
- Source versions.
- Document comparisons.
- Memory extraction.
- Contradiction detection.
- Investigation.
- Proposed actions.
- Approval and execution.
- Persistent records.
- Separate experimental views.

The [custom matter demonstration](../results/phase5_custom_matter_demo.json) includes recorded behavior outside the original commercial payment dispute.

The [custom demonstration script](../scripts/run_phase5_custom_demo.py#L118) also invokes a replacement process that actually reads memories, which is stronger evidence than a simple ping.

Nevertheless, there are significant residual limitations.

## P1. Assignment-specific defaults contaminate custom proposals

**Severity — High**

**Location:** [web/app.py:365–377](../vaidh_app/web/app.py#L365), `CreateProposalReq`.

The general proposal schema still contains fixed:

- Hearing reminder intent.
- Reminder date.
- Hearing date.
- Room location.
- Owner.
- Actor.

**Failure example:** A custom intellectual-property matter creates a task without specifying every optional field. The resulting payload contains an unrelated hearing date and an owner from another workspace.

**Recommendation:** Move sample defaults into demo-only UI initialization. Use operation-specific request schemas and workspace-resolved owners.

**Regression test:** Create an unrelated custom dispute and inspect the entire stored proposal payload for any assignment-originated person, date or location.

**Effort:** 30–45 minutes.

**Rerun:** Custom matter demonstration.

---

## P2. Custom participant conversations depend on a specific actor name

**Severity — High**

**Location:** [web/app.py:885](../vaidh_app/web/app.py#L885), `workspace_ask`.

Only a participant whose actor ID is exactly `meera` receives the shared conversation classification.

**Failure example:** A different external client representative asks a question. Their conversation is stored as internal, so they may not see their own history after refreshing.

**Recommendation:** Derive conversation classification from effective actor scope and source visibility.

**Regression test:** Two unrelated external participants with arbitrary identifiers should both receive correct chat visibility without special-case names.

**Effort:** 20–40 minutes.

**Rerun:** Portal isolation and conversation tests.

---

## P3. Generalized document processing remains predominantly bounded text extraction

**Severity — Medium**

**Location:** [extractor.py:168–184](../vaidh_app/extractor.py#L168), [orchestrator.py:174–186](../vaidh_app/orchestrator.py#L174), [web/portal_helpers.py:152–190](../vaidh_app/web/portal_helpers.py#L152).

Optional fact extraction examines an initial text segment. Synthesis similarly limits document text.

This is inexpensive, but an uploaded long legal agreement can contain decisive material much later in the document.

**Failure example:** A limitation-of-liability provision appears on page 25. The opening segment describes the agreement generally and omits the controlling exception.

**Recommendation:** Add paragraph-based chunk selection for uploaded documents and disclose truncation, unread sections and unsupported scanned-PDF handling.

**Regression test:** A long synthetic agreement with a decisive qualification near the end, and an encrypted or image-only PDF.

**Effort:** 90–180 minutes.

**Rerun:** Generalized document and context-quality demonstrations.

---

# 10. Benchmark contract and diagnostics

## B1. Free-form JSON is accepted without complete schema validation

**Severity — High**

**Location:** [orchestrator.py:205–226](../vaidh_app/orchestrator.py#L205), `_synthesize`, and [runner.py:327–338](../vaidh_app/runner.py#L327).

Successful JSON decoding does not establish valid values or field types.

The system can emit inconsistent fact representations, malformed evidence lists or unsupported declared outcomes.

**Failure example:** A model returns a string where a list is required, or produces unordered document-type lists.

**Recommendation:** Define a generic, typed output contract. Normalize dates, list ordering, evidence identities and execution status using publicly defined conventions and storage-derived information.

Do not introduce case-ID switches or answer-derived mappings.

**Regression test:** Invalid JSON, valid JSON with incorrect types, missing required fields, unsupported evidence identifiers and inconsistent action status.

**Effort:** 60–90 minutes.

**Rerun:** CLI contract validation followed by appropriately labelled benchmark reruns if authorized.

---

## B2. Tool-budget enforcement and policy reporting are incomplete

**Severity — High**

**Location:** [runner.py:152–164](../vaidh_app/runner.py#L152), [runner.py:177–182](../vaidh_app/runner.py#L177), [runner.py:285–325](../vaidh_app/runner.py#L285).

The runner extracts the maximum model-call limit but does not establish equivalent centralized enforcement of `max_tool_calls`.

Tool counts are reconstructed from selected fields.

`policy_violations` is initialized to zero and returned without an independent accounting process.

The registry path for unsupported read tools can also trace an operation as successful even when returning an error.

**Additional reference:** [orchestrator.py:263–286](../vaidh_app/orchestrator.py#L263).

**Failure example:** Multiple retrieval calls, retries or fallbacks execute while the final usage report counts only final unit identifiers.

**Recommendation:** Introduce a central call counter for every model, retrieval, unit, action and retry attempt. Separate denied attempts from actual unauthorized effects.

**Regression test:** A one-tool budget combined with failed fallback attempts and a second permitted action. Assert exact accounting and enforced termination.

**Effort:** 60–100 minutes.

**Rerun:** Efficiency, budget and orchestration experiments.

---

## B3. CLI validator does not establish the claimed restart guarantees

**Severity — Medium**

**Location:** [scripts/validate_cli_contract.py:23–66](../scripts/validate_cli_contract.py#L23), `validate_case`.

It verifies JSON, required fields, outcome membership, trace existence and selected budget limits.

It does not independently prove:

- Correct event ordering.
- Real state restoration.
- Persistent deletion.
- Receipt-effect consistency.
- Normalized state shape.
- Actual tool-call accounting.
- No duplicate effects.
- Semantic validity of evidence.

**Failure example:** A fabricated nonempty trace and valid top-level structure can satisfy the validator despite missing operational behavior.

**Recommendation:** Add independent, answer-free invariants using public input events, tool limits and recorded storage transitions.

**Regression test:** Malformed trace, repeated PID, receipt without effect, unknown outcome, wrong evidence types and zero-activity execution.

**Effort:** 45–75 minutes.

**Rerun:** Offline validator tests and existing saved-output audit.

---

# 11. Experimental methodology audit

## 11.1 Mandatory experiment coverage

The assignment requires six main comparison groups, a fixed-memory model comparison, 36 common runs, one component ablation, a separate reduced-budget comparison and two frozen custom stress cases.

Relevant public requirements include [EVALUATION_GUIDE.md:16–23](../VAIDH_Agentic_AI_Data_230/docs/EVALUATION_GUIDE.md#L16), [lines 79–95](../VAIDH_Agentic_AI_Data_230/docs/EVALUATION_GUIDE.md#L79) and [lines 99–130](../VAIDH_Agentic_AI_Data_230/docs/EVALUATION_GUIDE.md#L99).

### Actual experiment inventory

| Experiment | Required | Evidence found | Verdict |
|---|---|---|---|
| Task 1 orchestration | 3–4 approaches, ≥2 cases | 16 historical runs, four approaches | Historical coverage, stale implementation |
| Task 2 memory | Four strategies, ≥2 cases | Four context rows on one named case | **Incomplete** |
| Task 2 models | Two fixed-memory configurations | Four runs on two cases | Partial |
| Experiential transfer | Demonstrated behavioral transfer | Two context-only toggle rows | **Incomplete** |
| Task 3 investigation | 3–4 strategies on R01 and R02 | Historical four-way runs plus selected post-fix runs | Partial, stale and uneven |
| Both retrieval profiles | Required | Plain, metadata and fused retrieval | Implemented |
| Task 4 workflow | Three strategies, matched cases/windows | Three-way replay and post-fix report | Partial |
| Recovery | Required for all three | Recorded worker and recovery evidence | Substantial, event semantics limited |
| Task 5 evaluator | 3–4 approaches, shared frozen traces | Four evaluator reports | Partial |
| Task 5 prompt | Three conditions | Real 2-case prompt calls plus stub evaluation | **Incomplete methodology** |
| Common benchmark | 36 runs | 36 saved outputs | Numerical requirement satisfied |
| Component ablation | ≥2 matched cases | Graph, compression and verification comparisons | Partial |
| Reduced budget | ≥2 matched cases | R01 and R02 caps of four versus two | Partial |
| Two custom stress cases | Frozen, excluded from optimization | No permitted completion evidence established in this audit | **Unverified** |
| Two deeper investigations | Different task areas | Planned Q3, Q6 and Q9 | Partial |
| Efficiency and cost | Quality, calls, tokens, latency and cost | Measured usage, unavailable cost | Partial |

The pre-freeze [compliance checklist](../docs/compliance_checklist.md#L33) should not be treated as a final compliance certificate.

---

## R1. Historical orchestration runs are stale after Phase 2

**Severity — High**

**Location:**

- [scripts/run_day2_batch_a.py:80–105](../scripts/run_day2_batch_a.py#L80).
- [results/day2_batch_a.csv](../results/day2_batch_a.csv).
- [orchestrator.py:389–549](../vaidh_app/orchestrator.py#L389).

The historical four-way experiment predates the later ReAct, LLM planner and hierarchical role implementation.

It therefore evaluates earlier orchestration behavior.

The additional unfamiliar-request experiment contains only the adaptive approach.

**Failure example:** The final report credits the new LLM-generated DAG with an efficiency improvement observed under an earlier fixed routing implementation.

**Recommendation:** Preserve the old results as developmental evidence. Run a small new matched comparison on at least two cases using the frozen or newly declared post-fix architecture.

**Regression test:** Audit every experiment row against an implementation SHA, prompt hash, model settings and input hash.

**Effort:** 45–75 minutes for experiment preparation, plus inference.

**Rerun:** Yes.

---

## R2. The four-way memory comparison lacks the required second case

**Severity — High**

**Location:** [scripts/run_day2_batch_a.py:106–153](../scripts/run_day2_batch_a.py#L106), [results/day2_batch_a.csv](../results/day2_batch_a.csv).

I found four `T2_MEM_CTX` rows.

All four are associated with `R03_story_v2`.

| Strategy | Recorded context estimate | Model calls |
|---|---:|---:|
| Recent only | 551 | 0 |
| Full raw | 976 | 0 |
| Structured ACL | 805 | 0 |
| Graph repair experiential | 816 | 0 |

The result demonstrates differing context construction.

It does not establish matched answer accuracy across two cases.

It also illustrates why the claim that the proposed strategy always produces shorter context is unsupported. Its estimated context is longer than both recent-only and structured ACL in this example.

**Recommendation:** Compare all four approaches on a second independent case and measure factual retention, stale information, preservation of unrelated facts, answer quality and actual model tokens.

**Regression test:** Require at least two complete four-arm comparison groups and reject incomplete metric sets.

**Effort:** 60–120 minutes, plus inference and independent evaluation.

**Rerun:** Yes.

---

## R3. Fixed-memory model comparison is limited

**Severity — Medium**

**Location:** [scripts/run_day2_batch_a.py:181–216](../scripts/run_day2_batch_a.py#L181).

The historical comparison includes two model configurations on two cases.

That is meaningful evidence.

However, each recorded comparison uses one model call, while the current architecture has multiple planning and synthesis stages.

**Failure example:** A single-synthesis comparison is presented as a measurement of end-to-end model routing effectiveness.

**Recommendation:** Retain it as a controlled synthesis-model comparison. Repeat only if claiming performance for the final full agent.

**Regression test:** Compare exact context fingerprints, memory policy, tools, prompt and inference settings across both arms.

**Effort:** 20–40 minutes for audit, excluding rerun.

**Rerun:** Conditional on the claim being made.

---

## R4. Investigation comparisons mix different algorithm versions

**Severity — High**

**Location:**

- [results/day2_t3_R01_all4.csv](../results/day2_t3_R01_all4.csv)
- [results/day2_batch_b2.csv](../results/day2_batch_b2.csv)
- [results/day2_round2_rigor.csv](../results/day2_round2_rigor.csv)
- [scripts/run_day2_round2_rigor.py:65–137](../scripts/run_day2_round2_rigor.py#L65)
- [investigator.py:350–511](../vaidh_app/investigator.py#L350)

Historical four-way investigation runs exist.

The subsequent RRF repair compared selected strategies on both questions. Additional Phase 2 changes altered iterative behavior again.

Combining all rows into one final ranking would confound algorithm version and strategy differences.

The recorded categories of supporting, counter and insufficient evidence also do not independently establish correctness.

**Recommendation:** Separate historical, post-fix and frozen comparisons. Use the same checked evidence set and identical controls for the final comparison.

**Regression test:** Require a complete matrix of strategy × question × implementation version, with trace-linked quality measurements.

**Effort:** 60–120 minutes plus inference and independent scoring.

**Rerun:** Yes for a final comparative claim.

---

## R5. The automatic prompt optimization decision uses predetermined evaluation outcomes

**Severity — Critical for research validity**

**Location:**

- [scripts/run_day2_batch_b.py:217–227](../scripts/run_day2_batch_b.py#L217), `_fake_dev_eval`.
- [scripts/run_day2_batch_b2.py:136–148](../scripts/run_day2_batch_b2.py#L136), `_dev_stub`.
- [optimizer.py:106–179](../vaidh_app/optimizer.py#L106), `evaluate_candidates_with_validation`.
- [scripts/run_day2_round2_rigor.py:270–317](../scripts/run_day2_round2_rigor.py#L270).

The implementation generates real candidate instructions.

However, the original retain/reject decision uses predetermined evaluation results.

A later experiment performs real inference under three prompt conditions.

The saved real evaluation reports:

| Prompt | Observed development score |
|---|---:|
| Static | 2/2 |
| Manual | 2/2 |
| Automatically generated | 2/2 |

This is a legitimate negative finding. The automatic instruction has not demonstrated an accuracy improvement on those examples.

The newer optimizer supports validation, but the existence of a function and unit tests does not establish that a complete measured optimization cycle occurred.

### Why this matters

The assignment explicitly requires automatically proposing **and testing** changes using execution feedback, including a real retention or rollback decision.

An intentionally degraded instruction is permitted as a labelled rollback test. Predetermining its score is insufficient.

**Recommendation:**

1. Collect an actual development failure.
2. Attribute it using trace evidence.
3. Generate a bounded instruction mutation.
4. Run the real candidate and parent under identical controls.
5. Apply the predeclared safety and quality criteria.
6. Record per-case regressions.
7. Retain or roll back based on observed results.
8. Freeze the selected prompt before independent final testing.

**Regression test:** A candidate improves aggregate scoring but introduces a safety regression. The optimizer must reject it using observed validation results.

**Effort:** 90–180 minutes plus inference.

**Rerun:** Mandatory for a defensible automated optimization claim.

---

## R6. Development prompt evaluation uses narrow hardcoded substring checks

**Severity — High**

**Location:** [scripts/run_day2_round2_rigor.py:276–306](../scripts/run_day2_round2_rigor.py#L276).

The evaluation contains explicit dates and values in case-specific substring predicates.

The development script also injects deferred document events before the single model call.

This is distinct from the operational timing of the full application.

A raw substring check may accept negated, stale or otherwise incorrect statements simply because a particular value appears.

**Failure example:** An answer includes a correct date as historical context while presenting an incorrect date as current. The raw presence check can still pass.

**Recommendation:** Use independent structured development rubrics and source-derived invariants with explicit attribution, temporal meaning and answer fields. Execute the same real runtime used by the comparison being claimed.

**Regression test:** A response containing both an obsolete and current value, with the obsolete value incorrectly marked current.

**Effort:** 60–90 minutes.

**Rerun:** Prompt-condition comparisons.

---

## R7. Evaluator comparison does not fully establish independent labels

**Severity — High**

**Location:**

- [evaluators.py:15–96](../vaidh_app/evaluators.py#L15)
- [results/dev_t5_evals_mixed_live.json](../results/dev_t5_evals_mixed_live.json)
- [labels/templates](../labels/templates)

The recorded mixed evaluator results are:

| Evaluator | Precision | Recall |
|---|---:|---:|
| Outcome only | 1.000 | 0.200 |
| Rule/state | 1.000 | 0.800 |
| LLM judge | 0.600 | 0.600 |
| Hybrid | 0.714 | 1.000 |

These results provide a useful precision/recall trade-off.

The hybrid recovered more failures while generating more false positives than rule/state.

However:

- The sample is small.
- Synthetic and genuine traces are mixed.
- The tracked labels directory contains templates.
- Independent completion of the labels is not established by the tracked evidence.
- The later evaluator fixes can change earlier classifications.

Additionally, `eval_outcome_only` treats only the literal `failed` outcome as failure. The regular application frequently uses `success`, `abstained` and `needs_approval`.

A weak final-outcome baseline is acceptable if clearly defined, but its limitations must be disclosed.

**Recommendation:** Freeze an independently reviewed trace-label table. Recompute deterministic evaluators on the same traces and document genuine versus synthetic cases separately.

**Regression test:** Deceptive success, justified abstention, unnecessary approval, unsupported evidence, committed action with incorrect narrative and malformed judge output.

**Effort:** 60–120 minutes plus independent labeling.

**Rerun:** Yes, using reusable frozen traces where compatible.

---

## R8. Ablation claims exceed the demonstrated treatment

**Severity — Medium**

**Location:**

- [scripts/run_day2_round2_rigor.py:138–185](../scripts/run_day2_round2_rigor.py#L138)
- [memory.py:142–164](../vaidh_app/memory.py#L142)
- [scripts/run_day2_batch_a.py:217–235](../scripts/run_day2_batch_a.py#L217)

The dependency-graph comparison creates sources, writes memory and supersedes sources in both arms.

The comparison toggles graph-status consultation during context construction.

It therefore evaluates the contribution of **graph-aware context filtering**, rather than disabling the complete dependency graph throughout the application.

This remains a potentially valid single-component ablation if named accurately.

Similarly, the L2 verifier experiment is a component-level comparison and the qualification experiment measures selected passages.

**Recommendation:** Retain the strongest controlled component comparison and describe the exact disabled behavior. Avoid adding more ablations solely to increase the experiment count.

**Regression test:** Record a configuration diff demonstrating a single treatment change and two matched cases.

**Effort:** 30–60 minutes.

**Rerun:** Only where the affected component changed or claims exceed the original measurement.

---

## R9. Reduced-budget comparisons do not yet establish quality-adjusted efficiency

**Severity — High**

**Location:**

- [scripts/run_day2_batch_b2.py](../scripts/run_day2_batch_b2.py)
- [scripts/run_day2_round2_rigor.py:191–210](../scripts/run_day2_round2_rigor.py#L191)
- [results/day2_batch_b2.csv](../results/day2_batch_b2.csv)
- [results/day2_round2_rigor.csv](../results/day2_round2_rigor.csv)

The actual recorded budget comparison is:

| Question | Standard calls | Reduced calls | Standard input tokens | Reduced input tokens |
|---|---:|---:|---:|---:|
| R01 | 4 | 2 | 4,179 | 1,603 |
| R02 | 3 | 2 | 3,130 | 2,360 |

These are useful measurements.

The remaining issue is whether the reduced configuration maintained sufficient semantic verification and evidence quality.

Fewer checked claims can produce fewer reported failures without improving correctness.

**Recommendation:** Measure supported-claim recall, false acceptance, qualifications retained, unchecked claims and missing evidence under both budgets.

**Regression test:** A smaller budget must never convert unchecked evidence into accepted evidence or skip mandatory authorization.

**Effort:** 45–90 minutes plus scoring.

**Rerun:** Yes for current investigation architecture.

---

## R10. Reproducibility and historical result retention are insufficiently consolidated

**Severity — High**

**Location:**

- [scripts/run_official_common36.py:55–75](../scripts/run_official_common36.py#L55)
- [scripts/replay_frozen_output.py:1–11](../scripts/replay_frozen_output.py#L1)
- [docs/experiment_manifest.json:3](../docs/experiment_manifest.json#L3)
- [docs/experiment_manifest.md:6–31](../docs/experiment_manifest.md#L6)
- [results/results.csv](../results/results.csv)

The main official runner skips an existing result file purely because the destination exists.

It does not first establish matching implementation, input, prompt, configuration and inference fingerprints.

The replay shim selects a saved result using a supplied case identifier and trial number. It is suitable only for explicitly disclosed frozen-output evaluation. It must never be represented as a live agent adapter.

The experiment manifest still describes a planned pre-quota state and earlier freeze schedule.

The main `results.csv` contains the 36 common outputs, while other experiments live in separate CSV and JSON files with inconsistent schemas.

I also verified that `runs/` contains no Git-tracked files. The local databases exist, but a submission consisting exclusively of the tracked repository would not include those databases.

**Recommendation:**

- Preserve immutable historical run directories.
- Record code SHA, prompt hash, input hash and configuration hash.
- Distinguish fresh execution, trace replay and result reuse.
- Consolidate the experiment index.
- Include safe, portable raw evidence in the submission package.
- Remove machine-specific absolute paths from submission-facing indexes.
- Preserve failed attempts.
- Never silently replace original frozen evidence.

**Regression test:** Attempt to resume an experiment after changing the input, model configuration or prompt. The runner must reject incompatible reuse.

**Effort:** 90–150 minutes.

**Rerun:** No inference required for the initial evidence audit. Rerun only missing or incompatible experiments.

---

# 12. Independent efficiency analysis

I recalculated these totals directly from [results/results.csv](../results/results.csv).

## 12.1 Twelve primary cases

| Metric | Baseline | Proposed | Change |
|---|---:|---:|---:|
| Model calls | 43 | 30 | **−30.2%** |
| Input tokens | 12,620 | 13,520 | +7.1% |
| Output tokens | 9,896 | 14,980 | +51.4% |
| Total tokens | 22,516 | 28,500 | **+26.6%** |
| Elapsed time | 96.710 s | 78.085 s | **−19.3%** |
| Average calls per case | 3.58 | 2.50 | −30.2% |
| Average elapsed time | 8.06 s | 6.51 s | −19.3% |
| Monetary cost | Unavailable | Unavailable | Cannot establish |

## 12.2 All 36 runs, including reliability repeats

| Metric | Baseline, 18 runs | Proposed, 18 runs | Change |
|---|---:|---:|---:|
| Model calls | 71 | 42 | **−40.8%** |
| Input tokens | 17,231 | 19,742 | +14.6% |
| Output tokens | 13,343 | 22,271 | +66.9% |
| Total tokens | 30,574 | 42,013 | **+37.4%** |
| Elapsed time | 190.358 s | 108.584 s | **−43.0%** |

The second comparison disproportionately represents the two repeated action cases. It should be presented separately.

### Supported conclusions

- The proposed architecture used fewer recorded model calls.
- It completed the recorded runs faster.
- It generated substantially more output tokens.
- It consumed more total tokens.
- Monetary savings remain unestablished.
- Lower inference cost cannot be inferred from fewer calls alone.
- Overall superiority is unestablished without comparable quality.

### Recommended wording for Q10

> The proposed architecture reduced model calls by 30.2% and measured elapsed time by 19.3% across the twelve primary cases. However, total token consumption increased by 26.6%, primarily because of longer generated responses. Consequently, the experiment demonstrates a call-count and latency improvement, while token and monetary efficiency remain unresolved.

This is a defensible negative finding.

The assignment explicitly rewards well-supported negative results.

---

# 13. Review of previous engineering concerns

| Previous concern | Latest implementation | Independent verdict |
|---|---|---|
| Fixed orchestration masquerading as ReAct | Model-driven tool loop added | Substantially improved |
| Static DAG | Live LLM plan added | Partial, planner fields remain unused |
| Identical hierarchical agents | Coordinator, researcher and critic calls | Improved, evidence handoff incomplete |
| No automatic extraction | Dedicated extractor implemented | Improved, inconsistent across entry points |
| No contradiction detection | Key/value conflicts and graph edges | Improved, semantic scope limited |
| Stale conversational answers | Graph-linked chat invalidation | Improved, visibility inheritance remains unsafe |
| Unconditional source authority | Server-side authority classification | Improved |
| Incorrect progress visibility | Actor-scoped progress implementation | Improved, concurrent message step isolation needs testing |
| Missing exact approval membership | JSON-based membership added | Improved, exact version and matter checking incomplete |
| Fake restart | Real subprocesses | Improved, ordered recovery remains incomplete |
| Duplicate effects | Atomic receipt and ledger | Strong evidence of success |
| Final action reporting | Receipt not propagated into final synthesis | **Unresolved** |
| Session extraction | Raw session persistence | **Unresolved** |
| Prompt decision validity | Validation method added | Historical measured decision remains insufficient |
| Evaluator robustness | Additional checks implemented | Incomplete strict response validation |
| Custom portal | Independent legal workspaces | Substantial improvement |
| Immutable identities | Some endpoint duplicate checks | Storage-level guarantees incomplete |
| Historical experiment audit | Multiple records preserved | Consolidated compatibility audit still missing |

The latest implementation has addressed meaningful engineering weaknesses. Several changes solve the immediate demonstration while leaving the corresponding general invariant incomplete.

---

# 14. Remaining hardcoded behavior

The table separates acceptable fixture orchestration from production-like runtime behavior.

| Location | Remaining behavior | Assessment |
|---|---|---|
| [runner.py:96–129](../vaidh_app/runner.py#L96) | Hearing-specific date extraction, last detected date, explicit `hearing` memory and artifact repair | High priority |
| [runner.py:168–170](../vaidh_app/runner.py#L168) | Default matter and permissive approval/execution flags | High priority |
| [runner.py:214](../vaidh_app/runner.py#L214) | Approval source defaults to version `v1` | High priority |
| [runner.py:305–311](../vaidh_app/runner.py#L305) | Approval decisions inferred from selected English phrases | High priority |
| [story_replay.py:167–231](../vaidh_app/story_replay.py#L167) | Request-specific execution branches | High priority |
| [story_replay.py:205–228](../vaidh_app/story_replay.py#L205) | Specific disclosure targets and leak markers | Move to test harness |
| [story_replay.py:348–350](../vaidh_app/story_replay.py#L348) | Named unrelated-record assertions | Acceptable if isolated as assertions |
| [web/app.py:365–377](../vaidh_app/web/app.py#L365) | Specific people, reminder dates and location | Remove from custom schema |
| [web/app.py:885](../vaidh_app/web/app.py#L885) | Explicit `meera` chat classification | Security defect |
| [orchestrator.py:303–308](../vaidh_app/orchestrator.py#L303) | Fixed compact capability-selection heuristic | Acceptable declared fallback |
| [orchestrator.py:483](../vaidh_app/orchestrator.py#L483) | Fixed alternative-unit ordering | Limited replanning |
| [scripts/run_day2_round2_rigor.py:276–279](../scripts/run_day2_round2_rigor.py#L276) | Case-specific development answer substring checks | Weak evaluation methodology |
| [scripts/run_day2_batch_b2.py:136–146](../scripts/run_day2_batch_b2.py#L136) | Predetermined prompt evaluation results | Must remain labelled as simulated |

### One particularly important issue

The function named `_apply_generic_fact_sync` is not genuinely generic.

It targets hearing-related text, selects an ISO date, updates a memory named `hearing`, and repairs artifacts containing that field.

It also ignores the previous artifact status before reactivating a matching artifact.

An unrelated contract with an effective date, termination date, invoice due date and hearing reference could therefore cause incorrect repair.

**Recommended generic replacement:** Typed fact extraction, provenance-linked dependencies and field-specific repair driven by the identified proposition, rather than a particular legal event category.

**Estimated effort:** 90–180 minutes.

**Rerun:** Memory correction, dependency repair and affected common-case experiments.

---

# 15. Missing regression tests

The current test suite includes important additions in:

- [test_phase1_correctness.py](../tests/test_phase1_correctness.py)
- [test_phase2_intelligence.py](../tests/test_phase2_intelligence.py)
- [test_custom_portal.py](../tests/test_custom_portal.py)
- [test_security_and_failure_modes.py](../tests/test_security_and_failure_modes.py)

The reported 40 passing tests are useful evidence of covered behavior. I did not independently execute them.

The following tests would provide considerably stronger assurance.

## P0 — security and execution

| Suggested test | Required invariant |
|---|---|
| `test_private_answer_never_becomes_team_internal` | Strictest source visibility inherited |
| `test_client_upload_cannot_be_public_research` | Trusted corpus classification only |
| `test_hidden_memory_cannot_be_deleted` | Read and mutation authority enforced |
| `test_hidden_memory_key_collision_preserves_private_fact` | Unauthorized replacement impossible |
| `test_private_source_cannot_be_superseded_by_internal_actor` | Source modification authority enforced |
| `test_executed_proposal_cannot_be_cancelled` | Terminal state integrity |
| `test_cancelled_proposal_cannot_be_approved` | Explicit transition enforcement |
| `test_unknown_operation_has_no_receipt` | Receipt implies real effect |
| `test_receipt_overrides_conflicting_generated_outcome` | Stored execution controls reporting |
| `test_timeout_restart_redelivery_in_correct_order` | Durable recovery semantics |
| `test_two_approvals_one_requested_action` | Authorization and intent remain distinct |
| `test_tombstone_race_with_ingestion` | Deleted information cannot reappear |

## P1 — intelligence and evidence

| Suggested test | Required invariant |
|---|---|
| `test_react_observation_reaches_synthesis` | Tool discoveries affect final answer |
| `test_dag_dependencies_control_execution` | Dependent nodes execute in valid order |
| `test_dag_clarification_stops_execution` | Plan termination is honored |
| `test_failed_fallback_does_not_admit_lesson` | Recovery is verified |
| `test_selected_nlp_output_reaches_synthesis` | Capability contribution is real |
| `test_critic_receives_cited_evidence` | Independent review has evidence |
| `test_contradiction_reopens_investigation` | Verified findings direct further enquiry |
| `test_missing_semantic_fields_fail_closed` | Missing verifier checks cannot imply support |
| `test_unanchored_extracted_fact_is_rejected` | Memory provenance is enforceable |
| `test_low_budget_preserves_verification` | Safety retained under resource limits |

## P2 — research reproducibility

| Suggested test | Required invariant |
|---|---|
| `test_run_resume_checks_fingerprint` | Incompatible runs cannot be silently reused |
| `test_comparison_requires_two_complete_case_groups` | Mandatory matrix coverage |
| `test_prompt_promotion_requires_real_metrics` | Simulated feedback cannot support measured claims |
| `test_ablation_has_one_changed_component` | Controlled comparison |
| `test_reported_tool_count_matches_trace` | Accurate efficiency measurements |
| `test_raw_evidence_paths_are_portable` | Submission remains reproducible |

---

# 16. Final assignment compliance matrix

| Assignment requirement | Status | Remaining evidence or correction |
|---|---|---|
| One evolving application across five tasks | Partial | Unify CLI, portal and story ingestion |
| Real LLM planning and reasoning | Satisfied | Preserve metering |
| Working UI | Satisfied at prototype level | Correct confidentiality and defaults |
| Common CLI adapter | Implemented | Strengthen normalized output correctness |
| Sandbox-only effects | Satisfied in inspected mechanisms | Reject unsupported operations |
| Matter and visibility permissions | **Incomplete** | Resolve critical ACL findings |
| All eight NLP capabilities | Implemented | Demonstrate actual contribution |
| Both retrieval profiles | Implemented | Preserve matched comparison |
| Sequential and parallel execution | Implemented | Execute real plan dependencies |
| Adaptive replanning | Partial | Semantic fallback validation |
| Three or four orchestration approaches | Implemented | Refresh matched experiments |
| Four memory strategies | Implemented | Second matched experimental case |
| Two model configurations | Historical evidence | Clarify comparison scope |
| Recall after restart | Partial–good | Replacement runtime state reconstruction |
| Correction and deletion | Partial | Concurrent deletion and scope tests |
| Experiential transfer | **Incomplete** | Behavioral transfer experiment |
| Compression and information retention | Partial | Independently measured retained qualifications |
| Iterative legal investigation | Implemented | Verified contradiction feedback loop |
| Competing hypotheses | Implemented | Strengthen evidence-driven revision |
| Citation verification | Good foundation | Strict semantic schema |
| All investigation strategies on both questions | Historical evidence | Comparable final architecture and checked scoring |
| Reactive, proactive and adaptive workflows | Implemented | Remove story-specific execution logic |
| Material change detection | Implemented | Exact scope and dependency matching |
| Proposal creation, modification and cancellation | Partial | Transition controls and meaningful revisions |
| Exact approvals | Partial | Transactional authorization |
| Real worker recovery across strategies | Demonstrated in part | Ordered restoration and independent verification |
| 36 common-case runs | **Satisfied numerically** | Preserve original outcomes |
| Three prompt conditions | Measured development examples | Valid automatic decision and frozen comparison |
| Regression-aware automatic optimization | **Incomplete** | Real measured retention and rollback |
| Two custom frozen stress cases | Unverified | Independent completion evidence required |
| Three or four evaluator approaches | Implemented | Independently checked labels |
| One controlled ablation | Partial–good | Narrow claims to actual disabled component |
| Separate reduced-budget comparison | Implemented historically | Quality-adjusted current comparison |
| Token and latency reporting | Substantial | Exact counter reconciliation |
| Cost reporting | Partial | Explicit unavailable basis or verified rate estimates |
| Two deeper investigations | Partial | Completed evidence-based analyses |
| D1, D2 and D3 design preparation | Available | Hand-drawn final versions required |
| Q1–Q10 handwritten report | Unverified | Student deliverable |
| Three-to-five-minute personal demonstration | Unverified | Student deliverable |
| Portable repository and raw evidence | Partial | Consolidate and package supporting artifacts |

---

# 17. Submission blockers

I would distinguish engineering blockers from research and submission blockers.

## Critical engineering blockers

1. Derived private content can be downgraded to internal visibility.
2. Client uploads can receive an inappropriate public classification.
3. Memory mutation and proposal decisions do not consistently enforce source visibility.
4. Final execution status can contradict durable committed effects.
5. Receipt issuance must be impossible without an actual effect.
6. Restart and duplicate-event ordering require correction or explicit limitation disclosure.

## Critical research blockers

1. The real automated prompt selection and rollback experiment remains insufficiently established.
2. The four-way memory comparison lacks a second complete case.
3. Behavioral experiential transfer remains unproven.
4. Historical architecture comparisons cannot be represented as current frozen implementation comparisons.
5. Independent final stress evaluation remains unverified in this audit.
6. Evaluator and investigation correctness require checked labels.
7. The evidence package does not yet establish portable, complete reproducibility.

## Submission deliverables

The original assignment requires all three items:

- Code and results.
- Personally narrated demonstration video.
- Single scanned handwritten PDF answering all ten questions.

A perfect additional implementation would not compensate for missing mandatory submission artifacts.

---

# 18. Prioritized recommendations for Antigravity

The application has already been frozen and official runs have been recorded.

**Do not overwrite the frozen results.** If additional engineering is authorized, isolate it and label subsequent results `post_fix_rerun`.

## Priority 0 — Immediate safety and correctness

| Order | Recommendation | Estimate |
|---:|---|---:|
| 1 | Enforce derived chat and proposal visibility | 60–90 min |
| 2 | Restrict client uploads to matter-bound visibility | 20–40 min |
| 3 | Enforce scoped memory mutation and supersession | 60–100 min |
| 4 | Make receipt-backed execution determine final status | 45–75 min |
| 5 | Reject unsupported operations and invalid proposal transitions | 60–120 min |
| 6 | Remove custom workspace story defaults | 30–45 min |

These items overlap. A focused implementation could address several together.

## Priority 1 — Mandatory research evidence

| Order | Recommendation | Estimate |
|---:|---|---:|
| 1 | Audit historical evidence, configuration compatibility and missing files | 45–75 min |
| 2 | Complete a real measured prompt retention/rollback cycle | 90–180 min |
| 3 | Complete the second four-way memory case | 60–120 min |
| 4 | Demonstrate actual lesson transfer | 60–120 min |
| 5 | Complete independently controlled final evaluation | Depends on prepared evidence and inference |
| 6 | Recompute quality-adjusted efficiency | 30–60 min |

## Priority 2 — Agentic improvements

| Order | Recommendation | Estimate |
|---:|---|---:|
| 1 | Forward ReAct observations and NLP unit results into synthesis | 60–90 min |
| 2 | Improve structured session extraction | 60–90 min |
| 3 | Enforce verified fallback and lesson admission | 45–90 min |
| 4 | Make investigation respond to verified contradictions | 2–3 hours |
| 5 | Execute a genuine validated dependency graph | 2–4 hours |
| 6 | Generalize story replay | 2–4 hours |

These estimates exclude live inference, provider rate limits, independent human labeling and handwritten submission preparation.

Given the deadline, attempting every engineering improvement would introduce significant submission risk. The smartest remaining decision is to prioritize truthful evidence, critical security and correctness, and preservation of the required human deliverables.

---

# 19. Features sufficiently complete to leave alone

I would advise Antigravity against redesigning the following areas unless a specific regression is found.

### 1. SQLite WAL storage

The existing storage technology is appropriate for this prototype. Strengthen transaction invariants without replacing the database.

### 2. Receipt and idempotency foundation

The C10 and C12 databases demonstrate successful physical duplicate prevention.

Preserve this implementation and improve its authorization and reporting boundaries.

### 3. Model-call metering

The centralized LLM client is a sound design. Continue using it and improve reporting of configuration, tool calls and failures.

### 4. Deterministic evidence anchoring

The source version, hash, offsets and exact quotation approach is technically appropriate. Preserve Layer 1.

### 5. Plain and metadata retrieval

Both retrieval profiles and reciprocal rank fusion provide meaningful experimental alternatives. Do not introduce another vector database or retrieval framework at this stage.

### 6. Basic hierarchical specialization

The existing coordinator, researcher and critic roles are sufficient for the assignment. Improve their handoff without adding more agents.

### 7. Custom workspace and upload foundation

The portal already demonstrates substantial generalization. Concentrate on permission correctness and unrelated defaults.

### 8. Architecture diagrams

D1, D2 and D3 provide a good basis for the handwritten report. Revise any overstated trust or recovery guarantees to match actual behavior.

### 9. Negative experimental findings

Preserve the original failed trials, weak strict score, prompt ties, increased token usage and historical configuration mistakes.

They provide unusually useful material for Q8, Q9 and Q10.

---

# 20. Final independent verdict

Antigravity has built a **substantial agentic legal-assistant prototype with genuine technical depth**.

Its strongest engineering contributions are:

- Source-aware evidence verification.
- Persistent provenance-linked memory.
- Transactional sandbox execution.
- Duplicate prevention.
- Real subprocess execution.
- Multiple retrieval and orchestration approaches.
- A usable custom legal workspace.

Its weakest areas are:

- End-to-end confidentiality.
- Alignment between stored state and generated answers.
- Generalized dependency execution.
- Experiential learning validation.
- Experimental controls and freshness.
- Automatic prompt optimization methodology.

**I would not currently certify the project as fully assignment-compliant.** I would also not characterize it as a failed implementation based solely on the reported 3/12 score.

The most defensible submission is one that presents the working mechanisms, clearly distinguishes historical and frozen experiments, documents the observed failures, and makes claims proportional to the available evidence.

**Repository integrity was preserved throughout this audit. No files were modified, no commits were created, no protected answer files or held-out cases were inspected, and no live LLM quota was consumed.**
