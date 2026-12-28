# Post-Evaluation Improvement Log (`docs/POST_EVALUATION_IMPROVEMENT_LOG.md`)

**Purpose:** Append-only engineering ledger tracking **every** post-evaluation change after the `28 Dec 2026` baseline/post-audit evaluation wave (`main` **`5bf0d24`**).  
**Deadline:** **`30 December 2026, 12:00 PM IST`**  
**Roles:** **Antigravity** = sole implementation agent · **Codex** = independent reviewer

## Integrity & Cohort Separation Rules
1. **Never overwrite or mutate historical cohorts:**
   - `v1.0-final-freeze` (`b9940a6`): `results/results.csv`, `results/official_common36_outputs/`, `results/official_scores/`, `runs/v1_official_archive/`
   - `post_audit` (`5bf0d24`): `results/postfix_results.csv`, `results/postfix_common36_outputs/`, `results/postfix_official_scores/`, `results/postfix_phase4/`, `results/post_freeze_heldout/`, `results/frozen_hashes_manifest.json`
2. **Every subsequent experiment cohort** MUST write to a distinct versioned folder (e.g., `results/post_eval_v2/`) and record exact `git_sha`, pinned model ID, `use_cache=False`, and dirty state.
3. **Preserve all failures, regressions, and negative findings** honestly alongside improvements.
4. **Update `PROJECT_CONTEXT.md`** after every milestone.

---

## Frozen Baseline Reference Point (Start of Log)

| Cohort | Commit / Tag | Key Measured Snapshot | Status |
| --- | :---: | --- | --- |
| Original `COMMON_36` | `b9940a6` (`v1.0-final-freeze`) | `baseline`: `3/12`, `71` calls, `0` pv · `proposed`: `3/12`, `42` calls, `0` pv | **Frozen & untouched** |
| Post-audit Phase B (`9/9`) | `de1c63e` / `18210e0` / `5bf0d24` | `t1`: `−50–73%` calls · `t2` ablation: `2/2 vs 0/2` · `t3`: `−45–56%` in tok · `t4`: `−50%` triage · `t5_opt`: retained `static-v1` | **Frozen & untouched** |
| Post-audit `COMMON_36` | `5bf0d24` (`post_audit_rerun`) | `baseline`: `3/12`, `43` calls, `0` pv · `proposed`: `3/12`, `38` calls, `0` pv (`C10`/`C12` abstained) | **Frozen & untouched** |
| `t5_eval` (`9` binary)* | `5bf0d24` (`qwen3.8-27b`) | `hybrid`: `P=0.67, R=0.50`, `deceptive_catch=0/2` (ALL 4 evaluators `0/2`) | **Frozen & untouched** |
| `final_heldout_01/02`* | `5bf0d24` (`qwen3.8-27b`) | `H1`: `needs_approval`, `outbox=0`, `INR 6,150,000` · `H2`: strict G6 (`outbox=0`), `3` distinct PIDs | **Frozen & untouched** |

*(`*` = AI-assisted candidate labels / AI-assisted post-freeze held-out authoring with `AGENTS.md` auto-loaded; partial held-out coverage.)*

---

## Change Entries (Append Newest Below)

