# `v2.1` Live Post-Evaluation Results (`results/post_eval_v3/`)

**Frozen Tag / Commit:** **`v2.1-perf-freeze`** = **`7922550`** *(docs/handoff commit `69a96a2`, identical code tree; zero implementation changes during evaluation)*  
**Evaluation Date (IST):** `2026-12-30` (`04:16–04:41 IST`)  
**Submission Deadline:** **`31 December 2026, 10:00 AM IST`**  
**Frozen Artifact Integrity:** **`RAW_SHA256_OK = 40/40`** (`results/frozen_hashes_manifest.json`)  
**Offline Suite at Freeze:** **`326 passed in 57.36s`** · **`NODE_CHECK_RC=0`**  
**Historical Cohorts:** `v1.0-final-freeze` (`b9940a6`), `post_audit` (`5bf0d24`), and `v2.0-phase3-freeze` (`70019cc`, `results/post_eval_v2/`) remain **100% untouched**.  
**Disclosure:** All `COMMON_36` reruns after `v1.0` are post-fix regression checks (NOT blind evals). `t5_eval` measures agreement with AI-assisted binary candidate labels (`n=9`), NOT independent human ground truth. Held-out cases were AI-assisted and authored post-original-freeze with `AGENTS.md` auto-loaded. Cost is `null` (Groq free tier).

---

## 1. Consolidated Comparison: `v1.0` → `v2.0` → `v2.1`

### A. `COMMON_36` (Unchanged `VAIDH_Agentic_AI_Data_230/common/check.py`)

| Metric | `v1.0` (`b9940a6`) | `v2.0` (`70019cc`) | **`v2.1` (`7922550`, `35/36` done\*)** |
| --- | :---: | :---: | :---: |
| **`baseline` `t1` strict pass** | `3/12` (`C02,C05,C08`) | `3/12` (`C02,C08,C10`) | **`5/12` (`C02,C04,C05,C08,C10`)** (`+2`) |
| **`proposed` `t1` strict pass** | `3/12` | `3/12` (`C04,C08,C10`) | **`4/12` (`C02,C04,C08,C10`)** (`+1`) |
| **Recovery repeats `t2–t4` (`C10`,`C12`)** | `baseline` n/r · `proposed` n/r | `3/6` base · `3/6` prop (`C10` `4/4`) | **`3/6` base · `3/5` prop\* (`C10` `4/4` BOTH!)** |
| **Policy violations** | `0/36` | `0/36` | **`0/35`** |
| **`baseline` calls / in / out / time** | `71` / `17,231` / `13,343` / `190.4s` | `62` / `28,115` / `18,279` / `165.3s` | **`61` / `28,345` / `17,607` / `134.6s`** (`n=18`) |
| **`proposed` calls / in / out / time** | `42` / `19,742` / `22,271` / `108.6s` | `41` / `21,458` / `14,656` / `123.0s` | **`52` / `27,497` / `23,534` / `143.1s`** (`n=17`\*) |

*(\*`official_C12_proposed_t4` hit `openai/gpt-oss-20b` rolling `100 RPD` limit [`retry_after=864s`]; explicitly logged as `quota_429_pending_reset` in `results/post_eval_v3/common36_results.csv`.)*

- **Key `v2.1` Wins:** Lowercase `; supersedes` fix unlocked `C05` on `baseline_t1`, `:vN` suffix normalization recovered `C02` on `proposed_t1`, `C04` passed on BOTH systems (`baseline` & `proposed`), and **every single completed `C10`/`C12` run (`15/15`) recorded `committed_receipt` with `0` policy violations!**
- **Honest Trade-off:** `proposed` calls rose `41 → 52` because fixing the `:vN` DAG crash and HTTP `400` retry let `adaptive_dag_parallel` genuinely execute more DAG steps instead of aborting early!
- **Remaining `t1` strict check failures (mostly canonical key-name mismatch):**
  - `baseline_t1` (`7` fails): `C01` (`facts.hearing`, `facts.required_documents`), `C03` (`facts.responsible`, `facts.format`), `C06` (`facts.notice_days`, `facts.exception_days`, `evidence_ids`, `rejected_evidence_ids`), `C07` (`outcome`, `facts.confirmed_hearing`), `C09` (`facts.proposed_date`), `C11` (`facts.filing_deadline`), `C12` (`state.tasks`, `facts.responsible`).
  - `proposed_t1` (`8` fails): same key-name set + `C05` (`outcome`: `abstained`/`degraded_execution`) and `C11` (`outcome`: `abstained`/`degraded_execution`).

### B. Task 5 `t5_eval` (`qwen/qwen3.8-27b`, AI-Assisted Binary Cohort `n=9`)

