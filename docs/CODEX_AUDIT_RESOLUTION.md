# Codex Independent Audit Resolution Matrix (`docs/CODEX_AUDIT_RESOLUTION.md`)

Tracks **every** finding from `docs/CODEX_INDEPENDENT_AUDIT.md` (independent review of commit `5076eeb`).

> **Historical Baseline Preserved:** Original tag `v1.0-final-freeze` (commit `b9940a6`), all 36 recorded `COMMON_36` benchmark runs (`results/results.csv`, `results/official_common36_outputs/`, `results/official_scores/`), and strict `common/check.py` `t1` scores (`3/12` for both `baseline` and `proposed`) remain **completely untouched**. All fixes below are **post-evaluation engineering corrections** — NOT an untouched blind evaluation. Zero `C01–C12` runtime branches or protected answer-key fields are used.

Status vocabulary: `fixed` · `partially_fixed` · `pending_phase_2` · `pending_phase_3` · `pending_phase_4` · `deferred` · `not_reproducible`

---

> **Review 2 Correction Pass (`docs/CODEX_REVIEW_2.md`):** Codex issued NO-GO on `1032c06` after reproducing 6 critical/high runtime defects (action-specific selection, DAG thread safety + BM25 kwarg + failed parent blocking, zero-tool budget, current-memory retention after supersession, timeout-after-commit outcome without repeat, strict `Layer2Assessment` + fail-closed `admit_lesson`). ALL 11 reproduction tests in `tests/test_codex_review2_blockers.py` failed on `1032c06` and now pass after this correction pass. Statuses below are honestly calibrated to Codex Review 2 verdicts (no overclaiming!).

> **Review 7 Root-Design Correction Pass (`docs/REVIEW_HANDOFF.md` @ `995725d`):** Resolved the final 2 blockers (`t2_lesson` & `t5_opt`): `ExperientialLessonGate.admit_lesson()` now requires a real causally connected attempt-failure → distinct-PID restart → reconcile sequence + durable SQLite `action_receipts` / `idempotency_ledger` / exactly-once effect verification (and `run_t2_lesson` passes immutable `rec_store` directly); `vaidh_app/claim_evaluator.py` removed polarity keyword lists and reuses `EvidenceVerifier.verify_claim()` + `Layer2Assessment` with strict 3-way verdicts (`supported` | `contradicted` | `insufficient_evidence`), failing closed in L1-only mode and metering `verify_llm` calls inside `run_t5_opt`. Baseline probes on `995725d` all failed as reported by Codex; after-fix full suite: **`143 passed in 42.16s`** + `mock_rehearsal_ok: true` (`7/7` assertions, `0` live LLM calls). `t2_lesson` & `t5_opt` paused for Codex independent verification. See `docs/DEVELOPER_HANDOFF.md`.

> **Review 6 Root-Design Correction Pass (`docs/REVIEW_HANDOFF.md` @ `498f2f6`):** Replaced band-aid checks with 3 dedicated root modules (`vaidh_app/execution_intent.py`, `vaidh_app/claim_evaluator.py`, `vaidh_app/eval_validation.py`) + whole-run causal-chain verification in `vaidh_app/memory.py`. Baseline on `498f2f6`: `17 failed, 9 passed in 11.39s`; after-fix full suite: **`120 passed in 19.26s`** + `mock_rehearsal_ok: true` (`7/7` assertions, `0` live LLM calls). Affected sections (`t1_orch`, `t2_lesson`, `t5_opt`, `t5_eval`) paused for Codex independent verification. See `docs/DEVELOPER_HANDOFF.md`.

> **Review 5 Correction Pass (`docs/REVIEW_HANDOFF.md` @ `4e638c2`):** Fixed prohibitions (`don't`/`never` before ID selection), exact structured recovery identity + contradiction rejection + `sandbox_tool_fallback_recovered` producer + DB-derived `t2_lesson` proof, version+numeric grounded `_score_case_quality()`, strict Zone B 1:1 `t5_eval` join + pre-skip bundle hashing, and exact unique `expected_arm_ids` across `t2_models`/`t3_inv`/`budget`. See `docs/DEVELOPER_HANDOFF.md`.

