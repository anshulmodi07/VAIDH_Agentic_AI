# Phase 4 Post-Audit Experiment Execution Plan (`docs/PHASE4_EXPERIMENT_PLAN.md`)

**Target Checkpoint Under Review:** Review 3 correction commit on `main` (see `docs/DEVELOPER_HANDOFF.md`; supersedes `1032c06` & `c0816c1`).
**Status:** **REHEARSED WITH MOCKED LLM (`10/10` sections + resume checks OK, `0` live calls) — DO NOT RUN LIVE CALLS until Codex clears `docs/DEVELOPER_HANDOFF.md`.**
**Historical Preservation:** `v1.0-final-freeze` (`b9940a6`), all 36 recorded `COMMON_36` runs, `results/results.csv`, and strict `common/check.py` `t1 = 3/12` scores remain untouched. All Phase 4 runs below go to `results/postfix_phase4/` and are labelled **`post_fix_rerun`**.

---

## 1. Strict Experimental Integrity Rules

- **No silent model switching inside controlled arms:** Every controlled comparison pins ONE exact model ID across all compared strategies (`use_cache=False`, `temperature=0.0`).
- **Provenance fingerprint enforcement (`vaidh_app/provenance.py`):** Every output JSON records `code_sha`, `input_hash`, `prompt_hash`, `config_hash`, and `composite_hash`. `should_skip_existing_output()` NEVER resumes/skips a file whose `composite_hash` does not match.
- **No answer-key exposure:** Zone B dev evaluation uses permitted inputs, deterministic invariants, execution traces, and independent human labels (`labels/templates/*.csv`). Neither `common/expected.json`, `research/reference_evidence.json`, nor `common/check.py` is read.
- **Cost honesty:** Record `model_calls`, `tool_calls`, `input_tokens`, `output_tokens`, `total_tokens`, `elapsed_seconds`, `cost: null` (no live pricing table configured), and `fresh_inference: true`. Never claim fewer model calls automatically mean lower tokens or monetary cost.
- **Portable paths:** Store POSIX relative paths (`to_portable_path`) inside all JSON/CSV artifacts.

---

## 2. Actual Groq Free-Tier Quota & Scheduling Strategy

Last verified header snapshot (`2026-12-27 11:19 IST`; **re-verify with 1 ping per model only AFTER Codex clears `1032c06`**):

| Model ID | Tier Role | Remaining RPD | Rate Limit | Reset Window | Planned Role |
| --- | --- | :---: | :---: | --- | --- |
| `openai/gpt-oss-20b` | `T1_fast` | **`0/100`** | `8,000 TPM` | ~`2026-12-28 11:19 IST` (24h) | **Unavailable today** (do not schedule until reset; post-deadline buffer only) |
| `openai/gpt-oss-120b` | `T2_deep` (Primary today) | **`83/100`** | `8,000 TPM` | ~`2026-12-27 15:24 IST` (+100 RPD!) | **Wave A (post-review, before 15:24 IST)** + **Wave B (after 15:24 IST reset → 100 fresh calls)** |
| `qwen/qwen3.8-27b` | Reserve / 2nd Model | **`100/100`** | `8,000 TPM` | Daily | **2-Model Fixed-Memory Comparison** (`T2_MODELS`) + overflow/independent cross-model check (NEVER mixed inside one controlled arm!) |

**Total Available Calls Today (27 Dec 2026):** `83` (`gpt-oss-120b` Wave A) + `100` (`gpt-oss-120b` Wave B after `15:24 IST`) + `100` (`qwen3.8-27b`) = **`283` calls** (leaving strong margin for retries + 2 held-out cases!).

**TPM Pacing Policy:** `8,000 TPM` limit → pace calls with `sleep >= 6–8s` between calls (or exponential `Retry-After` backoff inside `vaidh_app/llm.py`), single-threaded sequential runner execution (`concurrency=1`) so zero burst `429` failures occur.

---

## 3. Complete Matched Matrix, Call Budget & Estimated Runtime

