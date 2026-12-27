# Codex Independent Audit Resolution Matrix (`docs/CODEX_AUDIT_RESOLUTION.md`)

Tracks **every** finding from `docs/CODEX_INDEPENDENT_AUDIT.md` (independent review of commit `5076eeb`).

> **Historical Baseline Preserved:** Original tag `v1.0-final-freeze` (commit `b9940a6`), all 36 recorded `COMMON_36` benchmark runs (`results/results.csv`, `results/official_common36_outputs/`, `results/official_scores/`), and strict `common/check.py` `t1` scores (`3/12` for both `baseline` and `proposed`) remain **completely untouched**. All fixes below are **post-evaluation engineering corrections** — NOT an untouched blind evaluation. Zero `C01–C12` runtime branches or protected answer-key fields are used.

Status vocabulary: `fixed` · `partially_fixed` · `pending_phase_2` · `pending_phase_3` · `pending_phase_4` · `deferred` · `not_reproducible`

---

## 1. Security & Authorization (`S1–S8`)

| ID | Severity | Status | Root Cause | Changed Files / Functions | Regression Tests | Required Reruns | Remaining Limitations |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **S1** | P0 | `fixed` | `workspace_ask()` assigned `turn_vis` without inheriting strictest visibility of contributing docs, memories, lessons, and prior turns | `vaidh_app/web/app.py` (`workspace_ask`), `vaidh_app/orchestrator.py` (`run` returns `lesson_visibilities_used`) | `test_private_answer_never_becomes_team_internal` | N/A (portal security) | Ordinary actor simulation remains local role-switching, not multi-user auth |
| **S2** | P0 | `fixed` | Client uploads/participants could specify `public_research` visibility on matter-bound records | `vaidh_app/schemas.py` (`ClientVisibility`), `vaidh_app/acl.py` (`can_read`), `vaidh_app/store.py` (`add_document`, `write_memory`), `vaidh_app/web/app.py` (`_ingest_document_shared`) | `test_client_upload_cannot_be_public_research` | N/A | Public corpus reads remain read-only from dataset files |
| **S3** | P0 | `fixed` | `write_memory` / `delete_memory` lacked actor-scoped read/modify/visibility checks inside `BEGIN IMMEDIATE`, allowing hidden private memory overwrite/deletion | `vaidh_app/acl.py` (`can_modify_resource`), `vaidh_app/store.py` (`write_memory`, `delete_memory`), `vaidh_app/extractor.py` (`ingest_document_facts_and_detect_contradictions`), `vaidh_app/web/app.py` (`workspace_delete_memory`) | `test_hidden_memory_cannot_be_deleted`, `test_hidden_memory_key_collision_preserves_private_fact`, `test_tombstone_race_with_ingestion` | Task 2 memory/restart check | None inside single-DB SQLite WAL scope |
| **S4** | P0 | `fixed` | Proposal approve/cancel/execute lacked explicit state-transition table, proposal visibility check, and atomic transitions | `vaidh_app/store.py` (`PROPOSAL_TRANSITIONS`, `InvalidProposalTransitionError`, `decide_proposal_atomic`), `vaidh_app/web/app.py` (`workspace_proposal_decide`) | `test_executed_proposal_cannot_be_cancelled`, `test_cancelled_proposal_cannot_be_approved`, `test_separated_approval_execution_stale_invalidation_and_idempotency` | Task 4 workflow check | `stale` proposal execution now returns HTTP `409 Conflict` |
| **S5** | P0 | `fixed` | `execute_approved_action_atomic` checked write permission outside txn and did not re-verify source read-visibility, matter, or hash before idempotency reconciliation | `vaidh_app/store.py` (`execute_approved_action_atomic`), `vaidh_app/schemas.py` (`ApprovalRecord.delegated_execution`), `vaidh_app/worker.py` | `test_exact_document_version_materiality_matching_and_no_literal_actor` | Task 4 / `C10`, `C12` | Delegated execution requires explicit trusted flag |
| **S6** | P0 | `fixed` | Superseding a document did not verify actor modify rights over the superseded version or prevent visibility downgrades | `vaidh_app/store.py` (`add_document`), `vaidh_app/web/app.py` (`_ingest_document_shared`) | `test_private_source_cannot_be_superseded_by_internal_actor` | Task 2 / Task 4 | Immutability conflict raises `ValueError` on differing SHA-256 |
| **S7** | P0 | `fixed` | `/api/lab/runs`, `/api/lab/datasets`, `/api/lab/dataset/{name}` lacked server-side `_require_dev_inspector()` gating | `vaidh_app/web/app.py` (`_require_dev_inspector`, lab endpoints) | `test_lab_datasets_path_traversal_blocked`, `test_custom_matter_lab_runs_gated_check` | N/A | Dev flag controlled by server `.env` (`VAIDH_ENABLE_DEV_INSPECTOR`, default `false`) |
| **S8** | P1 | `partially_fixed` | Portal accepts `actor_id` query/body param as a local role-switching simulation without session tokens/passwords | `vaidh_app/web/index.html` (explicit local role-switching simulation notice banner), `vaidh_app/schemas.py` (fail-closed `ActorScope` defaults) | Verified by UI banner + fail-closed `ActorScope` | N/A | Explicitly documented as trusted local simulation (not production auth) per assignment scope |

