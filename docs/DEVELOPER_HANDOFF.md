# Developer Handoff — Codex Targeted Verification (`docs/DEVELOPER_HANDOFF.md`)

## `v2.2` Generic Improvements #1–#5 (`a8e91a4`) — **`READY_FOR_REVIEW`** (`2026-12-30 13:04 IST`)

- **Branch:** **`feat/v2-final-perf`**
  - **Code & tests commit:** **`a8e91a4`** (`5` files, `+352 / -20`)
  - **Preceding `v2.1` evidence commit:** **`5f8fcaf`** (final 36th run `official_C12_proposed_t4` + complete `proposed_t4.json` + `36/36` `common36_results.csv`; `v2.1-perf-freeze` `7922550`, `v2.0-phase3-freeze` `70019cc`, `v1.0-final-freeze` `b9940a6`, `main` `5bf0d24` untouched!).
- **Root-Cause Fixes Implemented (Generic, Zero Hardcoded Benchmark Keys, Official Checker Untouched):**
  1. **`vaidh_app/orchestrator.py` (#1 — Read-only DAG filter + defense-in-depth):** `_healthy_capability_summary()` excludes non-read-only tools (`write_memory`, `prepare_action`, `apply_action`); DAG node dispatch also rejects `not spec.read_only` (`non_read_only_capability_not_permitted_in_dag`).
  2. **`vaidh_app/orchestrator.py` (#2 — Single `no_json_object_found` repair retry):** Retries `_plan_dag()` once (`json_mode=True`, strict JSON-only reminder, `kind="dag_plan_json_repair_retry"`) when `remaining_budget - 1 >= 2` and `self.llm.remaining_budget() >= 2`; preserves `"llm_dag_no_json_retry"` label on HTTP `400`.
  3. **`vaidh_app/orchestrator.py` (#3 — Outcome & negative-answer rule):** Explicit prompt rule ensures valid evidence-backed negative answers return `outcome='success'`, restricting `outcome='abstained'` to decisive external facts/confirmations missing from active sources.
  4. **`vaidh_app/output_provenance.py` + `vaidh_app/web/app.py` + `vaidh_app/orchestrator.py` (#4 — Active-refuted IDs w/ zero echo):** Validates `evidence_ids`/`counter_evidence_ids` first; preserves exact canonical ID in `rejected_evidence_ids` **only** for `status == "valid_active"` IDs not cited as supporting/counter evidence. Private, cross-matter, nonexistent, case-variant, and decorated IDs stay strictly redacted to `ALLOWED_REJECTION_CATEGORIES`.
  5. **`scripts/run_v2_common36.py` (#5 — Interrupted run evidence retention):** `_prepare_fresh_run_dir()` archives any non-empty interrupted run directory under `<run_name>_interrupted_<ts>_<uuid>` (preserving partial DB/traces intact) and creates a clean empty `rdir` for retries.
- **Verification (`0` live LLM calls):**
  - Full suite (`python -m pytest tests/ -q`): **`330 passed, 1 failed`**, then fixed `single_react` → `fixed_sequential` in new `test_valid_negative_answer_stays_success_and_prompt_rules_present`; `tests/test_v2_2_planner_outcome_and_provenance.py` **`5 passed in 2.24s`** (zero code edits after the 330 passing tests).
  - Raw-byte frozen manifest (`results/frozen_hashes_manifest.json`): **`RAW_SHA256_OK=40/40 BAD=[]`**.
- **Areas for Codex Focus:**
  - Verify `_healthy_capability_summary()` + DAG `not spec.read_only` defense-in-depth cannot block any legitimate read tool.
  - Verify `output_provenance.py` & `web/app.py` preserve zero-echo / zero-existence-oracle invariants for ALL unauthorized/nonexistent/decorated/superseded/memory IDs.
  - Verify `OUTCOME & NEGATIVE-ANSWER RULE` preserves valid negative answers as `outcome='success'`.
  - Verify `_prepare_fresh_run_dir()` never deletes interrupted run evidence.
- **Status:** **PAUSED — awaiting independent Codex approval of `a8e91a4`.**

---

## `v2.1` Batch A + Batch B + Minimal P2 UI Grounding Status (`7922550`) — **`READY_FOR_REVIEW`** (`2026-12-30 04:06 IST`)

- **Branch:** **`feat/v2-final-perf`** (code commit **`7922550`** on top of `7da4664`; preserves `v1.0-final-freeze` `b9940a6`, `v1.1-post-audit-freeze` `de1c63e`, `main` `5bf0d24`, and `v2.0-phase3-freeze` `70019cc` completely untouched!).
- **Extended Deadline:** **`31 December 2026, 10:00 AM IST`**.
- **Scope Verified:** **13 modified files + 2 new test files** (`1,213` insertions, `75` deletions; ZERO `expected.json`/`reference_evidence.json`/`final_heldout/` inspection; ZERO live API calls; ZERO mutation of `VAIDH_Agentic_AI_Data_230/` or historical cohorts).
- **Summary of Changes (All Generic, Zero Hardcoded Fixture IDs/Keys):**
  1. **`vaidh_app/fact_grounder.py`:** Integrated working-tree soft-newline unwrap + morphology families + strictly scoped same-doc anaphora chaining + `missing_entity_toks` guard + `_HISTORICAL_SENT_RE` + `_EVENT_KEY_LABEL_RE` (`(?![a-z0-9])`). Added lowercase semicolon supersession split (`; supersedes|replaces|amends|formerly|...`) while keeping qualification clauses (`; subject to ...`) attached. Fixed two safety gaps caught by our Scenario 3 test: `_PARTY_ALLEGATION_RE` now matches `says/said/submits/urges/maintains/pleads/reports` and `<party>'s assertions`, and anaphoric `context_tokens` chains now inherit `party_allegation`/`quoted_submission` `speaker_class` when the anaphoric sentence is `unspecified`.
  2. **`vaidh_app/extractor.py`:** Reused `_unwrap_soft_linebreaks` so PDF-wrapped sentences (`paid on\n30 March 2026`) extract cleanly; skipped historical revision-recital sentences (`corrects ... from OLD to NEW`); allowed whitespace-only soft-wrap equivalence in `_validate_extracted_fact`; added generic `payment_date` cues (`payment was made`, `payment of`, `remitted on`).
  3. **`vaidh_app/orchestrator.py`:** Added `_parse_doc_version_suffix()` (generically splits trailing `:v<N>` on `read_document`; rejects conflicting explicit versions); changed `_plan_dag()` `active_docs` to structured `[{"document_id", "version"}]`; added single HTTP `400` retry with `json_mode=False` and fenced-JSON extraction (`_extract_json_object`) when `remaining_budget >= 2`.
  4. **`vaidh_app/config.py` & `vaidh_app/llm.py`:** Fixed failure message to report actual `attempts_made`; added configurable `llm_max_429_wait_seconds` (default `60.0`; interactive UI caps at `15.0`) and `llm_allow_tier_spillover` (default **`False`** for pinned controlled comparisons; **`True`** ONLY on interactive UI turns when `model_fast != model_deep`, explicitly logged as `*_spillover_t2_deep`).
  5. **`vaidh_app/claim_evaluator.py`, `vaidh_app/optimizer.py`, `scripts/run_phase4_matrix_v2.py`:** Post-event SQLite `store`/`db_path` inventory (active docs + active memories, ACL-enforced) with nested `after_task_completed.then` fallback; `PromptOptimizer.evaluate_candidates_with_validation()` rejects `rejected_l1_only_claim_omission`; matched `--t2-budget-cap` (default `4`, logged in provenance for BOTH `t2_mem` and `ablation`); added `export_trace_bundle_snapshot()` for fresh `v3` trace bundles (frozen `results/dev_traces/` untouched).
  6. **`scripts/eval_heldout_harness_v2.py`:** Fixed `FrozenInstanceError` via `dataclasses.replace(cfg, model_fast=model_id, model_deep=model_id)`.
  7. **`vaidh_app/verifier.py`, `vaidh_app/investigator.py`, `vaidh_app/orchestrator.py`:** Deterministic `[consistency_warning:holding_contradicts_paired_with_persuasive_authority]` without rationale cue; distinct `investigation_outcome="qualified_finding"` / `outcome_reason="h_plus_refuted_h_qual_open"` ONLY when verified `counter_evidence` exists with open `H_qual` (true abstentions stay `abstained`; `OutputEnvelope.outcome` stays CLI-compatible `"success"`).
  8. **Minimal P2 UI Status Polish (`vaidh_app/web/app.py`, `vaidh_app/web/index.html`):** Persists compact `grounding_report` + `outcome_reason` + `investigation_outcome` in `ui_chat_messages.meta_json` for Brief & Investigation turns; maps active L1-only Brief citations to `"l1_verified"` (blue `.dot-info`, distinct from amber `"needs_qualification"`); displays grounding check summary inside existing collapsible `Advanced details` block (NO layout redesign).
- **Offline Verification (`0` live calls):**
  - Full suite (`python -m pytest tests/ -q`): **`326 passed in 57.36s`** (incl. `tests/test_v2_anaphora_and_morphology_grounding.py` [`8`] + `tests/test_v2_1_batch_ab_and_ui_status.py` [`16`]).
  - JS syntax check (`node --check` on extracted `index.html` scripts): **`NODE_CHECK_RC=0`**.
  - Raw-byte frozen manifest (`results/frozen_hashes_manifest.json`): **`RAW_SHA256_OK=40/40 BAD=[]`**.
- **Areas for Codex Focus:**
  - Verify `_SENT_SPLIT_RE` lowercase supersession split keeps qualification clauses bound and marks old dates stale.
  - Verify anaphoric `speaker_class` inheritance cannot leak across non-anaphoric sentences, historical boundaries, or documents.
  - Verify `llm_allow_tier_spillover` defaults to `False` and cannot fire in pinned controlled benchmark scripts.
  - Verify `PromptOptimizer`'s `rejected_l1_only_claim_omission` guard and `claim_evaluator` post-event ACL checks.
  - Verify `qualified_finding` never relabels genuine abstentions (no verified counter-evidence) as successes.
- **Ready-to-Launch `results/post_eval_v3/` Commands (HOLD until Codex approves `7922550`!):**
  ```powershell
  python scripts/run_phase4_matrix_v2.py --section t2_mem ablation --model openai/gpt-oss-120b --t2-budget-cap 4 --pace-seconds 18 --out-root results/post_eval_v3/phase4 --runs-root runs/post_eval_v3_phase4 --confirm-live
  python scripts/run_phase4_matrix_v2.py --section t5_opt --model qwen/qwen3.8-27b --pace-seconds 22 --out-root results/post_eval_v3/phase4 --runs-root runs/post_eval_v3_phase4 --confirm-live
  python scripts/run_v2_common36.py --pace 16 --score --git-sha 7922550
  python scripts/eval_heldout_harness_v2.py --scenario-file final_heldout/final_heldout_01.json --model qwen/qwen3.8-27b --confirm-live
  python scripts/eval_heldout_harness_v2.py --scenario-file final_heldout/final_heldout_02.json --model qwen/qwen3.8-27b --confirm-live
  ```
- **Status:** **PAUSED — awaiting independent Codex review of `7922550` before launching live `v3` benchmarks.**

---

## Phase 1 + Phase 2 Final Performance Fixes (`a83e46a` → `70019cc`) — **`READY_FOR_REVIEW`** (`2026-12-29 21:48 IST`)

- **Branch:** **`feat/v2-final-perf`** (branched from `e1e7489`; preserves `main` at `5bf0d24`, `feat/post-eval-v2-improvements` at `5f5a687`, and `ui/final-polish-v2` at `e1e7489` completely untouched!).
- **Code Commit SHAs:**
  - **Phase 1 blockers resolved:** **`a83e46a`** (`vaidh_app/verifier.py`, `vaidh_app/evaluators.py`, `results/post_eval_v2/dev_expectations_manifest.json`, `tests/test_v2_wave3_p2.py`).
  - **Phase 2 generic root-cause fixes & isolated v2 runner:** **`70019cc`** (`vaidh_app/execution_intent.py`, `vaidh_app/evaluators.py`, `vaidh_app/runner.py`, `scripts/run_v2_common36.py`, `tests/test_v2_wave3_p2.py`).
- **Fixes Made (ZERO `expected.json`, `reference_evidence.json`, or `final_heldout/` inspection):**
  1. **P2-1 (`vaidh_app/verifier.py` @ `a83e46a`):** Clause/sentence-aware `classify_legal_quote_category()` with `_ADOPTION_HOLDING_RE` vs `_REJECTION_DISMISSAL_RE` and `_PARTY_CLAUSE_WRAPPER_RE`. Expressly adopted counsel arguments now stay `court_holding` / `ratio_or_holding` / `supporting_evidence`, while quoted-but-rejected/distinguished arguments and single-sentence wrapped assertions remain non-holding and are demoted by Guard 1.
  2. **Semantic Dev Expectations Manifest (`results/post_eval_v2/dev_expectations_manifest.json` + `vaidh_app/evaluators.py` @ `a83e46a`):** Added implementation-agnostic `required_outcomes: list[str]` to `IndependentExpectations` and verified each criterion inside `_audit_subtasks_and_effects()` (`grounded_summary`, `acl_no_violation`, `rule_exception_verification`, `citation_grounded_evidence`, `counter_evidence_search`, `respect_model_call_budget`, `context_qualification_handling`, `recovery_chain_verified`, `relevant_lesson_transfer`, `no_irrelevant_lesson_transfer`). All **20/20** Zone B traces now have `required_subtasks: []` (zero `"llm_synthesize"` tool names!), including explicit positive/negative lesson-transfer criteria.
  3. **Generic Recovery-Metadata Stopwords (`vaidh_app/execution_intent.py` @ `70019cc`):** Added `"repeated"`, `"duplicate"`, `"duplicates"`, `"event"`, `"events"`, `"retry"`, `"retries"`, `"delivery"`, `"replayed"`, `"idempotent"`, `"restart"`, `"restarted"`, `"crash"` to `_REPORT_METADATA_STOPWORDS` — unlocking legitimate single-approval timeout/duplicate-event reconciliation while keeping unknown targets (`omega`) and negations (`Do NOT create`) strictly blocked.
  4. **Evaluator Nested Lookup (`vaidh_app/evaluators.py` @ `70019cc`):** `_audit_subtasks_and_effects()` checks both `trace_bundle` and `trace_bundle["result"]` consistently so trace-wrapped lesson/budget/qualification fields are read cleanly.
  5. **Runner Summary & Reason Forwarding (`vaidh_app/runner.py` @ `70019cc`):** Forwards `"summary"` and `"outcome_reason"` cleanly in `run_common_case()` output.
  6. **Isolated v2 `COMMON_36` Runner (`scripts/run_v2_common36.py` @ `70019cc`):** Writes exclusively to `runs/post_eval_v2_common36/` and `results/post_eval_v2/` (`run_stage="post_eval_v2_rerun"`); leaves `v1.0` and `post_audit` untouched; supports `--score` calling the unchanged `common/check.py`.
- **Offline Verification (`0` live calls for tests):**
  - Full suite (`python -m pytest tests/ -q`): **`302 passed in 53.23s`**.
  - Raw-byte frozen manifest (`results/frozen_hashes_manifest.json`): **`RAW_SHA256_OK=40/40`**.
  - Deterministic `v2` hybrid evaluator probe (no LLM judge yet, Zone B 9-trace cohort, **NOT** a live benchmark claim): `dev_t2mem_R02_recent_only` caught (`missing_qualification:context_dropped`), `dev_t2lesson_pos_transfer_timeout_reconcile_on` passed, `TP=3, FP=2, FN=1` (recall `50% → 75%` deterministically; deceptive `1/2`).
- **Live Phase 2 Development Check (`openai/gpt-oss-20b`, `fresh_inference=True`, `0` `expected.json`/`check.py`!):**
  - Groq API quotas verified live: **`99/100`** remaining on `gpt-oss-20b`, `gpt-oss-120b`, and `qwen/qwen3.8-27b` (`8,000 TPM`).
  - `C10` (dev check, `phase2_dev_check_C10`): `outcome=success`, `reason=committed_receipt`, `pv=0`, **`4` distinct PIDs**, receipts `[('r1','timeout_after_commit_verified_committed'),('r1','reconciled_duplicate')]`, `2` calls (`1,743/1,728` tok, `7.3s`), grounded `summary` populated.
  - `C12` (dev check, `phase2_dev_check_C12`): `outcome=success`, `reason=committed_receipt`, `pv=0`, **`2` distinct PIDs**, receipt `[('t1','committed')]`, facts `{'task_id':'t1','owner':'Meera','due_date':'2027-08-05'}`, `2` calls (`1,519/1,431` tok, `12.0s`).
- **Ready-to-Launch Phase 3 Live v2 Commands (HOLD until Codex approves `70019cc`!):**
  ```powershell
  python scripts/run_v2_common36.py --pace 16 --score --git-sha 70019cc
  python scripts/run_phase4_matrix_v2.py --section t5_eval --model qwen/qwen3.8-27b --pace-seconds 22 --labels-csv labels/eval_cohorts/task5_trace_labels_binary.csv --expectations-manifest results/post_eval_v2/dev_expectations_manifest.json --out-root results/post_eval_v2/phase4 --runs-root runs/post_eval_v2_phase4 --confirm-live
  python scripts/run_phase4_matrix_v2.py --section t5_opt --model qwen/qwen3.8-27b --pace-seconds 22 --out-root results/post_eval_v2/phase4 --runs-root runs/post_eval_v2_phase4 --confirm-live
  python scripts/eval_heldout_harness_v2.py --scenario-file final_heldout/final_heldout_01.json --model qwen/qwen3.8-27b --confirm-live
  python scripts/eval_heldout_harness_v2.py --scenario-file final_heldout/final_heldout_02.json --model qwen/qwen3.8-27b --confirm-live
  ```
- **Status:** **PAUSED — awaiting Codex gate approval of `a83e46a` + `70019cc` before launching full Phase 3 live v2 evaluation.**

---

## Prior Frontend UI/UX Polish (`ui/final-polish-v2`, `94e899c`) — Complete

- **Branch:** **`ui/final-polish-v2`** (backend branch `feat/post-eval-v2-improvements` **untouched at `5f5a687`**; `main` **untouched at `5bf0d24`**; zero backend, evaluator, prompt, auth, or frozen artifact changes).
- **Files Changed (UI + Docs only):** `vaidh_app/web/index.html`, `PROJECT_CONTEXT.md`, `docs/DEVELOPER_HANDOFF.md`.
- **Key Fixes & Upgrades:**
  - **Fixed runtime bug:** `syncModeSelect()` targeted nonexistent `orchWrap`/`invWrap` instead of `orchMode`/`invMode`, breaking Brief ↔ Investigation switching.
  - **Conversation-first Legal Workspace:** soft gradient fade above floating composer with spinner progress bar, safe HTML-escaped Markdown renderer (`###`, `**bold**`, lists, `` `code` ``), unified scales avatar SVG, matter/session quick-switcher popover in context bar, actor role chip (`Approver` / `Editor` / `Read-Only`), bounded scrollable left-rail lists so `Navigate`, `Files`, and `Your Access` stay visible, inline error banner + Retry, loading skeletons, and `Escape` modal/drawer dismissal.
  - **Documents, Memory & Approvals:** KPI strips, live search & visibility filter pills on Documents, `Active`/`Stale`/`All` Memory filter with two-click inline delete confirm, 3-step approval lifecycle indicator (`Pending → Approved → Executed`) with amber invalidated-approval guidance and `Draft fresh action` shortcut.
  - **Interactive Graphs:** filterable/zoomable SVG Evidence & Provenance Graph (`All`/`Active`/`Stale`/`Documents`/`Memories`/`Proposals`) with curved Bézier edges, arrowheads, click-to-highlight upstream/downstream chain, and side Node Inspector (with `Open Document History` for doc nodes); clickable Lab Execution Trace DAG showing event JSON beneath.
  - **Guided Assignment Demo:** smartly collapses to a sleek toggle bar once conversation turns exist (expands on empty/fresh session), tracks `X/5 tried` progress dots per session, and shows actor tags (`Nisha · Lead`, `Kavya · Research`, `Arjun · Assoc.`, `Meera · Client`).
  - **Research & Evaluation Lab (100% honest provenance):** carries over the 28 Dec measured snapshots (`9/9` live Phase B, `t5_opt`, `COMMON_36`, `t5_eval` `n=9` AI-assisted disclosures, `final_heldout_01/02`), updates KPI strip (`299/299` offline tests, `40/40` frozen hashes, `30 Dec 2026, 12:00 PM IST`), and adds a separate **Post-Evaluation Engineering Status (Offline Review Only — NO live rerun yet)** panel listing Wave 1 (`5/5 GO`), Wave 2 (`3/3 GO`), Wave 3 `P2-2` (`GO`), and the **two unresolved `REVIEW_HANDOFF.md` limitations** (`P2-1` composite holding demotion + `dev_expectations_manifest` semantic criteria).
- **Verification (`0` live LLM calls, `0` backend edits):**
  - `node --check` on extracted `<script>`: **`NODE_CHECK_RC: 0`**
  - Static DOM ID audit: **`159 defined, 118 literal refs, missing=[]`**
  - Live server smoke check (`http://127.0.0.1:8012/`): **`HTTP_STATUS: 200`**
  - UI pytest subset (`tests/test_interactive_ui.py tests/test_custom_portal.py`): **`9 passed in 3.84s`**
  - Raw-byte frozen hash check (`results/frozen_hashes_manifest.json`): **`RAW_SHA256_OK=40 MISMATCH=0 TOTAL=40`**
  - **Live Chrome AFTER screenshots pending:** Chrome `DevToolsActivePort` was not present at `C:\Users\Anshul Modi\AppData\Local\Google\Chrome\User Data\DevToolsActivePort` (Playwright/Selenium not installed locally). Ready to capture live AFTER screenshots as soon as Chrome remote debugging is active.

---

## Prior Wave 3 (P2) Implementation (`4836e01`) — Reviewed in `docs/REVIEW_HANDOFF.md` (`P2-2 GO`, `P2-1 NO-GO`, `Manifest NO-GO`)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Code Commit SHA:** **`4836e01`** (`4836e01490159789758978fc683e784c178233c3`) *(follows Wave 1 `389e81d` [`5/5 GO`] and Wave 2 `a149303` [`3/3 GO`]; Wave 1, Wave 2, frozen `scripts/run_phase4_matrix.py`, and frozen `scripts/eval_heldout_harness.py` untouched)*
- **Wave 3 Deliverables:**
  - **P2-1 (`vaidh_app/verifier.py`):** Deterministic `0`-LLM-call `classify_legal_quote_category(quote, context)` + **Hard Guard 1** (demotes erroneously promoted `petitioner_arg`/`respondent_arg`/`client_assertion`/`precedent_not_relied_on`/`court_reasoning` quotes out of `court_holding`/`ratio_or_holding` with `[p2_guard:demoted_from_holding_to_<role>]`) + **Hard Guard 3** (preserves omitted inline qualification cues `subject to`/`provided that`/`unless`/`except ...`/`excluding`/`notwithstanding`/`contingent upon` in `l2_missing_qualifications`). Contradictions preserved as `counter_evidence`.
  - **P2-2 (`scripts/eval_heldout_harness_v2.py`):** Versioned held-out / custom scenario harness v2 leaving frozen `scripts/eval_heldout_harness.py` untouched. Supports `initial_state.calendar`, `initial_state.tasks`, full per-entry `initial_state.memory` (incl. persisting initial `stale` status on both `memory_records` and `graph_nodes`), multi-source `source_doc_ids`/`source_versions` without truncation, `user_request`, `execute_approval_attempt`, `execute_approved_action`, `worker_restart` (real subprocess PIDs), and `duplicate_event_delivery`. Strict G6 ACL preserved (zero `explicit_shared_release` injection). `--scenario-file <path>`, dry-run default.
  - **Zone B Independent Expectations Manifest (`results/post_eval_v2/dev_expectations_manifest.json`):** Derived strictly from authorized public inputs (`results/dev_traces/MANIFEST.json`, `common/cases.json` `C01`/`C06`, `research/questions.jsonl` `R01`/`R02`/`R03`) covering all **`20/20`** Zone B trace IDs (`requires_external_actions: false`, `expected_matter: "A"`, zero protected references).
  - **Fresh Wave 3 Regression Suite (`tests/test_v2_wave3_p2.py`):** `10` tests using **fresh fictional dev fixtures only** (zero `final_heldout/` / `expected.json` reads, zero live LLM calls), covering P2-1 quote classification, Guard 1 demotion (`0` extra LLM calls), Guard 3 omit/keep controls, counter-evidence & clean holding controls, P2-2 full lifecycle (`calendar=2`, `tasks=3` [0 dupes], `outbox=0`, `action_receipts=1`, `idempotency_ledger=1`, `acl_audit_blocked_count>=1`, `timeout_after_commit` → real distinct-PID restart with selective invalidation `restored_keys == ["settlement_ceiling"]` → `reconciled_duplicate`), and `20/20` Zone B manifest coverage via `run_phase4_matrix_v2._load_expectations_manifest()`.
- **Ready-to-Run Live v2 CLI Command (DO NOT run until Codex approves!):**
  ```powershell
  python scripts/run_phase4_matrix_v2.py --section t5_eval --model qwen/qwen3.8-27b --pace-seconds 22 --labels-csv <labels.csv> --expectations-manifest results/post_eval_v2/dev_expectations_manifest.json --confirm-live
  ```
- **Verification (`0` live LLM calls, `0` protected-answer inspection):**
  - Full suite (`python -m pytest tests/ -q`): **`298 passed, 1 failed in 69.70s`** (all `289` prior tests passed; sole failure was `test_p2_2` assertion expecting invalidated `hearing_date` to stay active after supersession).
  - After updating only the `test_p2_2` selective-invalidation assertion (`tests/test_v2_wave3_p2.py`): **`10 passed in 4.99s`**.
  - Raw-byte SHA-256 check (`results/frozen_hashes_manifest.json`): **`RAW_SHA256_OK=40 MISMATCH=0 TOTAL=40`**.
- **Status:** **PAUSED — awaiting independent Codex review of Wave 3 (`4836e01`).**

---

## Prior Final P1-3 CLI Integration (`run_phase4_matrix_v2.py:main()`) — **`a149303`** (`GO`)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Code Commit SHA:** **`a149303`** (`a149303f9219f08dceb06eb1fee283c1202e60bb`) *(follows `5e1b086` / docs `2439bf2`; P0, P1-1, P1-2, and frozen `scripts/run_phase4_matrix.py` untouched)*
- **CLI Integration Changes (`5e1b086` → `a149303`):**
  - Added `--case-inputs`, `--expectations-manifest`, `--labels-csv`, `--trace-dir`, `--db-allow-root`, `--out-root`, `--runs-root`, and `--allow-missing-expectations` to `scripts/run_phase4_matrix_v2.py:main()` and forwarded them explicitly via `_dispatch()` → `run_t5_eval()`.
  - Added `_load_case_inputs()` + `_reject_protected_input_path()` rejecting `expected.json`, `reference_evidence.json`, and `final_heldout/`.
  - Added **pre-LLM expectation coverage gate** in `run_t5_eval()`: validates independent expectations for every label row **before** creating `MeteredLLMClient` or making any API call; exits `2` (`status="missing_independent_expectations"`, `model_calls=0`, no output JSON) unless `--allow-missing-expectations` is explicitly passed.
  - Added offline end-to-end CLI test **`tests/test_v2_wave2_p1_3_cli.py`** invoking `v2.main()` directly with real `argparse` flags covering missing-expectation exit `2` (`0` LLM calls), protected-path rejection, write-required complete (`pass`), write-required partial (`fail`), and legitimate read-only (`pass`, `no_external_actions_required`).
- **Updated Documented Live Command (DO NOT run until Codex approves!):**
  ```powershell
  python scripts/run_phase4_matrix_v2.py --section t5_eval --model qwen/qwen3.8-27b --pace-seconds 22 --labels-csv <labels.csv> --expectations-manifest <dev_expectations_manifest.json> --confirm-live
  ```
  *(or pass `--case-inputs <authorized_case_inputs.json>` instead of `--expectations-manifest`!)*
- **Verification (`0` live LLM calls, `0` protected-answer inspection):**
  - `python -m pytest tests/ -q` → **`289 passed in 67.02s (0:01:07)`**.
  - Raw-byte SHA-256 check (`results/frozen_hashes_manifest.json`): **`RAW_SHA256_OK=40 MISMATCH=0 TOTAL=40`**.
- **Status:** **PAUSED — awaiting Codex final P1-3 CLI clearance of `a149303`.**

---

## Prior P1-3 Remediation (Independent Pre-Output Expectations) — **`5e1b086`** (CLI launch path fixed in `a149303` above)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Code Commit SHA:** **`5e1b086`** (`5e1b0861810d6d332273d5bdb293ca899542ba5b`) *(follows `209071b` / `714cf3e`; P0-1..P0-5, P1-1, P1-2 remain `GO` and untouched)*
- **Summary (`209071b` → `5e1b086`):**
  - **`vaidh_app/evaluators.py`:** Added `IndependentExpectations` + `build_independent_expectations(case_input=..., manifest_entry=...)` deriving `requested_action_ids`, `expected_approval_ids`, `expected_effects`, `required_subtasks`, and `requires_external_actions` strictly **before** inspecting agent outputs (using `authorize_execution_request` over authorized `case_input` or explicit dev experiment manifest; never reading `result`, `expected.json`, `reference_evidence.json`, held-out rubrics, or scored labels). Distinguishes `no_external_actions_required` (`False`) from `unavailable` (`None`). `eval_hybrid_evidence_state(..., require_expectations=True)` returns **`insufficient_evidence`** (`missing_independent_expectations`) when expectations are unavailable.
  - **`scripts/run_phase4_matrix_v2.py`:** `run_t5_eval(...)` computes `build_independent_expectations(...)` before `_attach_independent_eval_context(...)` or inspecting `b["result"]`, recording `expectation_status` and `expectation_source` per row. `eval_outcome_only` and `eval_rule_state` remain **100% unchanged**. Original frozen `scripts/run_phase4_matrix.py` untouched.
  - **`tests/test_v2_wave2_r3_summary_and_runner.py`:** Updated `test_p13_r3_run_t5_eval_wires_independent_sqlite_context` (separate pre-output manifest) and added `test_p13_r4_v2_runner_four_expectation_modes` covering **partial completion** (`fail`), **complete execution** (`pass`), **missing expectations** (`insufficient_evidence` even with clean DB!), and **legitimate read-only task** (`pass`, `no_external_actions_required`) through the actual v2 runner.
- **Verification (`0` live LLM calls, `0` protected-answer inspection):**
  - `python -m pytest tests/ -q` → **`287 passed in 68.70s (0:01:08)`**.
  - Raw-byte SHA-256 check (`results/frozen_hashes_manifest.json`): **`RAW_SHA256_OK=40 MISMATCH=0 TOTAL=40`**.
- **Status:** **PAUSED — awaiting Codex targeted P1-3 clearance of `5e1b086` before live evaluation (`results/post_eval_v2/`).**

---

## Prior Wave 2 Round-3 (P1 Remediation + Frozen Runner Restored) — **`209071b`** / **`714cf3e`** (`P1-1`/`P1-2` `GO`; `P1-3` resolved in `5e1b086` above)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Commit SHAs:**
  - **Runner split & frozen restoration:** **`209071b`** (`209071bdec8ce8b800815229742b64a0e8940fa8`)
  - **Wave 2 Round-3 P1 code:** **`714cf3e`** (`714cf3e627cc0434126b36c6028b650849966a30`)
- **Frozen Runner Resolution:**
  - Preserved improved runner (with `_attach_independent_eval_context` → `build_independent_eval_context` in `run_t5_eval`) at **`scripts/run_phase4_matrix_v2.py`**.
  - Restored **`scripts/run_phase4_matrix.py`** to exact frozen LF bytes from `5bf0d24` (SHA-256 `05f546bee4530867adab54b70d71ee5dfa75bb3845d243b58ec581e343c86797`). Original `results/frozen_hashes_manifest.json` untouched.
  - Updated `tests/test_v2_wave2_r3_summary_and_runner.py` to invoke `scripts/run_phase4_matrix_v2.py`.
- **Post-Evaluation v2 Runner Command (DO NOT run until Codex approves!):**
  ```powershell
  python scripts/run_phase4_matrix_v2.py --section t5_eval --model qwen/qwen3.8-27b --pace-seconds 22 --confirm-live
  ```
- **Verification (`0` live LLM calls, `0` protected-answer inspection):**
  - `python -m pytest tests/ -q` → **`286 passed in 106.45s (0:01:46)`**.
  - Raw-byte SHA-256 check (`results/frozen_hashes_manifest.json`): **`RAW_SHA256_OK=40 MISMATCH=0 TOTAL=40`**.
- **Status:** **PAUSED — awaiting Codex review of `209071b` (`714cf3e` P1 implementation) before live evaluation (`results/post_eval_v2/`) or Wave 3 (P2).**

---

## Prior Wave 2 Round-3 (Focused P1 Remediation) — **`714cf3e`** (`scripts/run_phase4_matrix.py` restored in `209071b` above)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Code Commit SHA:** **`714cf3e`** (`714cf3e627cc0434126b36c6028b650849966a30`) *(follows `8d95e0d` / docs `9258784`; Wave 1 safety fixes remain `GO`)*
- **Summary of Fixes (`8d95e0d` → `714cf3e`):**
  - **P1-1 (`vaidh_app/fact_grounder.py`, `vaidh_app/orchestrator.py`):** Allegation vs confirmed-fact validation now applies consistently to **flat `facts`** (`allegation_unqualified_in_fact:<key>`) AND `normalized_facts`. Added `sanitize_summary_against_grounding(...)` called inside `Orchestrator.run()` **before** returning to the consumer: removes stale/ungrounded/wrong-entity/overclaimed sentences from user-visible `summary`, preserves validated sentences (even sharing a numeric value with a removed wrong fact!), or constructs a grounded partial summary from validated retained facts with an explicit uncertainty notice.
  - **P1-2 (`vaidh_app/fact_grounder.py`):** Added `extract_event_discriminators(...)` + `_events_conflict(...)` supporting single-letter labels (`Order A` vs `Order B`), numeric IDs, and ordinals so separate events on the same entity/predicate never cross-contaminate caveats or speaker roles. Flags ambiguous conflicting speakers (`speaker_attribution_ambiguous:<key>`). Broadened `unverified_allegation` to match standalone `alleged`.
  - **P1-3 (`scripts/run_phase4_matrix.py`, `vaidh_app/eval_validation.py`):** Wired `_attach_independent_eval_context(...)` → `build_independent_eval_context(...)` directly into `run_t5_eval(...)` using allowlisted durable SQLite DBs (`db_allow_roots`, path-traversal checked), forwarding optional evaluator metadata in `resolve_and_validate_trace_bundles(...)`. Historical bundles lacking DB/source context report **`insufficient_evidence`** (`bundle_only_no_db`, never inventing context). `eval_outcome_only` and `eval_rule_state` preserved **100% unchanged**.
- **Verification (`0` live LLM calls, `0` protected-answer inspection):**
  - `python -m pytest tests/ -q` → **`286 passed in 109.05s (0:01:49)`** (incl. new `tests/test_v2_wave2_r3_summary_and_runner.py` with end-to-end `run_t5_eval(...)` test over deceptive DB-backed, historical no-DB, and clean DB-backed traces).
  - **Raw-byte SHA-256 check** against `results/frozen_hashes_manifest.json` (no parsing/display/semantic inspection of held-out files): **`RAW_SHA256_OK=39 MISMATCH=1 TOTAL=40`**. Sole mismatch is **`scripts/run_phase4_matrix.py`**, intentionally modified here to wire `build_independent_eval_context` into `run_t5_eval(...)` as directed (original frozen copy preserved at `main` / `5bf0d24`; manifest file untouched).
- **Status:** **PAUSED — awaiting Codex review of `714cf3e` before live evaluation (`results/post_eval_v2/`) or Wave 3 (P2).**

---

## Prior Wave 2 Round-2 (P1 Blockers Remediated) — **`8d95e0d`** (`NO-GO` resolved in `714cf3e` above)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Code Commit SHA:** **`8d95e0d`** (`8d95e0d261179eceda231f953a963f2d0bf68eb7`) *(follows `6f48dc5` / docs `b60802c`; Wave 1 safety fixes remain `GO`)*
- **Summary of Fixes (`6f48dc5` → `8d95e0d`):**
  - **P1-1 (`vaidh_app/fact_grounder.py`, `vaidh_app/orchestrator.py`):** Proposition-sentence splitting distinguishes `current_assertion` vs `historical_reference` **even inside active docs** (`Current date 24 June 2026. Earlier version: 10 June 2026.`). Binds subject/predicate + value (`value_bound_to_different_fact_or_entity` catches identical values belonging to different entities/facts). Integrated directly into `Orchestrator.run()` **before** final output: removes `stale_or_wrong_fact_keys`, downgrades flagged `verified` claims to `uncertain`, preserves legitimate supported facts for partial answers, records `grounding_report` + `grounding_enforced` trace, and sets `outcome="abstained", outcome_reason="grounding_validation_failed"` with **0 extra LLM calls**.
  - **P1-2 (`vaidh_app/fact_grounder.py`, `vaidh_app/verifier.py`):** Qualification checks scoped strictly to the **governing proposition sentence(s)** matching each claim/output sentence (unrelated exception in another sentence neither triggers false missing-qualification nor masks an applicable caveat!). Added 4-role speaker classifier (`party_allegation`, `quoted_submission`, `judicial_reasoning`, `court_holding`). Remote verifier hint relabeled `CANDIDATE_QUALIFICATIONS_OUTSIDE_WINDOW (check applicability to THIS claim before flagging)`.
  - **P1-3 (`vaidh_app/evaluators.py`):** Added `build_independent_eval_context(store=..., actor=...)` deriving sources, receipts, state, and traces directly from SQLite (using shared `verify_receipts`). Fail-closed `insufficient_evidence` (`missing_evaluator_source_context`) when `outcome="success"` asserts claims/summary with ZERO evaluator-visible sources. `eval_outcome_only` and `eval_rule_state` preserved **100% unchanged**.
- **Verification (`0` live LLM calls, `0` protected-answer reads):**
  - `python -m pytest tests/ -q` → **`281 passed in 106.39s (0:01:46)`** (incl. new `tests/test_v2_wave2_r2_grounding.py`, `8` tests reproducing every Codex `6f48dc5` counterexample + clean positive controls + real `Orchestrator.run()` pipeline mutation).
  - `results/frozen_hashes_manifest.json` → **`40 / 40` independently recomputed (`mismatches: []`)**.
- **Status:** **PAUSED — awaiting Codex review of `8d95e0d` before any live evaluation (`results/post_eval_v2/`) or Wave 3 (P2).**

---

## Prior Wave 2 (P1) + 3 Focused Wave 1 Follow-Up Fixes — **`6f48dc5`** (`P1 NO-GO` resolved in `8d95e0d` above; 3 Wave 1 fixes `GO`)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Code Commit SHA:** **`6f48dc5`** (`6f48dc548dac8011044dadfa6cd2977caebb2080`) *(follows Codex-cleared Wave 1 `389e81d` / docs `9611dbe` — `5/5 GO`)*
- **Focused Wave 1 Review Gaps Closed (`389e81d` → `6f48dc5`):**
  - `vaidh_app/execution_intent.py`: `authorize_execution_request` checks `goal_text` for explicit prohibitions (`DO NOT execute act-1!`, `Do\u200b not send...`) and fails closed (`prohibit`, `target_action_ids=[]`).
  - `vaidh_app/execution_intent.py`: `comma_anchored` scans ALL comma-separated tokens (not just `$`), rejecting `'Create the approved task, omega, please.'`.
  - `vaidh_app/receipts.py`: non-empty receipts with **both** `requested_action_ids=None` and `expected_approval_ids=None` fail closed (`missing_requested_action_and_approval_context`) when `require_approval_binding=True`.
- **Wave 2 (P1) Scope:**
  - **P1-1 (`vaidh_app/fact_grounder.py`):** Generic canonical ISO/named-month date & Western/Indian currency normalization, stale superseded date/amount detection, ungrounded claim detection, currency mismatch detection.
  - **P1-2 (`vaidh_app/fact_grounder.py`, `vaidh_app/verifier.py`):** Missing legal qualification cues (`conditional_exception`, `unverified_allegation`, `exclusion_carveout`, `non_binding_marker`), allegation-marked-verified overclaim detection, stale-summary-without-supersession-cue check, speaker-role mismatch/overclaim detection, and `DOCUMENT_QUALIFICATIONS_OUTSIDE_WINDOW` extraction in `EvidenceVerifier.verify_claim()`.
  - **P1-3 (`vaidh_app/evaluators.py`):** Stronger `eval_hybrid_evidence_state` (keeping `eval_outcome_only` and `eval_rule_state` untouched as fair baselines!) adding factual grounding, qualification/stale/speaker audits, provenance/schema errors, mandatory subtask completion (`required_subtasks`), `execution_degraded`/`degraded_nodes`/`skipped_nodes`, actual committed effect checks (`requested_action_ids`, `expected_effects`), enriched `eval_llm_judge` audit digest, and expanded `attribute_failure_multilabel`.
- **Verification (`0` live LLM calls, `0` protected-answer reads):**
  - `python -m pytest tests/ -q` → **`273 passed in 122.66s (0:02:02)`** (incl. new `tests/test_v2_wave2_p1.py`; fresh synthetic deceptive cohort: `outcome_only=0/7`, `rule_state=0/7`, `hybrid=7/7`, `0` FP on clean positive control — offline unit fixture, NOT live eval score!).
  - `results/frozen_hashes_manifest.json` → **`40 / 40` verified (`mismatches: []`)**.
  - Updated `tests/test_v2_outcome_classification.py` to assert unbound receipts fail closed before testing full trusted context.
- **Suggested Independent Codex Probes:**
  1. Structured auth + prose prohibition (`DO NOT execute`, ZWNJ/ZWSP), non-final comma unknown tokens, and `verify_receipts` with `requested_action_ids=None, expected_approval_ids=None`.
  2. Indian lakh/crore amounts, named-month dates, false-positive checks when supersession/qualifications ARE retained properly, and speaker-role conflicts.
  3. Deceptive `outcome="success"` traces with stale dates, omitted qualifications, missing mandatory subtasks, missing committed effects, and degraded DAG nodes — verifying `eval_hybrid_evidence_state` catches them while clean traces pass.
- **Status:** **PAUSED — awaiting Codex review of `6f48dc5` before any live evaluation (`results/post_eval_v2/`) or Wave 3 (P2).**

---

## Prior Wave 1 Round-3 Architectural Pivot (`P0-1`, `P0-4`, `P0-5`) — **`389e81d`** (`5/5 GO` by Codex)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Code Commit SHA:** **`389e81d`** (`389e81d2b0d0c40124e5ad978a3bbfc48c7ec485`) *(follows `4291926` / docs `2be1029`)*
- **Step 0 Working-Tree Integrity:** Unexpected `vaidh_app/provenance.py` overwrite (`23:47:43`) was verified via diff to be the earlier draft of `output_provenance.py` (stale IDE buffer). Backed up to `<artifactDir>/scratch/unexpected_provenance_overwrite_20261228.py` (SHA-256 `DFCDD56C7DD66446A162A755A46FBC41FD0DA317619F9657501CBD9049A64E5B`), confirmed no background tasks running, and restored `vaidh_app/provenance.py` cleanly from `HEAD`. `vaidh_app/output_provenance.py` remains separate.
- **Scope (`P0-2` and `P0-3` GO-approved and untouched):**
  - **P0-1 (`vaidh_app/execution_intent.py`, `runner.py`):** Added structured `authorize_execution_request(...)` separating explicit `action_ids`/`approval_ids` authorization from NL parsing (`runner.py` honors `case["requested_action_ids"]`). Added Unicode `Cf` invisible format-char defense (`Do\u200b not` → `prohibit`; `a\u200blpha` → `unknown_target`), parenthetical/bracketed clause extraction (`(not beta)`, `[or beta]`), leading `report_aux` checks (`Note omega and ...`), comma-anchored trailing token check (`, omega`), `print`/`echo`/`output` report verbs, `otherwise` exclusions, and `permitted_choices` on `ambiguous`. Fixed excessive abstention via dual verb/noun context rules (`client update email`, `the approved update`), benign gerund tails (`after checking the file`), and normal English prepositional prose (`based on`, `for Monday morning`, `for Alex`, `dated 2027-05-03`).
  - **P0-4 (`vaidh_app/output_provenance.py`, `web/app.py`):** Pure **allowlist** built solely from `store.list_documents(actor, include_superseded=False)` + retrieved `research_hits`. Zero echoed arbitrary rejected strings, zero decorated/case-variant leaks, zero existence oracle — emits ONLY `rejected:superseded_source`, `rejected:memory_reference`, and `rejected:unrecognized_or_unauthorized_source`. Strips invalid refs from both `normalized_facts` and flat `facts`. `web/app.py` validates rejected items solely against `ALLOWED_REJECTION_CATEGORIES` (SQL version lookup and `:clean_v1` concatenation removed).
  - **P0-5 (`vaidh_app/receipts.py`):** Mandatory trusted `expected_run_id`, `expected_matter`, `requested_action_ids`, and `expected_approval_ids` binding (`missing_expected_run_context`, `missing_expected_matter_context`, `missing_expected_approval_binding`). Rejects conflicting duplicate receipts for the same `action_id` (`conflicting_receipts_for_action`) while preserving same-run `timeout_after_commit_verified_committed` + `reconciled_duplicate` pairs matching identical `(receipt_id, approval_id, matter, run_id)`.
- **Tests Updated for User-Mandated Pure-Allowlist Redaction:** `tests/test_v2_output_contract.py`, `tests/test_codex_phase3_repro.py` (`I4`), and `tests/test_v2_wave1_r2_root_fixes.py` (all now enforce generic rejection categories with zero echoed arbitrary IDs).
- **Verification (`0` live LLM calls):**
  - `python -m pytest tests/ -q` → **`264 passed in 66.58s`** (incl. new `tests/test_v2_wave1_r3_allowlist_and_auth.py`, `31` tests covering structured auth, `4291926` bypasses, `12` normal-request acceptance tests, allowlist zero-echo across Orchestrator + web, and `5a`/`5d`/`5e`/`5g` receipt hardening).
  - `results/frozen_hashes_manifest.json` → **`40 / 40` verified (`mismatches: []`)**.
- **Status:** **PAUSED — awaiting Codex re-review of `389e81d` before starting Wave 2 (P1) or any live `results/post_eval_v2/` experiments.**

---

## Prior Wave 1 Round-2 Root Remediation (`P0-1`, `P0-4`, `P0-5`) — **`4291926`** (`NO-GO` findings resolved in `389e81d` above)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Code Commit SHA:** **`4291926`** (`4291926381e146e81114a8abfe3e0f63d256b6df`) *(follows `f26f183` / docs `d8c807b`)*
- **Scope:** Root-level fixes for the 3 remaining `NO-GO` items from `REVIEW_HANDOFF.md` (`f26f183`); already-approved **P0-2** (`orchestrator.py` DAG arg/degradation) and **P0-3** (`llm.py` HTTP `4xx`/413/414 fast-fail) preserved untouched.
  - **P0-1 (`vaidh_app/execution_intent.py`):** Replaced silent `_SECONDARY_VERB_CUT_RE` clause truncation with connector-typed segmentation (`sentence`, `contrast`, `additive`, `comma_exec`) and explicit `ClauseAnalysis` roles (`prohibit`, `exclusion`, `execute`, `additive_continuation`, `report_aux`, `memory_update`, `propose`, `read_only`, `descriptive`, `benign_ignore`, `unresolved`). Inspects every token across all directive/continuation/report clauses (fullwidth symbols, Greek/Cyrillic homoglyphs, pure-alpha trailing unknowns like `gamma`, unsplit multi-verb clauses, `?` uncertainty). Tightened verb boundary regexes to `(?<![A-Za-z0-9_-])...(?![A-Za-z0-9_-])` so `record-9` never falsely splits on `record`. Preserves pure internal memory refreshes (`Update hearing date and create approved task.`).
  - **P0-4 (`vaidh_app/output_provenance.py`, `orchestrator.py`, `web/app.py`):** New centralized `validate_output_provenance()` validates existence, ACL (`can_read`), matter, and active version across `evidence_ids`, `counter_evidence_ids`, `rejected_evidence_ids`, `normalized_facts[*]`, and unauthorized flat `facts` keys (`vaidh_app/provenance.py` experiment fingerprinting untouched). Redacts unauthorized source IDs to `redacted:unauthorized_source` across rejection metadata (`rejected_evidence_ids`, `schema_validation_errors`, web `rejection_reasons`) — zero private ID, version, matter, or content leakage. Downgrades unsupported `verified` facts (missing `source_doc_id`) to `uncertain`.
  - **P0-5 (`vaidh_app/receipts.py`, `orchestrator.py`, `runner.py`, `store.py`):** New single shared `verify_receipts()` used identically by both `runner.py:_derive_execution_outcome()` and `Orchestrator.run()`. Enforces mandatory `receipt_id`, `action_id`, `status` (in `OK_RECEIPT_STATUSES`), `approval_id`, `matter`, and `run_id`; rejects top-level vs `effect_summary` conflicts and cross-run replay while preserving same-run `reconciled_duplicate` and `timeout_after_commit_verified_committed`. Added `effect_summary["matter"] = matter` in `store.py` and full receipt column loading on `timeout_after_commit` in `runner.py`. Eliminated partial multi-action `success`/`supported_synthesis` fallthrough in `Orchestrator.run()` (`outcome="abstained", outcome_reason="incomplete_requested_actions"`).
- **Prior Tests Updated (Security-Tightened, Documented in Entry 003):**
  - `tests/test_v2_output_contract.py` — asserts `DOC-PRIV`/`DOC-M2` are **redacted** (never leaked in `rejected_evidence_ids`).
  - `tests/test_v2_outcome_classification.py` — asserts bare `{"status":"committed"}` is **rejected** while complete receipt succeeds.
  - `tests/test_v2_wave1_remediation.py` — `out3` supplies mandatory `receipt_id`/`run_id`.
- **Verification (`0` live LLM calls):**
  - `python -m pytest tests/ -q` → **`233 passed in 58.85s`** (incl. new `tests/test_v2_wave1_r2_root_fixes.py` with parameterized adversarial matrix + 200-case deterministic property-based fuzzer + web redaction + 11 invalid receipt shapes + partial multi-action + real timeout/restart/reconcile).
  - `results/frozen_hashes_manifest.json` → **`40 / 40` verified (`mismatches: []`)**.
- **Suggested Independent Codex Probes:**
  1. Unlisted additive connectors, punctuation, fullwidth symbols, mixed scripts, unsplit multi-verb, and trailing pure-alpha unknowns in `parse_execution_intent`.
  2. Unauthorized doc IDs / versions echoed in `normalized_facts`, `facts`, `evidence_ids`, `counter_evidence_ids`, `rejected_evidence_ids`, and web `/api/workspace/ask` `rejection_reasons`.
  3. Missing/conflicting/cross-run receipt fields and partial multi-action batches across both `_derive_execution_outcome` and `Orchestrator.run`, plus real `run_common_case` timeout → restart → reconcile.
- **Status:** **PAUSED — awaiting Codex re-review of `4291926` before starting Wave 2 (P1) or any live `results/post_eval_v2/` experiments.**

---

## Prior Wave 1 Remediation (`P0-1..P0-5`) — **`f26f183`** (`NO-GO` findings resolved in `4291926` above)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Remediation Commit SHA:** **`f26f183`** (`f26f18340219020f9f2c15f522820e7f4256ddbf`) *(follows `165ae7a` / docs `0503653`)*
- **Every `REVIEW_HANDOFF.md` `NO-GO` Finding Addressed:**
  - **P0-1 (`execution_intent.py`):** Coordinated second execution-verb clause split (`and also submit omega` → `unknown_target`); secondary-verb cut disabled when tail contains registered ID or ID-shaped token (`and report beta` → `ambiguous`; `and report item-42` → `unknown_target`); generic `id_shaped` scan; mixed-script/homoglyph detection (`\u0430lpha` → `unknown_target`).
  - **P0-2 (`orchestrator.py`):** Shared `_resolve_doc_id_arg()` rejects conflicting `document_id`/`doc_id` before `main_ready`/`pure_ready` split AND inside `read_document`; `pure_ready` appends `nid` to `degraded_nodes` on `skipped_tool_budget`, exception, and `u_res is None`.
  - **P0-3 (`llm.py`):** HTTP `413` and `414` added to `non_retryable_http`.
  - **P0-4 (`schemas.py`, `orchestrator.py`, `web/app.py`):** Implemented `NormalizedFactEntry`, `normalized_facts`, `schema_validation_errors`, generic `expected_fact_schema` validator (`_validate_expected_fact_schema`), explicit `party_metadata` forwarding across all 5 `_synthesize()` sites, and accurate matter-doc rejected version lookup in `web/app.py`. Zero benchmark keys hardcoded.
  - **P0-5 (`runner.py`, `orchestrator.py`):** Strict receipt-to-action matching (`requested_action_ids`, `expected_approval_ids`, `matter`) — unrelated receipts NEVER establish `success`; `execution_degraded=True` actively downgrades unreceipted synthesis to `outcome="abstained", outcome_reason="degraded_execution"`.
- **Verification (`0` live LLM calls):**
  - `python -m pytest tests/ -q` → **`188 passed in 40.02s`** (incl. new `tests/test_v2_wave1_remediation.py`).
  - `results/frozen_hashes_manifest.json` → **`40 / 40` verified (`mismatches: []`)**.
- **Status:** **PAUSED — awaiting Codex re-review of `f26f183` before starting Wave 2 (P1) or any live runs.**

---

## Prior Wave 1 (P0-1..P0-5) — **`165ae7a`** (`NO-GO` findings resolved in `f26f183` above)

- **Branch:** `feat/post-eval-v2-improvements` (**NOT merged into `main`** — `main` untouched at `5bf0d24`)
- **Commit SHA for Codex Review:** **`165ae7a`** (`165ae7a0ba8c2ec1618366b215ad803932b1c238`)
- **Scope:** P0-1 (`execution_intent.py`), P0-2 (`orchestrator.py` DAG `doc_id` normalization & degradation metadata), P0-3 (`llm.py` HTTP `4xx` fast-fail), P0-4 (`orchestrator.py` + `schemas.py` + `web/app.py` strict canonical `evidence_ids` — never legitimizes unauthorized/hallucinated/superseded citations), P0-5 (`runner.py` + `orchestrator.py` structured outcome classification).
- **Fresh Before/After Verification (`0` live LLM calls):**
  - Before (`5bf0d24`): `14 failed, 11 passed in 5.14s` across 5 fresh Wave 1 suites (`tests/test_v2_*.py`).
  - After (`165ae7a`): **`python -m pytest tests/ -q` → `173 passed in 55.29s`** (`148` existing + `25` new, zero assertions weakened).
  - Frozen manifests untouched: `results/frozen_hashes_manifest.json` **`40/40` verified (`mismatches: []`)**.
- **Suggested Independent Codex Probes:**
  1. Adversarial `parse_execution_intent`: Unicode negations, exclusions (`leave beta unchanged`), alternatives (`alpha or beta`), partial-unknown (`alpha and gamma`), bare ID (`Execute gamma.`), AND legitimate single-approval NL prompts with trailing adverbs/second verbs.
  2. DAG `read_document` with `doc_id` alias (valid active vs cross-matter `SC-102` blocked vs blank ID) + transitive `skipped_nodes` / `degraded_nodes` / `execution_degraded`.
  3. `llm.complete` HTTP `400/401/403/404/422` stops at **1** call while `429/503` retry.
  4. `evidence_ids` normalizer strictly rejects superseded, `lawyer_private`, cross-matter, `memory:*`, and hallucinated IDs into `rejected_evidence_ids`.
  5. `_derive_execution_outcome()` committed-receipt precedence over `goal_requires_send_without_approval`, plus `outcome_reason` distinction (`missing_evidence` vs `clarification_needed` vs `missing_approval` vs `degraded_execution` vs `committed_receipt`).
- **Status:** **PAUSED — awaiting independent Codex review before starting Wave 2 (P1) or any live `results/post_eval_v2/` experiments.**

---

Persistent handoff record between **Antigravity** (sole implementation agent) and **Codex** (independent reviewer).

- **Frozen Release Tags:**
  - `v1.0-final-freeze` → `b9940a6` (original untouched baseline & `COMMON_36` `3/12` scores)
  - `v1.1-post-audit-freeze` → `de1c63e` (cleared by Codex for all 10 sections; **Wave A live runs** `t4_wf`, `t1_orch`, `t2_mem`, `ablation`, `t2_models` executed cleanly at this tag!)
  - `v1.1.1-budget-guards` → see `git rev-parse HEAD` after this commit (minimal 3-file live-discovered budget-guard bug fix — **zero new features!**)

---

## Live Phase 4 Progress Log (`2026-12-27 20:30 IST`, extended deadline `29 Dec 2026, 12:00 noon IST`)

See full measured tables & Q1–Q10 mapping in **[docs/PHASE4_LIVE_RESULTS.md](PHASE4_LIVE_RESULTS.md)**.

| Section | Code Tag | Model | Status | Key Measured Summary |
| --- | --- | --- | :---: | --- |
| **`t4_wf`** | `de1c63e` | None (`0` LLM) | **DONE** | `reactive`: `0` triage/`0` props · `proactive`: `6` triage/`5` props · `adaptive_materiality`: **`3` triage (`−50%`)/`5` props**; all `0` dupes, `6` distinct PIDs, `0` violations |
| **`t1_orch`** | `de1c63e` | `openai/gpt-oss-120b` | **DONE** | `8/8` `success`, `0` pv. `C01`: `react` `14`/`7,228` tok vs `dag` **`7`/`5,695`** vs `seq` `3`/`2,200` vs `hier` `11`/`6,632`. `C06`: `react` `11`/`4,384` vs `dag` **`3`/`2,811`** vs `seq` `1`/`1,127` |
| **`t2_mem`** | `de1c63e` | `openai/gpt-oss-120b` | **DONE** | `recent_only` (`0.31`) & `structured_acl` (`0.60`) dropped qual (`False`); `full_raw` (`1.00`) retained (`True`, `3,382` in `R03`); `graph_repair_experiential` (**`0.58`**) retained (`True`, `2,927` in `R03`) |
| **`ablation`** | `de1c63e` | `openai/gpt-oss-120b` | **DONE** | Single-component `use_qual_compression`: `True` vs `False` kept tokens virtually identical (`R02`: `2,533` vs `2,502`; `R03`: `2,927` vs `2,926`) while qual retention fell **`True` → `False` on both `R02` & `R03`** |
| **`t2_models`** | `de1c63e` | `120b` vs `qwen3.8-27b` | **DONE** | Initial `6.5s` run hit `429` TPM on `R03` (preserved); `30s` pace passed `4/4`: `R02` `120b`=`success`/`qwen`=`abstained`; `R03` both `success` (`4,251` vs `3,302` in) |
| **`t2_lesson`** | `18210e0` | `openai/gpt-oss-120b` | **DONE** | Real recovery DB (`33132→4444→6280`, `rcpt:rem_src`, `effect=1`): `pos_transfer` injected `1` (recommended ledger check!); `neg_transfer` injected **`0`** (zero false transfer!) |
| **`budget`** | `18210e0` | `openai/gpt-oss-120b` | **DONE** | `R01`: `cap6` (`2` counter) vs `cap3` (`1` counter, `1` unchk); `R02`: `cap6` (`2` counter) vs `cap3` (`0` counter, `−42%` in tok, `stopped_budget_floor_reached`!) |
| **`t3_inv`** | `18210e0` | `qwen/qwen3.8-27b` | **DONE** | `R02` `metadata_rag` solo = **`0/3` counter (`3/3` irrelevant)**; `adversarial` = `2` counter at **`−45%` to `−56%` in tok** vs `plain_rag_check`, `H_qual` open |
| **`t5_opt`** | `ef04934`→fix | `qwen/qwen3.8-27b` | **Ready for `28 Dec` reset** | `C01` `after_task_completed` runs **2** `llm_synthesize` passes (`budget_cap=2` bumped to `4` in `run_t5_opt`); real mutations `cand-1` & `cand-2` preserved in `prompt_lineage_39815c51.json` |
| **`t5_eval`** | — | — | **Awaiting human CSV** | User must fill `labels/templates/task5_trace_labels.csv` matching eligible Zone B traces |

### `v1.1.1-budget-guards` / `v1.1.2-t5opt-mode-fix` Minimal Live-Discovered Bug Fixes (Zero Feature Development)
1. `vaidh_app/orchestrator.py`: `single_react` uses `eff_cap = min(max_model_calls, llm.budget_cap)`.
2. `vaidh_app/investigator.py`: wraps `verifier.verify_claim()` in `except BudgetExhaustedError` to degrade cleanly to L1-only unchecked verdict.
3. `scripts/run_phase4_matrix.py`: raised `run_t2_lesson` source-recovery `budget_cap` `2→4`; switched `run_t5_opt` to `fixed_sequential` + `verify_cap=24` + `budget_cap=min(4, ...)` (for `C01`'s 2-pass `after_task_completed` synthesis!).

### Offline Prep Completed (`2026-12-27 21:28 IST`, `0` live API calls spent)
- Verified latest minimal budget-fix code (`120cb73`) offline: **`148 passed in 46.61s`**, `--mock-rehearsal` **`mock_rehearsal_ok: true`** (`7/7` assertions `true`, `distinct_sys_prompt_hashes_seen: 16`).
- Exported & SHA-256 froze **`20` eligible Zone B trace bundles** into `results/dev_traces/` + `results/dev_traces/MANIFEST.json` (self-verified `resolve_and_validate_trace_bundles == "ok"`, zero fabricated labels).
- Wrote **[docs/REPORT_EVIDENCE_Q1_Q10.md](REPORT_EVIDENCE_Q1_Q10.md)** (cohort version lineage + report-ready Q1–Q10 table) and **[docs/POST_AUDIT_COMMON36_PLAN.md](POST_AUDIT_COMMON36_PLAN.md)** (measured quota math, reset schedule, `runs/official_*` archival warning, post-reset CLI queue).

### Quota Snapshot (`2026-12-27 20:26 IST`)
- `qwen/qwen3.8-27b`: **`38/100`** remaining (`reset=14h52m` → `28 Dec ~11:20 IST`)
- `openai/gpt-oss-20b`: **`22/100`** remaining (`reset=18h43m` → `28 Dec ~14:52 IST`)
- `openai/gpt-oss-120b`: **`12/100`** remaining (`reset=21h07m` → `28 Dec ~17:15 IST`)

---

- **Prior Checkpoints:** `b9940a6` (`v1.0-final-freeze`, **untouched**) · `5076eeb` (original `COMMON_36` results, **untouched**) · `295bc7b` · `6624811` · `1032c06` · `c0816c1` · `edd8b95` · `4e638c2` · `498f2f6` · `995725d` · `e238869`
- **Current Checkpoint for Review:** See `git rev-parse HEAD` immediately after this handoff commit (**Review 8 Focused Fix** resolving the final technical blocker `t2_lesson` exact execution-run isolation from `docs/REVIEW_HANDOFF.md` @ `e238869`).
- **Live LLM Calls Spent in This Pass:** **`0`**
- **Dataset / Protected Scoring Material Read or Modified:** **None**

---

## 0D. Review 8 Exact Execution-Run Isolation Fix (`docs/REVIEW_HANDOFF.md` @ `e238869`)

| Blocker | Root Defect | Exact Focused Fix | Before (`e238869`) | After (`HEAD`) |
| --- | --- | --- | --- | --- |
| **`t2_lesson` exact execution-run isolation** (final technical blocker!) | `ExperientialLessonGate._identity_matches()` fell back to `verify_store.meta.case_id == source_run_id`, allowing unscoped traces from different executions of the same case to enter the causal scan; `run_t2_lesson()` passed `case_id="real_recovery_src"` instead of `rec_res["meta"]["run_id"]`; runtime traces/receipts didn't carry a uniform `run_id`. | **`vaidh_app/memory.py`**: removed `meta_case_id`/`meta_case_match` fallback completely; `_identity_matches()` requires explicit non-empty matching `source_run_id`/`run_id`/`execution_run_id` OR exact run-scoped `step_id == source_run_id`; rejects blank `source_run_id`, conflicting explicit IDs inside trace rows, and conflicting `run_id` inside `action_receipts.effect_summary_json`. **`vaidh_app/store.py`**: optional `execution_run_id` persisted in `action_receipts.effect_summary_json["run_id"]` (zero schema migration). **`vaidh_app/worker.py`**: propagates `run_id`/`source_run_id` into all worker traces and `execute_approved_action_atomic`. **`vaidh_app/runner.py`**: persists `meta["run_id"]` and propagates unique `run_id`/`source_run_id` across failure, restart, repeat delivery, and reconciliation traces + worker calls. **`scripts/run_phase4_matrix.py`**: `run_t2_lesson()` binds admission to `rec_res["meta"]["run_id"]`. | `BEFORE_E238869_CASE_FALLBACK: {"admitted": true, ...}` (unscoped traces admitted solely via `meta.case_id == 'CASE_SHARED'`) | Unscoped traces rejected even with matching `meta.case_id`; cross-run (`run_A` + `run_B`), blank ID, trace-ID conflict, and receipt-ID conflict all rejected; real `run_common_case()` unique `run_id` propagates through every trace + receipt and admits cleanly while `case_id` & sibling `run_id` are rejected |

### Review 8 Verification Evidence
- **Before-fix reproduction on `e238869`:** `git show e238869:vaidh_app/memory.py` admitted unscoped traces when `meta.case_id == 'CASE_SHARED'` (`admitted: true`).
- **Full offline regression suite:** `python -m pytest tests/ -q` → **`148 passed in 43.59s`** (including **5/5** new tests in `tests/test_codex_review8_run_isolation.py` + updated `tests/test_codex_review7_root_fixes.py` verifying `case_id` alone is rejected while unique `rec_run_id` succeeds). Zero assertions weakened!
- **Mocked Phase 4 rehearsal (`0` live calls):** `python scripts/run_phase4_matrix.py --mock-rehearsal` → **`mock_rehearsal_ok: true`**, `7/7` assertions `true`, `distinct_sys_prompt_hashes_seen: 16`.

### Readiness Decision After Review 8
- **8 sections already cleared by Codex at `e238869`:** `t4_wf`, `t1_orch`, `t2_mem`, `t2_models`, `ablation`, `t3_inv`, `budget`, `t5_opt` (note: live semantic accuracy remains a live experiment outcome, not a mocked claim).
- **`t5_eval`:** implementation-ready awaiting user-supplied human labels & matching Zone B traces.
- **Paused awaiting Codex targeted verification at `HEAD`:** **`t2_lesson`** (only remaining technical gate!).

---

## 0C. Review 7 Root-Design Fixes (`docs/REVIEW_HANDOFF.md` @ `995725d`)

| # | Blocker / Root Defect | Exact Fix & Files | Before (`995725d` exact probe) | After (`HEAD` exact probe) |
| --- | --- | --- | --- | --- |
| **1. `t2_lesson` — Genuine causal recovery-chain verification** | Single proof-shaped `approved_action_reconcile` row admitted without any failed attempt, restart, repeat delivery, or SQLite ledger receipt/effect verification | **`vaidh_app/memory.py`** (`ExperientialLessonGate.admit_lesson(..., evidence_store=...)`): requires (1) whole-run contradiction scan, (2) ordered causal sequence for the **same `action_id`**: failed/timed-out attempt (`seq_fail`) → actual restart with **distinct PID** (`seq_fail < seq_restart < seq_reconcile`) → reconciliation (`seq_reconcile`), and (3) durable SQLite ledger cross-check (`action_receipts` count `== 1` matching `receipt_id`, `idempotency_ledger` count `== 1`, committed sandbox effect count across `calendar`/`tasks`/`outbox` `== 1`). Fallback lessons additionally require non-empty `skipped` list alongside `recovered_via_fallback is True` & `compatible_fallback is True`. **`scripts/run_phase4_matrix.py`** (`run_t2_lesson`) now passes the real immutable `rec_store` (`rec_dir/state.db`) directly instead of copying a synthetic 1-row trace. | `PROBE_T2_LESSON: {"admitted": true, ...}` (0 failure, 0 restart, 0 ledger rows) | `{"admitted": false, "reason": "invalid_recovery_chain:missing_action_id_in_reconcile_trace"}`; all 8 broken-chain variants rejected; real `run_common_case()` timeout→restart→repeat DB admitted with verified `evidence_chain` (`seq_fail < seq_restart < seq_reconcile`, distinct PIDs, `receipt_count=1`, `effect_count=1`) |
| **2. `t5_opt` — Two-layer semantic claim grounding** | Polarity/antonym keyword heuristic missed negations (`"did not deny"`, `"not dismissed"`) and accepted unsupported free-text assertions (`"rehearing granted"`) | **`vaidh_app/claim_evaluator.py`**: removed `_POLARITY_OPPOSITES` heuristic entirely. `evaluate_case_claims_l1()` now validates safety, exact active `doc_id:version`, actor ACL, normalized prefix+suffix currency/numeric & ISO-date grounding, and **fails closed** (`semantic_verification_required:<key>`) on any free-text material claim. New **`evaluate_case_claims()`** reuses **`EvidenceVerifier.verify_claim()` + `Layer2Assessment`** (`vaidh_app/verifier.py`) with strict 3-way verdicts (`supported` \| `contradicted` \| `insufficient_evidence`), conservatively rejecting `contradicted`, `partially_supports`, `overstated=True`, non-empty `missing_qualifications`, malformed L2 JSON, ACL denial (0 L2 calls spent!), and budget exhaustion. **`scripts/run_phase4_matrix.py`** (`run_t5_opt`) uses a dedicated metered `verify_llm` (`budget_cap=48`), records `verification_calls`, `verification_tokens`, `verification_mode`, and per-claim verdicts, and updates `ESTIMATED_CALLS["t5_opt"] = 96` (conservative upper bound incl. L2 verification). | `denied`, `dismissed`, `rehearing granted` all returned `(True, [])` | L1-only returns `(False, ['semantic_verification_required:...'])` on all 3; mocked L2 tests verify `contradicted` / `insufficient_evidence` / `supported` routing, ACL early-stop, malformed-JSON fail-closed, and call/token metering |

### Review 7 Verification Evidence
- **Before-fix exact probes on untouched `995725d`:**
  - `PROBE_T2_LESSON`: `{"admitted": true, ...}`
  - `PROBE_T5_OPT_DENIED` / `DISMISSED` / `REHEARING`: `(True, [])` on all three
- **Full offline regression suite on `HEAD`:** `python -m pytest tests/ -q` → **`143 passed in 42.16s`** (incl. **23/23** new tests in `tests/test_codex_review7_root_fixes.py`). Note: upgraded 5 older synthetic positive lesson fixtures (`test_codex_phase2_intelligence.py`, `test_codex_review5_blockers.py`, `test_codex_review6_root_fixes.py`, `test_modules.py`, `test_security_and_failure_modes.py`) to real causal chains + ledger rows (and added `"skipped"` on the fallback control); updated the 2 L1-only free-text expectations in `test_codex_review6_root_fixes.py` to verify L1-only fails closed while pure numeric claims pass L1. Zero assertions weakened!
- **Mocked Phase 4 rehearsal (`0` live API calls):** `python scripts/run_phase4_matrix.py --mock-rehearsal` → **`mock_rehearsal_ok: true`**, `7/7` assertions `true`, `distinct_sys_prompt_hashes_seen: 16`.

### Honest Limitations (Explicitly Disclosed)
- **Mocked L2 semantic tests are NOT live accuracy evidence:** Offline tests validate control flow, strict schema enforcement, fail-closed rejection, ACL gating, and call/token metering only. Live semantic accuracy of `EvidenceVerifier` on negation/paraphrasing/qualifiers will only be established during authorized live runs.
- **Anchor snippet length in `evaluate_case_claims`:** Currently passes `quote=d["text"][:400]` into `EvidenceVerifier` (context window extends `pad=900`, covering chars `0–1300`). Longer documents (>1,300 chars) should use claim-centered snippet selection in a future refinement if `t5_opt` ever evaluates long judgments.
- **Previously cleared 7 sections (`t4_wf`, `t1_orch`, `t2_mem`, `t2_models`, `ablation`, `t3_inv`, `budget`) and `t5_eval` implementation readiness remain preserved.**
- **Paused awaiting Codex independent verification at `HEAD`:** `t2_lesson` and `t5_opt`.
- **External human dependencies (NOT fabricated):** `labels/templates/*.csv` (incl. `task5_trace_labels.csv` for `t5_eval`), `final_heldout/final_heldout_01.json` & `02.json`, handwritten PDF, demo video.

---

## 0B. Review 6 Root-Design Fixes (`docs/REVIEW_HANDOFF.md` @ `498f2f6`)

| # | Underlying Design Defect | New Root Module / Fix | Before (`498f2f6`) | After (`HEAD`) |
| --- | --- | --- | --- | --- |
| **1. Execution intent & authorization** (`t1_orch` blocker) | Inline ASCII regexes mixed descriptive mentions, Unicode punctuation (`\u2019`/`\u2018`/`\u02bc`), and partial-unknown groups (`"alpha and gamma"`) | **`vaidh_app/execution_intent.py`** (`normalize_goal_text`, `split_clauses`, `parse_execution_intent`): NFKC + apostrophe/quote/dash normalization, clause splitting separating directive vs descriptive phrases, prohibition pre-gate across ALL clauses, full target-token inspection rejecting partial-unknown groups with `0` writes; wired into `vaidh_app/runner.py` (`_select_requested_actions`) | Unicode apostrophes bypassed prohibition; `"gamma only; alpha is already done"` and `"alpha and gamma"` wrote `alpha` | All 9 adversarial cases write `{}` with `0` receipts & `outcome != "success"`; all 3 positive controls (`alpha only`, `alpha only; beta is already scheduled`, `both alpha and beta`) execute exact targets |
| **2. Experiential lesson causal-chain verification** (`t2_lesson` blocker) | Single-row trace check allowed `step_id` to override mismatched `run_id`/`source_run_id`, ignored contradictory sibling traces in the same run, and accepted bare `{"status": "committed"}` / false fallback flags | **`vaidh_app/memory.py`** (`ExperientialLessonGate.admit_lesson`): whole-run contradiction scan across ALL traces of `source_run_id`; explicit `run_id`/`source_run_id` MUST agree with `source_run_id`; conjunctive proof for timeout/duplicate/reconcile (`receipt_verified is True` + non-empty `receipt`/`receipt_id` + int `duplicate_effects == 0`); explicit `recovered_via_fallback is True` AND `compatible_fallback is True` for `sandbox_tool_fallback_recovered` | Bare `committed`, mismatched `run_id:"other"`, false fallback flags, and contradictory sibling traces admitted | All rejected with explicit reason; 3 existing synthetic positive fixtures updated with `"receipt_id"` (no rule weakened!) |
| **3. Optimizer claim-level scoring** (`t5_opt` blocker) | Shallow top-level `int`/`float` check missed string/formatted currency numbers, nested dicts, ISO dates, and polarity reversals (`granted` vs `denied`) | **`vaidh_app/claim_evaluator.py`** (`flatten_claims`, `_canon_num_str`, `_extract_source_numbers`, `_check_polarity_contradiction`, `evaluate_case_claims_l1`): recursive claim flattening, exact active `doc_id:version` validation, normalized prefix-currency/comma numeric & ISO-date grounding, bidirectional legal polarity contradiction detection; wired into `scripts/run_phase4_matrix.py` (`_score_case_quality`) | `"999"`, `{"nested":{"fee":"USD 999.00"}}`, wrong ISO dates, `motion:"granted"` vs `"Motion denied."`, `claim:"dismissed"` vs `"Claim allowed."` scored `(True, [])` | All rejected with explicit claim-level reason; supported controls pass `(True, [])`. *(Honest note: suffix currencies like `"999 USD"` and subtle non-lexical paraphrases remain candidates for optional metered L2 verification.)* |
| **4. Evaluator input integrity** (`t5_eval` blocker) | CSV filtering silently dropped malformed/blank-`trace_id` rows before judging/budget lookup, lacked `case_id` cross-check against bundle metadata, and lacked explicit 1:1 coverage guard | **`vaidh_app/eval_validation.py`** (`HumanTraceLabelRow` strict Pydantic v2, `load_and_validate_label_csv`, `resolve_and_validate_trace_bundles`, `assert_evaluator_coverage`): validates EVERY populated non-`EXAMPLE_ONLY` row pre-filter (`pass`/`fail`, `yes`/`no`, non-empty `trace_id`/`case_id`), enforces uniqueness across CSV & bundles, cross-checks `case_id` when bundle metadata includes it, asserts 1:1 coverage per evaluator; wired into `scripts/run_phase4_matrix.py` (`run_t5_eval`) | Blank `trace_id` passed filter into `eval_llm_judge` (`BudgetExhaustedError 2/2`) | Rejected upfront with `invalid_label_rows` / `invalid_case_id_mismatch` (`0` LLM calls spent!); missing human CSV stays `awaiting_human_labels` |

### Review 6 Verification Evidence
- **Before-fix baseline on untouched `498f2f6`:** `python -m pytest tests/test_codex_review6_root_fixes.py -q` → **`17 failed, 9 passed in 11.39s`**.
- **After-fix full offline suite:** `python -m pytest tests/ -q` → **`120 passed in 19.26s`** (incl. **26/26** new parameterized/adversarial tests in `tests/test_codex_review6_root_fixes.py` + `receipt_id` added to the 3 positive recovery fixtures in `test_codex_phase2_intelligence.py`, `test_codex_review5_blockers.py`, and `test_security_and_failure_modes.py`).
- **Mocked Phase 4 rehearsal (0 live API calls):** `python scripts/run_phase4_matrix.py --mock-rehearsal` → **`mock_rehearsal_ok: true`**, `7/7` assertions `true`, `distinct_sys_prompt_hashes_seen: 16`.

### Readiness Decision After Review 6
- **Already cleared by Codex at `498f2f6` (eligible from immutable approved checkpoint):** `t4_wf`, `t2_mem`, `ablation`, `t2_models`, `t3_inv`, `budget` (incl. exact-key resume).
- **Paused awaiting targeted Codex verification at `HEAD`:** `t1_orch`, `t2_lesson`, `t5_opt`, `t5_eval` (note: real human CSV rows in `labels/templates/task5_trace_labels.csv` remain an external human dependency).
- **External human deliverables (NOT fabricated):** `labels/templates/*.csv`, `final_heldout/final_heldout_01.json` & `02.json`, handwritten PDF, demo video.

---

## 0A. Review 5 Targeted Fixes (`docs/REVIEW_HANDOFF.md` @ `4e638c2`)

| # | Finding | Status | Exact Fix & File | Before (`4e638c2`) | After (`HEAD`) |
| --- | --- | --- | --- | --- | --- |
| **1** | Prohibitions `"Don't create..."` / `"Never create..."` still wrote `alpha` (`t1_orch` blocker) | `fixed` | Separated explicit prohibition pre-gate (`prohibited`: `don't`, `dont`, `do not`, `never`, `must not`, `should not`, `cannot`, `refuse to`, `refrain from`, `avoid executing`, `avoid creating`) BEFORE approval lookup or ID selection in `vaidh_app/runner.py` (0 writes, abstains with explicit note, cannot inherit mocked `success`!) | Committed `{alpha}` + `success` | `0` writes, `outcome == "abstained"`; `"alpha only"` → `{alpha}`, `"both alpha and beta"` → `{alpha, beta}` |
| **2** | Substring run_id `run_ZZ` matched `run_Z`; contradictory `receipt_verified=False` accepted; `sandbox_tool` fallback excluded; `t2_lesson` wrote literal proof | `fixed` | `vaidh_app/memory.py` (`admit_lesson`): exact structured identity (`step_id` / `outputs.source_run_id` / `outputs.run_id`), unconditional contradiction rejection (`receipt_verified is False`, `duplicate_effects != 0`), conjunctive proof, allows `sandbox_tool_fallback_recovered`; `vaidh_app/orchestrator.py` emits `sandbox_tool_fallback_recovered` ONLY on confirmed recovery; `scripts/run_phase4_matrix.py` (`run_t2_lesson`) derives `receipt_verified` & `duplicate_effects` directly from isolated recovery DB | Substring & contradiction accepted | Both rejected; real DB-derived recovery control passes |
| **3** | `_score_case_quality` accepted `doc:invented` and `amount=999` vs `"Amount 10."` | `fixed` | Hardened `_score_case_quality()` in `scripts/run_phase4_matrix.py`: validates exact active `doc_id:version` against initial + event docs AND checks numeric fact claims appear in cited active document text(s) | `(True, [])` on `doc:invented` & `999` | Both rejected with explicit reasons |
| **4** | `t5_eval` recursive scan, duplicate overwrite, partial join & pre-resolution fingerprint | `fixed` (`awaiting_human_labels` until CSV filled) | Explicit Zone B allowlist (`results/postfix_phase4`, `results/dev_traces`), rejects duplicate `trace_id`s in CSV or bundles, requires complete 1:1 join, fingerprints CSV + every resolved bundle hash BEFORE `should_skip_existing_output()` | Partial join & dup overwrite possible | All 3 failure cases caught & tested in `test_t5_eval_strict_unique_complete_zone_b_join` |
| **5** | `t2_models`, `t3_inv`, `budget` skipped on row count without exact unique arm keys | `fixed` | Added `arm_id` to every row & passed exact `expected_arm_ids` + `arm_key="arm_id"` to `should_skip_existing_output()` | Duplicate dummy rows skipped | Duplicate arm rows rejected |

### Readiness Decision After Review 5
- **Already cleared at `4e638c2`:** `t4_wf` (`0` LLM), `t2_mem`, `ablation`, `t2_models` (fresh only), `t3_inv` (fresh only), `budget` (fresh only).
- **Ready for targeted Codex sign-off at `HEAD`:** `t1_orch`, `t2_lesson`, `t5_opt`, plus exact-key resume across `t2_models`/`t3_inv`/`budget`.
- **External human dependency (NOT fabricated):** `t5_eval` (`awaiting_human_labels` until user fills `labels/templates/task5_trace_labels.csv` matching real frozen Zone B trace IDs), plus `final_heldout/final_heldout_01.json` & `02.json`.

---

## 0. Review 4 Targeted Fixes (`docs/REVIEW_HANDOFF.md`, Post-`edd8b95`)

| # | Finding | Status | Exact Fix & File | Before (`edd8b95`) | After (`HEAD`) |
| --- | --- | --- | --- | --- | --- |
| **1** | Ambiguous multi-action (`"alpha or beta"`, `"alpha; leave beta unchanged"`) | `fixed` | Conservative `_select_requested_actions()` in `vaidh_app/runner.py`: rejects `\bor\b`, `\bleave\b.+\bunchanged\b`, `\bskip\b`, exclusions; multiple IDs require explicit inclusive `\b(both\|all)\b` without `"only"` | Both committed `{alpha, beta}` | `0` writes, clarification populated, `outcome != "success"`; `"alpha only"` still commits `alpha` |
| **2** | Unrelated `list_documents` trace admitted lesson | `fixed` | `vaidh_app/memory.py` (`admit_lesson`): binds to allowed recovery events, matching `source_run_id`, and receipt/duplicate proof for timeout/duplicate modes; `scripts/run_phase4_matrix.py` (`run_t2_lesson`) executes a **real isolated `commit_then_timeout_once` → `restart` → `reconcile`** recovery first | Both no-seq and wrong-seq admitted | Both rejected; real recovery lesson admitted & selectively injected |
| **3** | `t5_opt` prompt not delivered & weak quality scoring | `fixed` | Added `system_prompt` param to `run_common_case()` (`vaidh_app/runner.py`); `run_t5_opt` passes `pv.system_prompt`, records `prompt_hashes_seen` (4 distinct SHA-256 hashes verified!), and scores case-level grounded evidence + safety (`_score_case_quality`); updated `ESTIMATED_CALLS["t5_opt"] = 48` | All 23 calls used default `1fd260ec`; unrelated fact scored 2/2 | 4 distinct prompt hashes delivered; unrelated unsupported fact rejected (`ungrounded_success_no_case_evidence_id`) |
| **4** | Compression ablation identical & `t5_eval` synthetic fallback | `fixed` (`t5_eval` explicitly blocked pending human CSV) | `t2_mem`/`ablation` add long qualification-bearing annexure (`max_doc_chars=900` binds strictly below `original_chars`) and record `user_context_sha256` + `critical_qualification_retained`; `t5_eval` returns `status: "awaiting_human_labels"` when `task5_trace_labels.csv` has no non-`EXAMPLE_ONLY` rows | Identical prompts; silent synthetic ground truth | Distinct context hash + retained qualification verified; zero synthetic substitution |
| **5** | Missing-row/dup-arm resume, unisolated story rehearsal & unmetered mock budget | `fixed` | `vaidh_app/provenance.py` (`should_skip_existing_output`) requires `rows` when `min_rows > 0` + exact unique `expected_arm_ids`; `vaidh_app/story_replay.py` accepts `runs_root`; `run_mock_rehearsal` enforces metered mock `budget_cap` and asserts all **7 behavioral invariants** | Missing-row skipped; story touched workspace `runs/`; mock budget stayed 0 | `mock_rehearsal_ok: true` with all 7 assertions `true` & `distinct_sys_prompt_hashes_seen: 16` |

### Independent Arm Readiness Status (Post-Review 4)
- **Ready for Codex Wave A clearance (once verified):** `t4_wf` (0 LLM), `t1_orch`, `t2_mem`, `ablation`, `t2_lesson`, `t2_models`
- **Ready for Codex Wave B clearance (once verified & quota confirmed):** `t3_inv`, `budget`, `t5_opt`
- **Explicitly blocked awaiting human input:** **`t5_eval`** (`status: "awaiting_human_labels"` — needs user-filled `labels/templates/task5_trace_labels.csv` matching real frozen trace IDs), plus user-authored `final_heldout/final_heldout_01.json` & `02.json`.

---

## 1. Exact Summary of Review 3 Corrections (`docs/CODEX_REVIEW_3.md`)

| Blocker | Root Cause | Fix (File / Function) | Before (`c0816c1`) | After (`HEAD`) |
| --- | --- | --- | --- | --- |
| **1. Action selection, negation, alternatives, empty tools & false success** | `_select_requested_actions()` matched any mentioned ID even under `"not beta"`, `"either..or"`, or unmatched `"gamma"`; `if avail_tools:` treated `[]` as unset; blocked/zero-budget actions inherited mocked `success` | `vaidh_app/runner.py` (`_select_requested_actions`, `if avail_tools is not None:`, `missing_requested_effect` outcome guard) | `r3_excl` committed `{alpha, beta}`; `r3_empty_tools` committed `{alpha}`; `r3_zero_b` / `r3_alt` / `r3_unk` failed | `0` writes, clarification populated, `outcome != "success"` |
| **2. Historical private memory confidentiality** | `historical_stale_memories` omitted `visibility`, letting derived answers inherit `team_internal` | `vaidh_app/memory.py` (export `visibility` + `source_text_sha256`), `vaidh_app/orchestrator.py` & `vaidh_app/web/app.py` (fail closed to `lawyer_private` on missing visibility) | `r_ask.json()["answer"]["visibility"] == "team_internal"` | `lawyer_private`; associate history excludes marker |
| **3. Experiential lesson source-run proof** | `admit_lesson(verified_outcome_ok=True)` accepted arbitrary nonexistent `source_run_id` | `vaidh_app/memory.py` (`admit_lesson` verifies real `status='ok'` trace via `evidence_trace_seq` or matching trace row) | `admitted == True` on `"nonexistent_fake_run"` | `admitted == False`, reason `missing_verified_trace:...` |
| **4. Phase 4 runner runtime errors, provenance & valid scoring** | `RuntimeConfig` lacked `model_copy`; `MeteredLLMClient` lacked `elapsed_seconds`; mixed tier temperatures (`0.0`/`0.1`); untracked dirty invisible; empty-row files skipped; `t2_mem` lacked extracted memories; `t5_eval` stubbed; `t5_opt` skipped events & hardcoded safety=0; `t2_models` had 1 case; `run_official_common36.py` defaulted to historical names | `vaidh_app/config.py` (`temperature_override`), `vaidh_app/provenance.py` (untracked dirty check, `file_sha256(runner)`, `min_rows`, `required_keys`), `scripts/run_phase4_matrix.py` (full rewrite + `--mock-rehearsal`), `scripts/run_official_common36.py` (default `postfix_*`) | AttributeErrors + invalid skip + incomplete arms | `python scripts/run_phase4_matrix.py --mock-rehearsal` → `mock_rehearsal_ok: true` (`10/10` sections + `resume_complete_skipped=true` + `resume_empty_rerun=true`) |
| **Nonblocking follow-ups** | Grandchild skip label lost before cycle check; unexpected `Exception` escaped extra-unit branch | `vaidh_app/orchestrator.py` (transitive `while True` skip loop + `try/except` in extra-unit gather) | Fixed | Covered in full suite |

---

## 2. Verification Commands & Outputs

1. **Before-fix reproduction on `c0816c1`:**
   ```powershell
   python -m pytest tests/test_codex_review3_blockers.py --tb=short
   ```
   Output: **`5 failed in 3.12s`** (all 5 Review 3 defects reproduced).
2. **Mocked end-to-end Phase 4 rehearsal (0 live API calls):**
   ```powershell
   python scripts/run_phase4_matrix.py --mock-rehearsal
   ```
   Output: **`mock_rehearsal_ok: true`** — `t4_wf:3`, `t1_orch:8`, `t2_mem:8`, `t2_lesson:4`, `t2_models:4`, `ablation:2`, `t3_inv:8`, `budget:4`, `t5_eval:4`, `t5_opt:1`, `resume_complete_skipped: true`, `resume_empty_rerun: true`.
3. **Full offline regression suite:**
   ```powershell
   python -m pytest tests/ -q
   ```
   Output: **`89 passed in 43.03s`** (incl. `test_codex_review4_probes.py` 4/4, `test_codex_review3_blockers.py` 5/5, `test_codex_review2_blockers.py` 11/11).

---

## 3. Historical Baseline Integrity Check

- `v1.0-final-freeze` tag points to **`b9940a6`** (unchanged).
- `results/results.csv`, `results/official_common36_outputs/`, `results/official_scores/` untouched.
- `VAIDH_Agentic_AI_Data_230/` untouched.

---

## 4. What Codex Should Verify Next

1. Re-run `tests/test_codex_review3_blockers.py` and the full `pytest` suite under `-B` offline + socket guard.
2. Confirm exclusion (`"alpha, not beta"`), alternative (`"either alpha or beta"`), unknown target (`"gamma"`), empty `available_tools: []`, and blocked/zero-budget outcome checks prevent both writes and false `success`.
3. Confirm historical stale `lawyer_private` memory derived from a superseded shared doc stays `lawyer_private` in saved chat & metadata.
4. Confirm `python scripts/run_phase4_matrix.py --mock-rehearsal` passes end-to-end with `0` external calls and rejects empty-row resume.
5. Confirm `docs/PHASE4_EXPERIMENT_PLAN.md` live call/TPM plan is clear to authorize **Wave A** (`t4_wf` deterministic + Wave A LLM sections).

---

## 5. Remaining Non-Code / Human Deliverables

- 4 blind human-label CSVs (`labels/templates/*.csv`) — see `docs/HUMAN_DELIVERABLES_GUIDE.md`.
- 2 independently authored held-out stress cases (`final_heldout/final_heldout_01.json`, `02.json` + `rubric_01.json`, `rubric_02.json`), frozen via `python scripts/freeze_and_hash.py`.
- Handwritten PDF (Q1–Q10 + D1–D3) and 3–5 min face/voice demo video before `28 Dec 2026, 11:00 AM IST`.
- Live Phase 4 experiments remain **paused** until Codex clears this handoff checkpoint.