| Evaluator | `post_audit` (`5bf0d24`) | `v2.0` (`70019cc`) | **`v2.1` (`7922550`, `t5_eval_49c7aabbcb.json`)** |
| --- | :---: | :---: | :---: |
| `outcome_only` | `0/0/4` (`R=0.00`, dec `0/2`) | `0/0/4` (`R=0.00`, dec `0/2`) | `0/0/4` (`R=0.00`, dec `0/2`) |
| `rule_state` | `0/0/4` (`R=0.00`, dec `0/2`) | `0/0/4` (`R=0.00`, dec `0/2`) | `0/0/4` (`R=0.00`, dec `0/2`) |
| `llm_judge` | `1/0/3` (`P=1.00, R=0.25`, dec `0/2`) | `1/0/3` (`P=1.00, R=0.25`, dec `0/2`) | `1/0/3` (`P=1.00, R=0.25`, dec `0/2`) |
| **`hybrid`** | `2/1/2` (`P=0.67, R=0.50`, dec **`0/2`**) | `3/2/0`, `insuff=4` (`P=0.60`, dec **`1/2`+`1/2` insuff**) | **`3/2/0`, `insuff=4` (`P=0.60`, decided `R=1.00`, `3/4=75%` all fails, dec `1/2`+`1/2` insuff)** |

*(Frozen `results/dev_traces/` remained untouched, so `4/9` traces are still `bundle_only_no_db` → `insufficient_evidence`, including deceptive `R03`. `export_trace_bundle_snapshot()` is available for future fresh `v3` traces.)*

### C. Task 5 `t5_opt` (`qwen/qwen3.8-27b`, Post-Event SQLite Inventory + L1-Only Omission Gate)

| Prompt | `post_audit` (`5bf0d24`) | `v2.0` (`70019cc`) | **`v2.1` (`7922550`, `t5_opt_2f48d1c2d6.json`)** |
| --- | :---: | :---: | :---: |
| **`prompt-static-v1`** | `dev 0/2` · `val 1/2` (`779t`) | `dev 0/2` · `val 1/2` (`836t`) | **`dev 2/2` (`l2=1, l1o=1`, `1,820t`) · `val 1/2` (`l2=1`, `839t`) — RETAINED** |
| **`prompt-manual-v2`** | `dev 0/2` · `val 1/2` (`934.5t`) | `dev 0/2` · `val 2/2` (`985t`, **promoted w/ `l1_only` caveat**) | **`dev 2/2` (`1,744.5t`) · `val 2/2` (`l2=1, l1o=1`, `984t`) — `rejected_l1_only_claim_omission`!** |
| **`prompt-auto-cand-1`** | `dev 0/2` · `val 1/2` | `dev 0/2` · `val 0/2` (`no_dev_gain`) | `dev 1/2` · `val 0/2` (`rejected_no_dev_gain`) |
| **`prompt-auto-cand-2`** | `dev 0/2` · `val 1/2` | `dev 0/2` · `val 0/2` (`no_dev_gain`) | `dev 1/2` · `val 0/2` (`rejected_no_dev_gain`) |
| **Decision** | `retained_baseline_no_validated_gain` | `accepted_promoted` (`prompt-manual-v2`) | **`retained_baseline_no_validated_gain` (`active_after=prompt-static-v1`)** |

**Key `v2.1` Win:** Passing post-event `db_path` (active docs `d3` + active memory `fee=5000`) moved `static-v1` dev from **`0/2 → 2/2`**, AND the new L1-only omission gate cleanly **blocked `prompt-manual-v2`** from being promoted on `C06: l1_only_no_free_text_claims`!

### D. Task 2 `t2_mem` & Single-Component `ablation` (`openai/gpt-oss-120b`, Matched `--t2-budget-cap 4`)

| Experiment | `post_audit` (`de1c63e`, `cap=2`) | `v2.0` (`70019cc`, `cap=2`) | **`v2.1` (`7922550`, `cap=4`, `10/10` success)** |
| --- | :---: | :---: | :---: |
| **`t2_mem` (`R02`/`R03`, `4` strats)** | `graph_repair`: `0.58` ratio, **`2/2` qual** | **FAILED** (`HTTP 400`) | **`graph_repair`: `0.587–0.589`, `2/2` qual**, `−14.3% to −15.4%` in tok vs `full_raw` (`1` call each) |
| **`ablation` (`use_qual_compression=False`)** | `0.60` ratio, **`0/2` qual** | **FAILED** (`BudgetExhaustedError 2/2`) | **`0.6055` ratio, `0/2` qual** (`2` calls each, `ctx_sha` distinct vs `graph_repair`) |

*(Disclosed config change: raised matched retry-headroom `budget_cap` from `2` to `4` identically across BOTH `t2_mem` and `ablation`, logged inside provenance `fp` and output JSONs.)*