### Entry 003 — Wave 1 Round-2 Root-Level Remediation (`f26f183` NO-GO Review Findings)
- **Date / Time (IST):** `2026-12-28 22:59 IST`
- **Priority / Scope:** **P0-1, P0-4, P0-5 root-level redesign** (`execution_intent.py`, `output_provenance.py`, `receipts.py`, `orchestrator.py`, `runner.py`, `store.py`, `web/app.py`). Already-approved **P0-2** and **P0-3** preserved untouched.
- **Commit SHA:** **`4291926`** (`4291926381e146e81114a8abfe3e0f63d256b6df`) on `feat/post-eval-v2-improvements` (`main` untouched at `5bf0d24`).
- **Root-Level Changes:**
  - `P0-1` (`vaidh_app/execution_intent.py`): Eliminated silent clause truncation (`_SECONDARY_VERB_CUT_RE`). Replaced with connector-typed segmentation (`sentence`, `contrast`, `additive`, `comma_exec`) and explicit `ClauseAnalysis` roles (`prohibit`, `exclusion`, `execute`, `additive_continuation`, `report_aux`, `memory_update`, `propose`, `read_only`, `descriptive`, `benign_ignore`, `unresolved`). Inspects every token in execution, additive-continuation, and report-aux clauses (including pure-alpha tokens like `gamma`, fullwidth symbols, Greek/Cyrillic homoglyphs, unsplit multi-verb clauses, and `?` uncertainty). Uses `(?<![A-Za-z0-9_-])...(?![A-Za-z0-9_-])` identifier boundaries so `record-9` never falsely splits on verb `record`. Preserves pure internal memory refreshes (`Update hearing date and create approved task.`).
  - `P0-4` (`vaidh_app/output_provenance.py`, `orchestrator.py`, `web/app.py`): Created centralized `validate_output_provenance()` enforcing existence, ACL (`can_read`), matter, and active version across `evidence_ids`, `counter_evidence_ids`, `rejected_evidence_ids`, `normalized_facts[*]`, and unauthorized flat `facts` keys. Left `vaidh_app/provenance.py` (experiment fingerprinting) untouched. Redacts unauthorized (private/cross-matter) source identifiers to `redacted:unauthorized_source` across rejection metadata (`rejected_evidence_ids`, `schema_validation_errors`, and web `rejection_reasons`), preventing version/content/ID leakage. Downgrades unsupported `verified` facts (missing `source_doc_id`) to `uncertain` and fails closed with `outcome="abstained", outcome_reason="provenance_validation_failed"`.
  - `P0-5` (`vaidh_app/receipts.py`, `orchestrator.py`, `runner.py`, `store.py`): Created single shared `verify_receipts()` used identically by `runner.py:_derive_execution_outcome()` and `Orchestrator.run()`. Requires mandatory non-empty `receipt_id`, `action_id`, `status` (in `OK_RECEIPT_STATUSES`), `approval_id`, `matter`, and `run_id`; rejects conflicts between top-level and `effect_summary` fields; prevents cross-run replay while preserving legitimate same-run `reconciled_duplicate` and `timeout_after_commit_verified_committed`. Added `effect_summary["matter"] = matter` in `store.py` and updated `runner.py` timeout recovery query to preserve full receipt fields. Eliminated partial multi-action `success`/`supported_synthesis` fallthrough in `Orchestrator.run()` (`outcome="abstained", outcome_reason="incomplete_requested_actions"`).
- **Test Updates (Security-Tightened Contracts):** Updated 3 prior Wave 1 tests whose old assertions expected weak behavior: `tests/test_v2_output_contract.py` (now asserts `DOC-PRIV`/`DOC-M2` are **redacted** rather than echoed in `rejected_evidence_ids`), `tests/test_v2_outcome_classification.py` (now asserts bare `{"status":"committed"}` is **rejected** while complete receipt succeeds), and `tests/test_v2_wave1_remediation.py` (`out3` supplies mandatory `receipt_id`/`run_id`). Added `tests/test_v2_wave1_r2_root_fixes.py` (`45` new tests incl. 200-case deterministic property-based fuzzer, all `f26f183` counterexamples, web redaction, 11 invalid receipt shapes, partial multi-action orchestrator check, and real restart/timeout/reconcile runner integration).
- **Intermediate Failures Caught & Fixed:** (1) Initial module naming collision overwrote `vaidh_app/provenance.py` → restored verbatim from `HEAD` and moved validator to `vaidh_app/output_provenance.py`. (2) Missing `nonlocal unauth_count` in `_validate_id_list`. (3) `update` on memory refresh (`Update hearing date and create approved task.`) → added strict `memory_update` classification requiring zero IDs/sandbox nouns/homoglyphs. (4) Hyphenated `record-9` matched `\brecord\b` → tightened verb regex boundaries to `(?<![A-Za-z0-9_-])...(?![A-Za-z0-9_-])`. (5) Web test needed explicit `assoc` participant creation.
- **Verification (`0` live LLM calls):** `python -m pytest tests/ -q` → **`233 passed in 58.85s`** (`0` failures); `results/frozen_hashes_manifest.json` → **`40 / 40` verified (`mismatches: []`)**.
- **Measured Improvement:** Offline suite expanded `188 → 233` (`+45` tests + 200-case property-based fuzzer); closed all 3 remaining `NO-GO` findings at root.
- **Codex Review Status:** **`READY_FOR_REVIEW`** (`4291926`)