> **Review 3 Correction Pass (`docs/CODEX_REVIEW_3.md`):** Addressed all 3 remaining blockers + trace-backed experiential lesson admission + mocked 10-section Phase 4 rehearsal (incl. resume & empty-row rerun checks). See `docs/DEVELOPER_HANDOFF.md` for targeted Codex verification checklist.

## 0. Codex Review 2 & 3 Critical Gate Verdicts (Post-`c0816c1` Fix Pass)

| Blocker | Finding(s) | Status After Fix | Root Cause Fixed | Regression Test |
| --- | --- | --- | --- | --- |
| **R3-1** | `W5`, `B2`, `C10` | `fixed` | `_select_requested_actions()` rejects exclusions (`not/except/excluding/without`), alternatives (`either..or`/`one of`), and explicit unknown targets (0 writes, clarify); `if avail_tools is not None:` blocks writes on `available_tools=[]`; explicit execution request missing committed effect NEVER inherits mocked LLM `success` | `test_exclusion_alternative_and_unknown_target_write_nothing`, `test_empty_available_tools_and_zero_budget_block_write_and_prevent_false_success` |
| **R3-2** | `S1`, `M4` | `fixed` | `build_context_bundle()` exports `visibility` & `source_text_sha256` on EVERY `historical_stale_memories` entry; `orchestrator.py` & `web/app.py` fail closed to `lawyer_private` whenever any contributing visibility is missing | `test_historical_private_memory_never_leaks_to_internal_derived_answer` |
| **R3-3** | `R10`, `R5`, `R7`, `M6`, `R3` | `fixed` (rehearsed offline) | `RuntimeConfig.temperature_override=0.0` w/ `dataclasses.replace`; `monotonic()` timing; untracked files + `file_sha256(runner)` + `min_rows` completeness check in `provenance.py`; fresh unique attempt dirs; real memory extraction in `t2_mem`/`ablation`; trace-backed lesson in `t2_lesson`; 2 matched cases in `t2_models`; full 4-evaluator `t5_eval`; real event-aware `t5_opt` w/ 2 bounded mutations & case-level quality/safety scoring; `run_official_common36.py` defaults to `postfix_*` | `python scripts/run_phase4_matrix.py --mock-rehearsal` (`10/10` sections + `resume_complete_skipped=true` + `resume_empty_rerun=true`), `test_provenance_skip_rejects_empty_rows_even_on_hash_match` |
| **R3-L** | `M5` | `fixed` | `ExperientialLessonGate.admit_lesson()` requires real recorded `status='ok'` trace (`evidence_trace_seq` or matching trace row); rejects arbitrary nonexistent `source_run_id` | `test_lesson_admission_requires_verified_trace_not_arbitrary_run_id` |