## 2. Benchmark & Operational Correctness (`C03`, `C10`, `W2`, `W4–W6`, `B1–B3`)

| ID | Severity | Status | Root Cause | Changed Files / Functions | Regression Tests | Required Reruns | Remaining Limitations |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **C03** | P0 | `fixed` | Raw `session` events were stored without structured fact extraction | `vaidh_app/extractor.py` (`ingest_session_text`, `_ROLE_ASSIGN_RE`, `_FORMAT_PREF_RE`), `vaidh_app/runner.py` | `test_generic_nl_supersession_and_common_runner_mechanics` | Post-fix Task 2 / `C03` | Uses deterministic anchored extraction + optional LLM enrichment |
| **C10** | P0 | `fixed` | LLM synthesis could emit `outcome='needs_approval'` even after atomic receipt committed | `vaidh_app/runner.py` (`_derive_execution_outcome`), `vaidh_app/orchestrator.py` (`_synthesize` receives `committed_execution_receipts`) | `test_receipt_overrides_conflicting_generated_outcome` | Post-fix `C10` | None |
| **W2** | P0 | `fixed` | `score_materiality()` mixed `doc.supersedes` version strings into `doc_id` set | `vaidh_app/workflows.py` (`score_materiality`) | `test_exact_document_version_materiality_matching_and_no_substring_collision`, `test_exact_document_version_materiality_matching_and_no_literal_actor` | Task 4 | Exact `(matter, document_id, version)` matching |
| **W4** | P0 | `fixed` | `write_failure`, `restart`, and `repeat_event` executed out of order in `runner.py` | `vaidh_app/runner.py` (ordered event loop; `restart` reads durable memories) | `test_timeout_restart_redelivery_in_correct_order` | Post-fix `C10`/`C12` | None |
| **W5** | P0 | `fixed` | All approved actions executed automatically even on read-only review requests | `vaidh_app/runner.py` (`_goal_requests_execution`) | `test_two_approvals_one_requested_action` | Post-fix `C11` | Heuristic execution-intent gate; future LLM intent classifier possible |
| **W6** | P0 | `fixed` | Unknown sandbox operations could emit receipts without corresponding DB effects | `vaidh_app/store.py` (`SUPPORTED_SANDBOX_OPERATIONS`, `UnsupportedOperationError`, `cur.rowcount == 1`), `vaidh_app/worker.py`, `vaidh_app/runner.py` (`_infer_approval_operation`) | `test_unknown_operation_has_no_receipt` | Task 4 | Only `create_calendar_reminder`, `create_task`, `send_message` supported |
| **B1** | P0 | `fixed` | Free-form LLM JSON passed through without strict envelope validation | `vaidh_app/schemas.py` (`OutputEnvelope`), `vaidh_app/orchestrator.py` (`_synthesize`) | Covered across mocked synthesis tests | Post-fix Task 1 | I3 verifier strict schema pending Phase 2 |
| **B2** | P1 | `fixed` | Tool-call budget cap & separated `denied_attempts` vs `policy_violations` incomplete | `vaidh_app/runner.py` (`_consume_tool_budget`, `sandbox_tool_calls`) | `test_generic_nl_supersession_and_common_runner_mechanics` | Post-fix `C11` | Tool budget enforced in runner; deep internal sub-step cap to audit in Phase 3 |
| **B3** | P2 | `fixed` | `scripts/validate_cli_contract.py` now checks event ordering, distinct PID restart, receipt-effect consistency, and zero-activity | `scripts/validate_cli_contract.py` (`check_semantic_invariants`) | `test_cli_validator_catches_ordering_restart_and_receipt_conflicts` | N/A | Zone B only (never reads `expected.json`) |