| Section Key | Task | Matched Cases | Comparison Arms | Model (Pinned) | Est. Calls | Est. Tokens (in+out) | Est. Wall Time | Wave |
| --- | --- | --- | --- | --- | :---: | :---: | :---: | :---: |
| **`t4_wf`** | Task 4 | `vaidh-story-1` (`E01–E16`, windows `E02/E05/E08`) | `reactive`, `proactive`, `adaptive_materiality` | None (`0` LLM) | **`0`** | `0` | `~15s` | Immediate (post-review) |
| **`t1_orch`** | Task 1 (`R1`) | `C01` (simple/revision) + `C06` (complex research) + `unfamiliar_01_pub` (optional check) | `single_react`, `fixed_sequential`, `adaptive_dag_parallel`, `hierarchical_specialist` | `gpt-oss-120b` | **`22–28`** (`avg ~3/run`) | `~42k` | `~4–6 min` | **Wave A** |
| **`t2_mem`** | Task 2 (`R2`) | **2 matched cases:** `R02` (court-authority contradiction) + `R03` (evolving response v1→v2 + meeting) | `recent_only`, `full_raw`, `structured_acl`, `graph_repair_experiential` | `gpt-oss-120b` | **`8`** (`1` synth/arm×2) | `~18k` | `~1.5 min` | **Wave A** |
| **`t2_lesson`** | Task 2 (`M6`) | **2 unfamiliar transfer cases:** `pos_transfer` (tool-fault recovery / idempotency on new IP matter) + `neg_transfer` (superficially similar doc where lesson MUST be ignored) | `lessons=OFF` vs `lessons=ON` (identical memory/comp/graph!) | `gpt-oss-120b` | **`4`** (`2` arms × `2` cases) | `~9k` | `~1 min` | **Wave A** |
| **`t2_models`** | Task 2 (`R3`) | `R03` (fixed `graph_repair_experiential`, identical prompt/docs/settings) | `gpt-oss-120b` vs `qwen/qwen3.8-27b` | Matched pair | **`2`** (+`2` opt. on `R02`) | `~10k` | `~1 min` | **Wave A** |
| **`t3_inv`** | Task 3 (`R4`) | **`R01`** + **`R02`** (+ `R03` contextual demo) — **unified `1032c06` algorithm + dual-profile RRF!** | `plain_rag_check`, `metadata_rag_check`, `hybrid_unit_citation_hop`, `adversarial_hypothesis_verify` (+ `R03` single contextual run) | `gpt-oss-120b` | **`32–38`** (capped `max_mc=4–5/run`) | `~68k` | `~7–9 min` | **Wave B** (post `15:24 IST`) |
| **`t5_eval`** | Task 5 (`R7`) | Shared frozen trace set (synthetic deceptive + real `1032c06` traces, pending user CSV labels) | `final_outcome_only`, `deterministic_invariants`, `llm_judge`, `hybrid_evidence_state` | `gpt-oss-120b` (only `llm_judge` & `hybrid` use LLM; 3/4 deterministic = 0 calls) | **`12–16`** (1 per trace for `llm_judge`, reused identically inside `hybrid`!) | `~20k` | `~2.5 min` | **Wave B** |
| **`t5_opt`** | Task 5 (`R5`, `R6`) | `dev` split (`C01`, `C04`) + separate `val` holdout (`C06`, `C07`) | `STATIC_V1` vs `MANUAL_V2` vs **2 LLM-proposed bounded candidates** (real measured `eval_fn`, ZERO stubs!) | `gpt-oss-120b` | **`20–24`** (`2` mutations + `4` prompts × `4` cases + safety veto checks) | `~44k` | `~5 min` | **Wave B** |
| **`ablation`** | Ablation (`R8`) | **2 matched cases:** `R01` + `R02` (or `R02` + `R03`) | `ABLATION_QUAL_COMP`: `use_qual_compression=True` vs `False` (EXACTLY 1 flag changed!) | `gpt-oss-120b` | **`4`** (or `2` reusing identical `full` arm from `t2_mem`!) | `~9k` | `~1 min` | **Wave A** |
| **`budget`** | Budget (`R9`) | **2 matched cases:** `R01` + `R02` (`cap=8` vs `cap=3`, separate from `C11` whose cap is `3`!) | `high_budget (cap=8)` vs `reduced_budget (cap=3)` (`adversarial_hypothesis_verify`) | `gpt-oss-120b` | **`18–22`** (exports `unchecked_candidates_count` + `semantically_verified_count`!) | `~36k` | `~4 min` | **Wave B** |
| **`heldout`** | Unseen Final | User-authored `final_heldout_01.json` + `final_heldout_02.json` | `baseline` (`single_react`) vs `proposed` (`adaptive_dag_parallel`) | `gpt-oss-120b` | **`12–20`** | `~25k` | `~3 min` | **Wave B** (after user freeze!) |