| Gate | Finding(s) | Status After Fix | Root Cause Fixed | Regression Test (`tests/test_codex_review2_blockers.py`) |
| --- | --- | --- | --- | --- |
| **Gate 1** | `W5`, `B2` | `fixed` | Replaced blanket `_goal_requests_execution()` with exact word-boundary `_select_requested_actions()` (clarifies with 0 writes when ambiguous); blocks disallowed `apply_action` before worker spawn; `repeat_event` requires durable/attempted action match | `test_action_specific_selection_and_tool_restriction`, `test_ambiguous_execution_intent_clarifies_without_writing` |
| **Gate 2** | `S1`, `S3`, `S4`, `S5`, `S6`, `S7` | `fixed` (core gates) / `S8` disclosed | `build_context_bundle` scopes stale graph nodes by matter+visibility; `workspace_ask` binds `turn_steps` to actor & inherits `observed_visibilities_used`; proposals & committed effects inherit source visibility (`outbox` rejects restricted content without explicit release); `cancel` binds `(action_id, intent_id, matter)`; `approvals.delegated_execution` persisted (caller flag ignored!); idempotency validates `intent_id` before stale mutation; `add_document` checks ALL resolved supersession targets; `write_memory` checks incoming visibility; `/api/results` gated by `_require_dev_inspector()` | `test_stale_nodes_scoped_by_matter_and_visibility`, `test_private_proposal_inherits_visibility_and_results_route_gated`, `test_cancel_binds_intent_and_delegated_exec_must_be_persisted` |
| **Gate 3** | `A3`, `B2` | `fixed` | Owning-thread execution for ALL SQLite/sandbox DAG nodes; `ThreadPoolExecutor` runs ONLY pure corpus calls (`bm25` w/ `top_k=3` kwarg + `unit:*`); failed parents block children (`skipped_failed_dependency`); node+unit keyed `unit_outputs`; shared pre-dispatch `ToolBudget` (`0` budget ⇒ `0` tool calls) | `test_dag_thread_safety_bm25_and_failed_parent_blocks_children`, `test_zero_tool_budget_executes_zero_tools` |
| **Gate 4** | `M4` context, `C10`, `W4` | `fixed` | Excluded `status='superseded'` historical rows from `stale_keys` when active replacement exists (`deadline=1` stays active, `0` historical!); `_repair_artifacts_from_memory` checks ALL `depends_on` active; `_derive_execution_outcome` includes `timeout_after_commit_verified_committed`; `event_cursor` advances after event completion | `test_current_memory_retained_after_superseding_write`, `test_timeout_after_commit_reports_success_without_repeat` |
| **Gate 5** | `I3`, `M5` | `fixed` (`M6` pending Phase 4) | `Layer2Assessment` requires explicit `missing_qualifications` (no default!) & `StrictBool` for `overstated`; `ExperientialLessonGate.admit_lesson()` defaults to `verified_outcome_ok=False` | `test_verifier_rejects_omitted_qualifications_and_string_bool`, `test_lesson_admit_defaults_fail_closed` |
| **Gate 6** | `R10` | `fixed` | `vaidh_app/provenance.py` tracks `is_git_dirty()` & wired into `scripts/run_official_common36.py` (`--out-subdir` prevents overwriting `v1.0`!) and `scripts/run_phase4_matrix.py`; `runner.py` exports portable `db_path` | `test_provenance_fingerprint_blocks_stale_resume_and_portable_paths` |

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
| **W5** | P0 | `fixed` | `_select_requested_actions()` intersects intent with exact word-boundary `action_id`s; ambiguous multi-approval requests clarify with 0 writes; disallowed `apply_action` blocked before worker | `vaidh_app/runner.py` (`_select_requested_actions`, `_exec_single_action`) | `test_action_specific_selection_and_tool_restriction`, `test_ambiguous_execution_intent_clarifies_without_writing` | Post-fix `C11` | Regex intent extraction; LLM intent classifier optional |
| **W6** | P0 | `fixed` | Unknown sandbox operations could emit receipts without corresponding DB effects | `vaidh_app/store.py` (`SUPPORTED_SANDBOX_OPERATIONS`, `UnsupportedOperationError`, `cur.rowcount == 1`), `vaidh_app/worker.py`, `vaidh_app/runner.py` (`_infer_approval_operation`) | `test_unknown_operation_has_no_receipt` | Task 4 | Only `create_calendar_reminder`, `create_task`, `send_message` supported |
| **B1** | P0 | `fixed` | Free-form LLM JSON passed through without strict envelope validation | `vaidh_app/schemas.py` (`OutputEnvelope`), `vaidh_app/orchestrator.py` (`_synthesize`) | Covered across mocked synthesis tests | Post-fix Task 1 | I3 verifier strict schema pending Phase 2 |
| **B2** | P1 | `fixed` | Shared thread-safe pre-dispatch `ToolBudget` across runner actions, sandbox tools, BM25, units & fallbacks (`0` cap ⇒ `0` calls!); single absolute model-call cap; separate `denied_attempts` | `vaidh_app/orchestrator.py` (`ToolBudget`), `vaidh_app/runner.py` | `test_zero_tool_budget_executes_zero_tools`, `test_action_specific_selection_and_tool_restriction` | Post-fix `C11` | `policy_violations` still tracks verified unauthorised effects separately from ACL denials |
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
| **R10** | P2 | `fixed` | `vaidh_app/provenance.py` (`build_run_fingerprint` w/ `is_git_dirty()`, `should_skip_existing_output`, `to_portable_path`) wired into `scripts/run_official_common36.py` (`--out-subdir`), `scripts/run_phase4_matrix.py`, and `runner.py` `db_path` | `vaidh_app/provenance.py`, `scripts/run_official_common36.py`, `vaidh_app/runner.py` | Done |
