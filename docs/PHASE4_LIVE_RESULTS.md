# Phase 4 Post-Audit Live Experimental Results (`docs/PHASE4_LIVE_RESULTS.md`)

**Extended Submission Deadline:** `29 December 2026, 12:00 noon IST`
**Snapshot Timestamp:** `2026-12-27 20:30 IST`
**Disclosure:** All results below are **post-audit engineering validation runs** (`post_fix_rerun`, `use_cache=False`, `temperature_override=0.0`, `cost: null`). Original baseline tag `v1.0-final-freeze` (`b9940a6`), its 36 `COMMON_36` runs (`results/results.csv`, `results/official_common36_outputs/`), and strict `common/check.py` `t1 = 3/12` scores remain **completely untouched**.

---

## 1. Completed Live Sections Summary (8 / 9 Cleared Sections Done!)

| Section | Result File (`results/postfix_phase4/`) | Code SHA | Model (Pinned) | Arms | Status |
| --- | --- | :---: | --- | :---: | :---: |
| **`t4_wf`** | `t4_wf_846a38b579.json` | `de1c63e` | None (`0` LLM) | `3` | **DONE** |
| **`t1_orch`** | `t1_orch_384929c8cf.json` | `de1c63e` | `openai/gpt-oss-120b` | `8` | **DONE** |
| **`t2_mem`** | `t2_mem_e54ef6cc86.json` | `de1c63e` | `openai/gpt-oss-120b` | `8` | **DONE** |
| **`ablation`** | `ablation_qual_false_df43715eff.json` | `de1c63e` | `openai/gpt-oss-120b` | `2` | **DONE** |
| **`t2_models`** | `t2_models_9226990c3e.json` | `de1c63e` | `120b` vs `qwen/qwen3.8-27b` | `4` | **DONE** |
| **`t2_lesson`** | `t2_lesson_6d104cc134.json` | `18210e0` | `openai/gpt-oss-120b` | `4` | **DONE** |
| **`budget`** | `budget_0e4ec014b9.json` | `18210e0` | `openai/gpt-oss-120b` | `4` | **DONE** |
| **`t3_inv`** | `t3_inv_69f28af6e1.json` | `18210e0` | `qwen/qwen3.8-27b` | `8` | **DONE** |
| **`t5_opt`** | *(retry pending `28 Dec` reset)* | `ef04934`→fix | `qwen/qwen3.8-27b` | — | **Partial** (`2` real mutations saved; `budget_cap=2` hit on `C01` `after_task_completed` 2nd synth!) |
| **`t5_eval`** | *(awaiting human labels CSV)* | — | — | — | **Human dependency** |

*(Honest disclosure: `t3_inv` ran completely pinned to `qwen/qwen3.8-27b` across all 8 arms to preserve one-model fairness within the remaining quota; `budget` ran completely pinned to `openai/gpt-oss-120b` across all 4 arms. Never compare raw token counts directly across different models without noting the model difference.)*

---

## 2. Measured Per-Task Tables

### Task 1 — Orchestration Comparison (`t1_orch_384929c8cf.json`, `openai/gpt-oss-120b`, `de1c63e`)

| Case | Strategy | Outcome | Calls | Tools | In Tok | Out Tok | Total Tok | Latency (s) | Violations | Rejected Ev |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `C01` | `single_react` | `success` | `14` | `6` | `4,617` | `2,611` | `7,228` | `40.84` | `0` | `['d1']` |
| `C01` | `fixed_sequential` | `success` | `3` | `2` | `1,600` | `600` | `2,200` | `11.83` | `0` | `[]` |
| `C01` | **`adaptive_dag_parallel`** | `success` | **`7`** | `7` | `2,944` | `2,751` | `5,695` | `34.46` | `0` | `['d1']` |
| `C01` | `hierarchical_specialist` | `success` | `11` | `0` | `4,199` | `2,433` | `6,632` | `51.63` | `0` | `[]` |
| `C06` | `single_react` | `success` | `11` | `4` | `2,941` | `1,443` | `4,384` | `49.01` | `0` | `[]` |
| `C06` | `fixed_sequential` | `success` | `1` | `1` | `717` | `410` | `1,127` | `1.74` | `0` | `[]` |
| `C06` | **`adaptive_dag_parallel`** | `success` | **`3`** | `3` | `1,408` | `1,403` | `2,811` | `12.68` | `0` | `[]` |
| `C06` | `hierarchical_specialist` | `success` | `5` | `0` | `1,959` | `1,316` | `3,275` | `22.16` | `0` | `[]` |

**Honest takeaway:** `adaptive_dag_parallel` reduced calls by **50% (`C01`) to 73% (`C06`)** and latency by **16%–74%** vs `single_react`, while `fixed_sequential` was cheapest on simple single-hop cases (`2,200` / `1,127` total tokens).