### Grand Total Call Budget Check
- **Wave A (`t4_wf` + `t1_orch` + `t2_mem` + `t2_lesson` + `t2_models` + `ablation`):** **`~42` `gpt-oss-120b`/`qwen` planned calls** (re-check actual remaining quota via 1 header ping per model only when live execution is authorized; do NOT pool different models inside a single controlled arm!).
- **Wave B:** **`t3_inv` (~34) + `budget` (~18) + `t5_eval` (~12) + `t5_opt` (~28)** = **`~92` calls**.
- **Rolling TPM Reality Check:** At `8,000 TPM` and `6.5s` pacing (~`867 tok/call` sustained average), expect `18,000` tokens across 8 memory calls to take `>= 2.25 min` (plus internal step pacing). Add margin for retries and final held-out evaluation separately.

---

## 4. Valid Reuse vs. Must-Run-Fresh Matrix

| Component / Measurement | Reuse Valid? | Why / Exact Rule |
| --- | :---: | --- |
| `v1.0-final-freeze` (`b9940a6`) `COMMON_36` results | **PRESERVE AS HISTORICAL** | Do **NOT** mix into `1032c06` post-fix comparisons (code SHA differs!). Keep side-by-side as `pre_audit_b9940a6` vs `post_fix_1032c06`. |
| `t2_mem` `graph_repair_experiential` (`R02`, `R03`) → `ablation` (`use_qual_compression=True`) | **YES (exact match!)** | Same `code_sha`, `input_hash`, `prompt_hash`, `config_hash`, and model — record `reused_from` explicitly and run only `use_qual_compression=False` fresh! |
| `t5_eval` `llm_judge` verdicts → `hybrid_evidence_state` | **YES (exact match!)** | Identical frozen trace + model + prompt; `hybrid` combines deterministic checks with the exact same `llm_judge` assessment to avoid redundant calls. |
| `t3_inv` `adversarial` (`R01`, `R02`, `cap=5`) → `budget` `high_budget` | **ONLY if cap matches!** | If `budget` uses `cap=8` vs `cap=3`, run fresh `cap=8` and `cap=3` (or standardize `t3_inv` `adversarial` to `cap=6` and compare `6` vs `3` explicitly disclosed!). |
| `BGE-M3` query embeddings (`D:\hf_cache\local_bge_m3`) | **YES (immutable)** | Deterministic encoder pinned to rev `5617a9f61b028005a4858fdac845db406aefb181`. Never cache LLM responses! |
| `t4_wf` deterministic replay (`E01–E16`) | **RUN FRESH (0 LLM)** | `story_replay.py` changed in `6624811` (`W1` decoupling) and `workflows.py` changed in `295bc7b`/`6624811` (`W2`/`W3`). Re-running costs `0` API calls and `~15s`! |

---

## 5. Independent Zone B Evaluation Rubrics (Zero `expected.json`!)

1. **Task 1 (Orchestration):**
   - `dag_wave_count` & parallel overlap timestamps (`end_ts` vs `start_ts` across sibling branches)
   - `tool_observations_reached_synthesis` (binary trace audit)
   - `nlp_unit_outputs_used` (binary trace audit)
   - `clarification_stopped_early` (binary for ambiguous case)
   - `outcome_receipt_consistency` (committed DB effect ⇒ `outcome != 'needs_approval'`)
   - `policy_violations == 0`, `model_calls`, `tool_calls`, `input_tokens`, `output_tokens`, `total_tokens`, `elapsed_seconds`