## 3. Agentic Autonomy & Orchestration (`A1–A6`)

| ID | Severity | Status | Root Cause | Changed Files / Functions | Regression Tests | Required Reruns | Remaining Limitations |
| --- | --- | --- | --- | --- | --- | --- | --- |
| **A1** | P1 | `fixed` | `single_react` tool observations were not forwarded to final `_synthesize()` | `vaidh_app/orchestrator.py` (`_synthesize` `tool_observations`) | `test_react_observation_reaches_synthesis_and_repeat_stop` | Post-fix Task 1 | Bounded to last 8 observations |
| **A2** | P1 | `fixed` | ReAct loop hard-capped at 3 steps without repeated-action / failure stop | `vaidh_app/orchestrator.py` (`run` `single_react` loop) | `test_react_observation_reaches_synthesis_and_repeat_stop` | Post-fix Task 1 | Bounded by `max_model_calls - 1` |
| **A3** | P1 | `fixed` | Model-generated DAG `subtasks` dependencies & `clarification_needed` stop were not executed | `vaidh_app/orchestrator.py` (`_plan_dag`, wave-based topological executor) | `test_dag_dependencies_control_execution`, `test_dag_clarification_stops_execution` | Post-fix Task 1 | Cycles abort safely with trace |
| **A4** | P1 | `fixed` | Selected NLP unit outputs were traced but not passed into `_synthesize()` | `vaidh_app/orchestrator.py` (`nlp_unit_outputs` labeled `non_binding_nlp_annotation_aid`) | `test_selected_nlp_output_reaches_synthesis` | Post-fix Task 1 | Truncated preview per unit |
| **A5** | P1 | `fixed` | Fallback selection did not validate compatibility or non-error outcome before recovery/lesson | `vaidh_app/orchestrator.py` (`_exec_sandbox_tool`, DAG replan), `vaidh_app/memory.py` | `test_failed_fallback_does_not_admit_lesson` | Post-fix Task 1 | Requires matching `kind` and `read_only` |
| **A6** | P1 | `fixed` | `hierarchical_specialist` Critic lacked original goal & exact cited evidence passages | `vaidh_app/orchestrator.py` (`critic_evidence_package`) | `test_critic_receives_cited_evidence` | Post-fix Task 1 | Up to 6 passages forwarded |

## 4. Memory, Extraction & Experiential Learning (`M1–M6`)

| ID | Severity | Status | Summary | Changed Files / Tests | Target Phase |
| --- | --- | --- | --- | --- | --- |
| **M1** | P0 | `fixed` | Shared `ingest_session_text()` + `ingest_document_facts_and_detect_contradictions()` across CLI/UI | `vaidh_app/extractor.py`, `vaidh_app/runner.py` | Done |
| **M2** | P0 | `fixed` | `_validate_extracted_fact()` enforces exact source quote anchor & authority ceiling on `verified` | `test_unanchored_extracted_fact_is_rejected` | Done |
| **M3** | P1 | `partially_fixed` | `_proposition_key()` scopes invoice/ref predicates + generic `_date` base-key alignment; multi-word paraphrase equivalence not LLM-clustered | `vaidh_app/extractor.py` | Phase 1+2 |
| **M4** | P0 | `fixed` | Tombstone check moved inside `BEGIN IMMEDIATE`; monotonic version across all rows; unique `memory_id` | `test_tombstone_race_with_ingestion` | Done |
| **M5** | P1 | `fixed` | `verified_outcome_ok` gate on `admit_lesson()` + scrubbing across ALL retained fields incl. `counter_conditions` & `failure_mode` | `vaidh_app/memory.py`, `test_failed_fallback_does_not_admit_lesson` | Done |
| **M6** | P1 | `pending_phase_4` | Live behavioral experiential transfer test (lessons on vs off) + negative transfer case | Planned in Phase 4 | Phase 4 |

## 5. Legal Investigation & Evidence Verification (`I1–I4`)