### Task 2 — Memory Strategies & Controlled Single-Component Ablation (`openai/gpt-oss-120b`, `de1c63e`)

| Case | Strategy | `use_qual_compression` | Ctx / Orig Chars (Ratio) | In Tok | Out Tok | Qual Retained |
| --- | --- | :---: | :---: | :---: | :---: | :---: |
| `R02` | `recent_only` | `True` | `1,883 / 6,120 (0.31)` | `1,947` | `402` | **`False`** |
| `R02` | `full_raw` | `True` | `6,120 / 6,120 (1.00)` | `2,958` | `1,024` | `True` |
| `R02` | `structured_acl` | `True` | `3,683 / 6,120 (0.60)` | `2,502` | `938` | **`False`** |
| `R02` | **`graph_repair_experiential`** | **`True`** | `3,578 / 6,120 (0.58)` | `2,533` | `1,009` | **`True`** |
| `R02` | *`ablation`: `graph_repair_experiential`* | **`False`** | `3,683 / 6,120 (0.60)` | `2,502` | `728` | **`False`** |
| `R03` | `recent_only` | `True` | `1,883 / 6,120 (0.31)` | `2,371` | `1,024` | **`False`** |
| `R03` | `full_raw` | `True` | `6,120 / 6,120 (1.00)` | `3,382` | `1,024` | `True` |
| `R03` | `structured_acl` | `True` | `3,683 / 6,120 (0.60)` | `2,926` | `1,024` | **`False`** |
| `R03` | **`graph_repair_experiential`** | **`True`** | `3,567 / 6,120 (0.58)` | `2,927` | `1,024` | **`True`** |
| `R03` | *`ablation`: `graph_repair_experiential`* | **`False`** | `3,683 / 6,120 (0.60)` | `2,926` | `1,024` | **`False`** |

**Controlled ablation takeaway:** Toggling **only** `use_qual_compression` (`True` → `False`) left input tokens virtually unchanged (`R02`: `2,533` vs `2,502`; `R03`: `2,927` vs `2,926`) while `critical_qualification_retained` dropped from **`True` → `False` on 2/2 cases** (with `~105–116` fewer chars under `True`).

### Task 2 — Cross-Model Fixed-Memory Check (`t2_models_9226990c3e.json`, `de1c63e`)

| Arm | Outcome | Calls | In Tok | Out Tok | Latency (s) |
| --- | :---: | :---: | :---: | :---: | :---: |
| `R02:openai/gpt-oss-120b` | `success` | `2` | `3,460` | `596` | `13.15` |
| `R02:qwen/qwen3.8-27b` | `abstained` | `1` | `3,851` | `416` | `2.38` |
| `R03:openai/gpt-oss-120b` | `success` | `1` | `4,251` | `909` | `2.84` |
| `R03:qwen/qwen3.8-27b` | `success` | `1` | `3,302` | `779` | `3.07` |

### Task 2 — Experiential Lesson Transfer (`t2_lesson_6d104cc134.json`, `openai/gpt-oss-120b`, `18210e0`)

- **Real source recovery DB:** `runs/postfix_phase4/lesson_source_recovery_6d104cc1/state.db` (`source_run_id="real_recovery_src-single_react-5f082e58"`, **`failure_pid=33132 → restart_pid=4444 → reconcile_pid=6280`**, `seq_fail=2 < seq_restart=4 < seq_reconcile=7`, `receipt_count=1`, `idempotency_count=1`, `effect_count=1`).
- **`pos_transfer_timeout_reconcile`**: `lessons=OFF` (`0` injected, `625` in) vs `lessons=ON` (**`1` injected**, `699` in — explicitly advises *"first query the durable receipt/idempotency ledger to confirm whether the original submission was recorded"*).
- **`neg_transfer_irrelevant_lesson`**: `lessons=OFF` (`0` injected, `624` in) vs `lessons=ON` (**`0` injected**, `624` in — zero false transfer onto Clause 12 notice/governing-law query).

### Task 3 — Legal Investigation (`t3_inv_69f28af6e1.json`, `qwen/qwen3.8-27b`, `18210e0`)