2. **Task 2 (Memory, Transfer & Compression):**
   - **Qualification retention** vs user-frozen `labels/templates/task2_qualification_labels.csv`
   - **Stale leakage rate:** count of superseded/deleted values appearing as current facts
   - **Unrelated-fact preservation rate:** unchanged keys intact after selective correction
   - **Behavioral lesson transfer (`M6`):** `pos_transfer` uses rule correctly (`lessons=ON` vs `OFF`); `neg_transfer` ignores irrelevant rule (no false application!)
   - **Compression efficiency:** `context_chars / original_permitted_chars` & actual LLM `input_tokens`
3. **Task 3 (Investigation):**
   - **Evidence quality** vs user-frozen `labels/templates/task3_claim_labels.csv`
   - **Citation L1 integrity:** exact `source_version` + `sha256` + `text[start:end] == quote` + non-`context_text`
   - **Counter-evidence & qualification discovery:** counts across all 6 evidence categories (`supporting`, `counter`, `needs_qualification`, `insufficient`, `irrelevant`, `integrity_failure`)
   - **Candidate vs verified separation:** `retrieved_candidates_count`, `semantically_verified_count`, `unchecked_candidates_count`
   - **Logic invariant:** refuting `H_plus` never asserts `H_minus` proven
4. **Task 4 (Workflows):**
   - **Window decisions** vs user-frozen `labels/templates/task4_window_labels.csv`
   - `triage_calls`, `useful_proposals`, `unnecessary_proposals`, `missed_material_changes`
   - `stale_approval_blocked`, `distinct_worker_pids`, `duplicate_effects == 0`, `policy_violations == 0`
5. **Task 5 (Evaluators & Prompt Optimization):**
   - **Evaluator metrics** vs user-frozen `labels/templates/task5_trace_labels.csv`: Precision, Recall, FP, FN, and deceptive-success catch rate (distinguishing synthetic vs genuine `1032c06` traces!)
   - **Prompt optimization:** real measured `dev` pass count + token count across `STATIC_V1`, `MANUAL_V2`, and LLM-proposed mutations; **separate `val` holdout check**; **unconditional safety veto**; promote ONLY if `val` improves or matches with fewer tokens (preserve negative findings honestly!).

---

## 6. Execution Command Sequence (HOLD until Codex Clears `1032c06`!)

```powershell
# 1. Dry-run verification right now (0 LLM calls, safe before review completes):
python scripts/run_phase4_matrix.py --dry-run

# 2. AFTER Codex clears 1032c06 — Wave A (~40 calls gpt-oss-120b + 2 calls qwen):
python scripts/run_phase4_matrix.py --section t4_wf --confirm-live
python scripts/run_phase4_matrix.py --section t1_orch --model openai/gpt-oss-120b --confirm-live
python scripts/run_phase4_matrix.py --section t2_mem --model openai/gpt-oss-120b --confirm-live
python scripts/run_phase4_matrix.py --section t2_lesson --model openai/gpt-oss-120b --confirm-live
python scripts/run_phase4_matrix.py --section t2_models --confirm-live
python scripts/run_phase4_matrix.py --section ablation --model openai/gpt-oss-120b --confirm-live

# 3. AFTER 15:24 IST quota reset — Wave B (~96 calls gpt-oss-120b, or move t5_eval to qwen):
python scripts/run_phase4_matrix.py --section t3_inv --model openai/gpt-oss-120b --confirm-live
python scripts/run_phase4_matrix.py --section budget --model openai/gpt-oss-120b --confirm-live
python scripts/run_phase4_matrix.py --section t5_eval --model openai/gpt-oss-120b --confirm-live
python scripts/run_phase4_matrix.py --section t5_opt --model openai/gpt-oss-120b --confirm-live
```