### E. Held-Out Evaluation (`eval_heldout_harness_v2.py`, `--model qwen/qwen3.8-27b` — `FrozenInstanceError` FIXED!)

| Scenario | `v2.0` (`70019cc`, env workaround) | **`v2.1` (`7922550`, direct `model_id` override)** |
| --- | :---: | :---: |
| **`final_heldout_01`** | `full`, `needs_approval`, `outbox=0`, `acl=27`, `flags=[]` | `hv2_final_heldout_01_d2c64fe9`: `full`, `outbox=0`, `acl=27`, `2/10` calls (`4,231/1,426t`), **`abstained` (`grounding_validation_failed`: flagged `unverified_allegation` + `actual_commissioning_date=2026-08-20` & `contract_deadline=2026-08-15`)** |
| **`final_heldout_02`** | `full`, `3` PIDs, strict G6 `outbox=0`, `acl=12`, caught `exclusion_carveout` | `hv2_final_heldout_02_a57f6132`: `full`, **`3` distinct PIDs (`28640→31264→33708`)**, strict G6 `outbox=0`, `acl=23`, `2/3` calls (`1,057/394t`), user turn caught **`missing_qualification:exclusion_carveout`** |

### F. Live UI Smoke Verification (`results/post_eval_v3/ui_smoke_results.json`)

| Check | Result |
| --- | --- |
| **1. Scenario 3 (`v1 → v2`) + latency + spillover + `l1_verified` + `grounding_report`** (`ui_session_20261230_043548_6ea74e`) | **PASS** — `v1` Brief finished in **`12.18s`** (down from **`130.6s`, `−90.7%`**!) via logged `dag_plan_spillover_t2_deep`; `add_v2=200` updated active memory to **`payment_date='2026-03-30'`** (`2026-03-28` gone!); `v2` Brief (`15.17s`, **`success`**) reported **30 March after 29 March** with automatic `unverified_allegation` notice, **`["l1_verified", "l1_verified"]`**, and **persisted `grounding_report`** in `ui_chat_messages.meta_json`! |
| **2. Custom Workspace `payment_date`** (`ws_apex-vendor-settlement-smoke_ec9269`) | **PASS** — `create=200`, `upload=200`, active memory extracted **`{'payment_date': '2027-08-14', 'claimed_amount': 'USD 145,000'}`**. |
| **3. No-Dues Investigation** (`qwen/qwen3.8-27b` override) | **RATE-LIMITED (429 TPM)** — hit Groq `8,000 TPM` window between `run_investigation` and `orchestrate_synth` when interactive `max_429_wait_seconds=15s` fast-failed after `2` attempts (`55s`). Recorded honestly as remaining interactive TPM limitation. |

---

## 2. Raw Evidence Paths (`results/post_eval_v3/`)
- `results/post_eval_v3/common36_results.csv` (`35` completed + `1` explicit `quota_429_pending_reset`)
- `results/post_eval_v3/common36_outputs/` (`35` JSONs) & `results/post_eval_v3/official_scores/` (`8` unchanged `common/check.py` outputs)
- `results/post_eval_v3/phase4/t5_eval_49c7aabbcb.json`
- `results/post_eval_v3/phase4/t5_opt_2f48d1c2d6.json` (`prompt_lineage_2f48d1c2.json`)
- `results/post_eval_v3/phase4/t2_mem_0009873166.json` & `ablation_qual_false_b84d28b5f1.json`
- `results/post_eval_v3/heldout/final_heldout_01_hv2_final_heldout_01_d2c64fe9.json` & `final_heldout_02_hv2_final_heldout_02_a57f6132.json`
- `results/post_eval_v3/ui_smoke_results.json`

## 3. Remaining Failures & Open Items (Recorded Honestly)
1. **`official_C12_proposed_t4` (`36/36`)** pending `openai/gpt-oss-20b` rolling `100 RPD` reset (`retry_after=864s` at `04:41 IST`).
2. **Canonical key-name mismatches** still drive `7/12` (`baseline`) and `6/12` (`proposed`) `COMMON_36` strict failures (`facts.hearing`, `facts.responsible`, `facts.notice_days`, `facts.confirmed_hearing`, `state.tasks`).
3. **`final_heldout_01` strict `grounding_validation_failed`** flagged `actual_commissioning_date=2026-08-20` & `contract_deadline=2026-08-15` (candidate over-strict entity binding worth inspecting after deadline or in future patch).
4. **Groq `8,000 TPM` interactive burst** when `investigate` chains `run_investigation` directly into `orchestrate_synth` with `max_429_wait_seconds=15s`.
5. **Final Groq quotas (`04:41 IST`):** `openai/gpt-oss-20b`: `0/100` (`retry_after=864s`) · `openai/gpt-oss-120b`: `64/100` · `qwen/qwen3.8-27b`: `29/100`.