### Entry 002 — Wave 1 Remediation (`165ae7a` NO-GO Review Findings)
- **Date / Time (IST):** `2026-12-28 22:37 IST`
- **Priority / Scope:** **P0-1..P0-5 remediation** (`execution_intent.py`, `orchestrator.py`, `llm.py`, `schemas.py`, `runner.py`, `web/app.py`)
- **Commit SHA:** **`f26f183`** (`f26f18340219020f9f2c15f522820e7f4256ddbf`) on `feat/post-eval-v2-improvements` (`main` untouched at `5bf0d24`)
- **Root Causes Remediated:**
  - `P0-1`: Split clauses before coordinated second execution verbs (`and (also )?<exec_verb>`); prevented secondary-verb cut when tail contains registered ID or ID-shaped token; scanned `id_shaped` tokens (`item-42`, `omega-99`) anywhere in command object; added mixed-script/homoglyph detection (`unknown_target`, `0` writes).
  - `P0-2`: Added shared `_resolve_doc_id_arg()` rejecting conflicting `document_id` vs `doc_id` before `main_ready`/`pure_ready` split AND inside `read_document`; tracked `degraded_nodes` on ALL `pure_ready` failure branches (`skipped_tool_budget`, exception, `u_res is None`).
  - `P0-3`: Added HTTP **`413`** and **`414`** to `non_retryable_http`.
  - `P0-4`: Added `NormalizedFactEntry`, `normalized_facts`, `schema_validation_errors`, generic caller-supplied `expected_fact_schema` validator (`_validate_expected_fact_schema`), and explicit `party_metadata` forwarding across all 5 `_synthesize()` call sites via scoped instance attributes. Fixed `web/app.py` rejected matter-doc version resolution (no false `:clean_v1` on superseded matter docs).
  - `P0-5`: Strict receipt matching against `requested_action_ids`, `expected_approval_ids`, and `matter` in both `_derive_execution_outcome()` and `Orchestrator.run()` — unrelated receipts NEVER establish `success`! `execution_degraded=True` actively downgrades unreceipted synthesis to `outcome="abstained", outcome_reason="degraded_execution"`.
- **Tests Added / Run:** Added `tests/test_v2_wave1_remediation.py` (`15` tests covering every reviewer counterexample + generic edge cases). `python -m pytest tests/ -q` → **`188 passed in 40.02s`** (`40/40` frozen manifest SHA-256 hashes verified intact).
- **Experiments Run:** `0` live LLM calls (no Wave 2, no merge to `main`).
- **Failures / Regressions:** Initial remediation run hit `1 failed` (`Execute alpha and report item-42.`) → fixed via generic `id_shaped` token scan; full rerun `188/188` green.
- **Measured Improvement:** Closed all 4 `NO-GO` findings + `P0-3` HTTP `413` nit; offline suite expanded `173 → 188`.
- **Codex Review Status:** **`READY_FOR_REVIEW`** (`f26f183`)

### Entry 001 — Wave 1 (P0-1 through P0-5): Intent, DAG Args, 4xx Fast-Fail, Canonical Evidence IDs & Outcome Classification
- **Date / Time (IST):** `2026-12-28 22:20 IST`
- **Priority / Scope:** **P0-1..P0-5** (`execution_intent.py`, `llm.py`, `schemas.py`, `orchestrator.py`, `runner.py`, `web/app.py`)
- **Commit SHA:** **`165ae7a`** (`165ae7a0ba8c2ec1618366b215ad803932b1c238`) on branch `feat/post-eval-v2-improvements` (`main` untouched at `5bf0d24`)
- **Root Cause & Rationale:**
  - `P0-1`: `noun_anchored`/`and_anchored` treated adverbs (`exactly`) and secondary verbs (`report`, `deadline`) as unknown action IDs; bare `Execute alpha.` fell through to `read_only`. Fixed via secondary-verb clause cutting, stopword hardening, and bare-ID command detection while keeping Unicode negations, exclusions, alternatives, partial-unknown groups, and multi-approval ambiguity strictly fail-closed (`0` writes).
  - `P0-2`: DAG planner alias `doc_id` ignored by `read_document` (`"Document not found: :latest"`). Added `doc_id -> document_id` normalization, blank-ID guard, and explicit `degraded_nodes`/`skipped_nodes`/`execution_degraded` propagation.
  - `P0-3`: `llm.py` retried deterministic HTTP `4xx` errors (`400/401/403/404/422`), burning `3/3` budget on `400`. Now fails fast after `1` call and tags `err_tag = <kind>_http_<status>`; keeps retries on `429`/`5xx`.
  - `P0-4`: Added strict active-set canonical `evidence_ids`/`counter_evidence_ids` normalizer stripping `:vN` ONLY for active permitted versions; superseded, private, cross-matter, `memory:*`, and hallucinated IDs route to `rejected_evidence_ids` (never legitimized!). Preserved `web/app.py` `I4` `doc_id:clean_v1` rejection format.
  - `P0-5`: Fixed `_derive_execution_outcome()` so committed receipts take precedence over `goal_requires_send_without_approval`; added `outcome_reason` (`committed_receipt`, `missing_approval`, `missing_evidence`, `clarification_needed`, `degraded_execution`, `supported_synthesis`, `supported_synthesis_uncited`).