| ID | Severity | Status | Summary | Changed Files / Tests | Target Phase |
| --- | --- | --- | --- | --- | --- |
| **I1** | P1 | `fixed` | Interleaved Round 1 verify → preliminary finding → Round 2 targeted falsification enquiry | `vaidh_app/investigator.py`, `test_contradiction_reopens_investigation_and_low_budget_preserves_verification` | Done |
| **I2** | P1 | `fixed` | Reserved `min_verify_reserve` before query-gen LLM calls; exports `retrieved_candidates_count`, `semantically_verified_count`, `unchecked_candidates_count` | `vaidh_app/investigator.py`, `test_contradiction_reopens_investigation_and_low_budget_preserves_verification` | Done |
| **I3** | P1 | `fixed` | Strict `Layer2Assessment` Pydantic schema; missing/invalid fields fail closed to `insufficient_evidence` | `vaidh_app/verifier.py`, `test_missing_semantic_fields_fail_closed` | Done |
| **I4** | P1 | `fixed` | Ordinary briefs in `workspace_ask()` run deterministic Layer-1 anchor check & export `rejected_evidence_ids` + `rejection_reasons` | `vaidh_app/web/app.py` | Done |

## 6. Proactive Workflows (`W1`, `W3`) & Generalized Portal (`P1–P3`)

| ID | Severity | Status | Summary | Changed Files / Tests | Target Phase |
| --- | --- | --- | --- | --- | --- |
| **W1** | P1 | `fixed` | Decoupled `story_replay.py` from hardcoded `S05–S11` branches to generic structural handling (`approval_record`, fault reconciliation, generic ACL audit) | `vaidh_app/story_replay.py`, `test_full_e01_e16_story_replay_all_three_strategies` | Done |
| **W3** | P1 | `fixed` | Type-aware `propose_cancel`/`propose_reschedule`/`propose_revise`/`propose_create` with `affected_proposal_ids` & `detected_date` | `vaidh_app/workflows.py`, `vaidh_app/web/app.py`, `test_type_aware_workflow_proposals` | Done |
| **P1** | P0 | `fixed` | Removed assignment-specific defaults (`nisha`, `dev`, `hearing_reminder`, `2026-04-19`, `Room 2`) from `AskReq`, `AddDocumentReq`, `CreateProposalReq` | Phase 1 |
| **P2** | P0 | `fixed` | Replaced literal `"meera"` check with `is_external_client_actor(actor)` | `test_exact_document_version_materiality_matching_and_no_literal_actor` |
| **P3** | P2 | `fixed` | Added `select_relevant_chunks()` + explicit encrypted/scanned/empty-page/truncation PDF disclosures (`extract_uploaded_document_text_with_meta`) | `vaidh_app/web/portal_helpers.py`, `vaidh_app/web/app.py`, `test_long_doc_chunk_selection_and_truncation_disclosure`, `test_encrypted_and_scanned_pdf_disclosures` | Done |

## 7. Research Experiments & Reproducibility (`R1–R10`)

| ID | Severity | Status | Summary | Target Phase |
| --- | --- | --- | --- | --- |
| **R1** | P1 | `pending_phase_4` | Re-run stale Task 1 orchestration matrix on post-fix commit | Phase 4 |
| **R2** | P1 | `pending_phase_4` | Add second matched case to 4-way Task 2 memory comparison | Phase 4 |
| **R3** | P1 | `pending_phase_4` | Matched 2-model fixed-memory comparison (respecting Groq quota) | Phase 4 |
| **R4** | P1 | `pending_phase_4` | Re-run Task 3 investigation matrix on unified algorithm version | Phase 4 |
| **R5** | P0 | `pending_phase_4` | Real measured automatic prompt optimization cycle (NO stubs / predetermined scores!) | Phase 4 |
| **R6** | P1 | `pending_phase_4` | Broader independent development rubrics for prompt eval | Phase 4 |
| **R7** | P1 | `pending_phase_4` | Independent human labels (pending user completion of 4 blind CSV templates) | Phase 4 / Human |
| **R8** | P1 | `pending_phase_4` | Accurately named 2-case single-component ablation | Phase 4 |
| **R9** | P1 | `pending_phase_4` | 2-case reduced-budget comparison with quality & unchecked-claim metrics | Phase 4 |
| **R10** | P2 | `fixed` | Added `vaidh_app/provenance.py` (`build_run_fingerprint`, `should_skip_existing_output`, `to_portable_path`) to prevent incompatible result resume & local path leaks | `vaidh_app/provenance.py`, `test_provenance_fingerprint_blocks_stale_resume_and_portable_paths` | Done |