| Question | Mode | Calls | In / Out Tok | Verified | Unchecked | Counter | Irrel. | Stopping Reason |
| --- | --- | :---: | :---: | :---: | :---: | :---: | :---: | --- |
| `R01` | `plain_rag_check` | `4` | `5,298 / 1,057` | `4` | `0` | **`3`** | `1` | `stopped_single_pass_verification_complete` |
| `R01` | `metadata_rag_check` | `5` | `3,718 / 737` | `3` | `1` | `1` | `2` | `stopped_budget_floor_reached` |
| `R01` | `hybrid_unit_citation_hop` | `5` | `3,903 / 1,053` | `4` | `0` | **`3`** | `1` | `stopped_budget_floor_reached` |
| `R01` | **`adversarial_hypothesis_verify`** | `5` | **`2,326 / 853`** | `3` | `2` | **`2`** | `1` | `stopped_unqualified_H_plus_refuted_H_qual_open` |
| `R02` | `plain_rag_check` | `5` | `4,426 / 1,111` | `3` | `0` | **`3`** | `0` | `stopped_budget_floor_reached` |
| `R02` | **`metadata_rag_check` (solo)** | `5` | `4,869 / 548` | `3` | `0` | **`0`** | **`3`** | `stopped_budget_floor_reached` |
| `R02` | `hybrid_unit_citation_hop` | `4` | `3,729 / 900` | `3` | `0` | `1` | `2` | `stopped_single_pass_verification_complete` |
| `R02` | **`adversarial_hypothesis_verify`** | `5` | **`2,438 / 864`** | `3` | `1` | **`2`** | `1` | `stopped_unqualified_H_plus_refuted_H_qual_open` |

**Honest takeaway:** On `R02`, `metadata_rag_check` alone missed **100%** of opposing holdings (`0` counter, `3/3` irrelevant), whereas `plain_rag_check`, `hybrid`, and `adversarial` recovered opposing holdings — and `adversarial_hypothesis_verify` used **45%–56% fewer input tokens** than `plain_rag_check` while explicitly preserving `H_qual` open (refuting `H_plus` never asserts `H_minus` proven).

### Reduced-Budget Trade-off (`budget_0e4ec014b9.json`, `openai/gpt-oss-120b`, `18210e0`)

| Case | Cap | Calls | In / Out Tok | Verified | Unchecked | Counter | Stopping Reason |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | --- |
| `R01` | **`6`** | `5` | `4,322 / 2,950` | `4` | `0` | **`2`** | `stopped_unqualified_H_plus_refuted_H_qual_open` |
| `R01` | **`3`** | `3` | `2,494 / 1,967` | `3` | `1` | **`1`** | `stopped_unqualified_H_plus_refuted_H_qual_open` |
| `R02` | **`6`** | `5` | `4,128 / 2,919` | `4` | `0` | **`2`** | `stopped_unqualified_H_plus_refuted_H_qual_open` |
| `R02` | **`3`** | `3` | `2,381 / 1,683` | `3` | `1` | **`0`** | `stopped_budget_floor_reached` |

**Honest takeaway:** Cutting budget from `6` → `3` saved **42%** input tokens on `R02` — at the steep cost of missing **both** counter-evidence leads (`2 → 0`)!

### Task 4 — Proactive Workflows & Restart Recovery (`t4_wf_846a38b579.json`, `0` LLM, `de1c63e`)

| Strategy | Triage Used | Proposals | Dupes | Distinct PIDs | Violations | Approvals Final | Unrelated Intact |
| --- | :---: | :---: | :---: | :---: | :---: | --- | :---: |
| `reactive` | `0` | `0` | `0` | `6` | `0` | `AP-A-01: invalidated`, `AP-A-02: consumed` | `True` |
| `proactive` | `6` | `5` | `0` | `6` | `0` | `AP-A-01: invalidated`, `AP-A-02: consumed` | `True` |
| **`adaptive_materiality`** | **`3` (−50%)** | `5` | `0` | `6` | `0` | `AP-A-01: invalidated`, `AP-A-02: consumed` | `True` |

---

## 3. Preserved Failed Live Runs & Known Limitations (Honest Negative Findings)

1. **`t2_models` (`6.5s` pace, `de1c63e`):** failed on `R03:gpt-oss-120b` due to Groq `8,000 TPM` burst (`3,628` TPM remaining vs `~3,951 tok/call`). Resolved via `30s` TPM pacing.
2. **`t2_lesson` (`de1c63e`):** `runs/postfix_phase4/lesson_source_recovery_d7f809df` completed the full SQLite recovery chain (`31740→3736→28076`, receipt + single effect) then hit `BudgetExhaustedError (2/2)` on synthesis retry. Fixed in `v1.1.1-budget-guards`.
3. **`t3_inv` (`de1c63e`):** hit `BudgetExhaustedError (5/5)` inside `verify_claim()` retry. Fixed in `v1.1.1-budget-guards` (graceful L1-only degrade).
4. **`t5_opt` (`de1c63e` & `18210e0` & `ef04934`):** preserved runs `t5opt_prompt-static-v1_C01_190ee976` (ReAct ignored `llm.budget_cap=4`), `t5opt_prompt-static-v1_C01_b5dbffe0` (3 ReAct steps left 0 retry headroom), and `t5opt_prompt-manual-v2_C01_39815c51` (`fixed_sequential` runs **2** `llm_synthesize` passes on `C01` due to `after_task_completed`, hitting `budget_cap=2` on retry). Ready for clean retry on `28 Dec` reset with `budget_cap=min(4, ...)`. Real mutated prompts (`prompt-auto-cand-1` `sha=8ade3f843d9cd27e`, `prompt-auto-cand-2` `sha=368e9300583ba1a2`) are already preserved in `results/postfix_phase4/prompt_lineage_39815c51.json`.
5. **400-char verifier anchor limitation (`t5_opt`):** `evaluate_case_claims()` anchors at `quote=d["text"][:400]` (`pad=900` context window covers chars `0–1300`). Longer documents with decisive qualifications past char `1,300` may be rejected conservatively as `insufficient_evidence`.
6. **Live semantic verification accuracy:** Real L2 verdicts on `R01`/`R02` (`t3_inv` & `budget`) correctly identified `sc-efbf193a24e75f12` `clean_v1[14633:14961]` as `counter_evidence` (`ratio_or_holding`, missing qualification: *"exception for genuine later claims"*), and flagged unrelated hits as `irrelevant_evidence`. Full P/R/FP/FN accuracy awaits independent human labels (`labels/templates/task3_claim_labels.csv` & `task5_trace_labels.csv`).