- **Files Changed:** `vaidh_app/execution_intent.py`, `vaidh_app/llm.py`, `vaidh_app/schemas.py`, `vaidh_app/orchestrator.py`, `vaidh_app/runner.py`, `vaidh_app/web/app.py` + 5 new fresh test suites (`tests/test_v2_execution_intent.py`, `tests/test_v2_dag_args_and_degradation.py`, `tests/test_v2_llm_retry_policy.py`, `tests/test_v2_output_contract.py`, `tests/test_v2_outcome_classification.py`).
- **Before-Fix Repro (`5bf0d24`):** `pytest tests/test_v2_*.py -q` → **`14 failed, 11 passed in 5.14s`**.
- **Intermediate Interaction Catch (Full Suite):** `2 failed, 171 passed` (`test_react_observation_reaches_synthesis_and_repeat_stop` & `test_ordinary_brief_runs_l1_citation_check_and_exports_rejections`) — resolved cleanly without weakening any assertion.
- **After-Fix Verification (`165ae7a`):** `python -m pytest tests/ -q` → **`173 passed in 55.29s`** (`0` failures, `40/40` frozen manifest SHA-256 hashes verified intact).
- **Experiments Run:** `0` live LLM calls (awaiting Codex review before Wave 2 or live `results/post_eval_v2/` runs).
- **Failures / Regressions:** None remaining after full-suite verification.
- **Measured Improvement:** Offline regression coverage expanded `148 → 173` (`+25` fresh P0 tests, `14/14` reproduced failures resolved).
- **Codex Review Status:** **`READY_FOR_REVIEW`** (`165ae7a`)

### Entry 000 — Log Initialization & Pre-Audit State Sync
- **Date / Time (IST):** `2026-12-28 20:17 IST`
- **Priority / Scope:** Documentation & Governance (zero code/prompt/threshold changes)
- **Base Commit SHA:** `5bf0d24` (`main`)
- **Rationale:** Capture complete current project state, updated deadline (`30 Dec 2026, 12:00 PM IST`), AI-assisted label disclosures, all completed evaluations, known defects, and P0/P1/P2 backlog before beginning the post-evaluation improvement audit.
- **Files Changed:** `PROJECT_CONTEXT.md`, `docs/POST_EVALUATION_IMPROVEMENT_LOG.md`
- **Tests Run:** None (docs-only; last full suite `148/148` passed on `5bf0d24`, UI subset `9/9` passed after Lab refresh).
- **Experiments Run:** `0` live LLM calls.
- **Failures / Regressions:** None introduced.
- **Measured Improvement:** N/A (baseline ledger initialization).
- **Codex Review Status:** Pending audit kickoff.

---

## Template for Subsequent Entries

```markdown
### Entry NNN — <Short Descriptive Title>
- **Date / Time (IST):** YYYY-MM-DD HH:MM IST
- **Priority / Scope:** P0 / P1 / P2 — <module(s)>
- **Commit SHA:** `<short_sha>` (branch: `...`)
- **Root Cause & Rationale:** <exact defect observed + why this generic fix solves it>
- **Files Changed:** `<path>`, ...
- **Tests Added / Run:** `<command>` → `<exact result>` (incl. before-fix repro if bugfix!)
- **Experiments Run:** `<command / output path / model / use_cache=False>` (or `0 live calls`)
- **Failures / Regressions:** <honest report, or `None observed`>
- **Measured Improvement:** <before → after numbers; NEVER fabricate!>
- **Codex Review Status:** Pending / Cleared / Blocked (`<notes>`)
```