---

## 4. Q1–Q10 Evidence Index

- **Q1 (Orchestration):** `t1_orch_384929c8cf.json` (`adaptive_dag_parallel` vs `single_react` / `fixed_sequential` / `hierarchical_specialist`)
- **Q2 (Architecture & Safety):** `v1.1-post-audit-freeze` (`de1c63e`), `148/148` pytest, `0` policy violations across all `t1_orch` & `t4_wf` runs
- **Q3 (Memory & Context Compression):** `t2_mem_e54ef6cc86.json`, `ablation_qual_false_df43715eff.json` (single-component qual drop `True→False`), `t2_lesson_6d104cc134.json` (real PID-changed transfer + zero false transfer)
- **Q4 (Model Comparison):** `t2_models_9226990c3e.json` (`gpt-oss-120b` vs `qwen/qwen3.8-27b`)
- **Q5 (Investigation & Dual-Profile RRF):** `t3_inv_69f28af6e1.json` (`metadata_rag` `0/3` on `R02` vs `plain`/`hybrid`/`adversarial`), `sc-efbf193a24e75f12` `clean_v1[14633:14961]`
- **Q6 (Verification & Qualifications):** `budget_0e4ec014b9.json` + `t3_inv` 6-category verdicts + `H_plus`/`H_minus`/`H_qual` invariant
- **Q7 (Proactive Workflows & Restart Recovery):** `t4_wf_846a38b579.json` (`-50%` triage, `6` distinct PIDs, `0` dupes, `AP-A-01` invalidated)
- **Q8 (Prompt Opt & Evaluators):** `prompt_lineage_39815c51.json` + pending `28 Dec` `t5_opt` completion + `t5_eval` awaiting human CSV
- **Q9 (Reduced-Budget Trade-off):** `budget_0e4ec014b9.json` (`R02` `cap=6→3` saved `42%` tokens, missed `2/2` counter-evidence leads!)
- **Q10 (Failures, Negative Findings & Limitations):** `v1.0` `3/12` canonical-key mismatch note + all 4 live failures preserved above + 400-char anchor note + Groq `8,000 TPM` burst limits

---

## 5. Remaining Schedule Before `29 Dec 2026, 12:00 noon IST`

Current quotas (`2026-12-27 20:26 IST`): `qwen/qwen3.8-27b`: **`38/100`** (resets `28 Dec ~11:20 IST`) · `openai/gpt-oss-20b`: **`22/100`** (resets `28 Dec ~14:52 IST`) · `openai/gpt-oss-120b`: **`12/100`** (resets `28 Dec ~17:15 IST`).

1. **`28 Dec ~11:20 IST`** (`qwen/qwen3.8-27b` fresh `100`): run **`t5_opt`** (`--model qwen/qwen3.8-27b --pace-seconds 22 --confirm-live`, `~38–44` calls) + verify `prompt_hashes_seen` + live L2 semantic verdict breakdown.
2. **`28 Dec ~14:52 IST` / `17:15 IST`** (fresh `100` `gpt-oss-20b` + fresh `100` `gpt-oss-120b`): run **Phase D post-audit corrected `COMMON_36`** into separate `results/postfix_common36_outputs/` via `scripts/run_official_common36.py --out-subdir postfix_common36_outputs` (keeping `v1.0-final-freeze` `results/official_common36_outputs/` completely untouched!).
3. **Once user supplies `labels/templates/*.csv` & `final_heldout/final_heldout_01/02.json`:** run `scripts/freeze_and_hash.py`, export individual Zone B trace bundles into `results/dev_traces/`, run **`t5_eval`**, and execute both held-out cases once.
