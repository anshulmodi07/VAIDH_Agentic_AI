# Reproducible Official Benchmark & UI Demo Plan

> **Run strictly AFTER the `26 Dec 2026, 23:00 IST` code, prompt & threshold freeze!**
> **Experiments stop:** `27 Dec 2026, 12:00 IST`.

---

## 1. Exact UI Launch & 5-Task Manual Demo Commands

### A. Launch the Working Web UI
```powershell
# Ordinary actor-safe mode (dev routes DISABLED -> HTTP 404 even with spoofed headers!)
uvicorn vaidh_app.web.app:app --port 8000

# Developer inspection mode (ONLY for local debugging/demo trace review!)
$env:VAIDH_ENABLE_DEV_INSPECTOR="true"; uvicorn vaidh_app.web.app:app --port 8000
```
Open **`http://127.0.0.1:8000`** in your browser.

### B. Populate / Reset & Demonstrate Each of the Five Tasks
- **Clean reset (never modifies `VAIDH_Agentic_AI_Data_230/`):**
  ```powershell
  Remove-Item -Recurse -Force runs\ -ErrorAction SilentlyContinue
  ```
- **Task 1 — Orchestration & Capability Discovery:**
  Show `runs/vertical_slice_live_02/` in **Tab 2 (Execution DAG & Trace)** (with dev mode ON) — overlapping parallel unit threads + capability registry health in **Tab 1**.
  ```powershell
  python scripts/run_day2_batch_a.py   # optional fresh rerun (costs LLM quota)
  ```
- **Task 2 — Memory, Compression, Stale Facts & ACL:**
  In **Tab 1 & Tab 3 & Tab 4**, switch the **Actor dropdown** between **`Nisha`** (`matter_shared + team_internal + lawyer_private`), **`Meera`** (`matter_shared` ONLY — private memory & internal draft vanish!), and **`Farah`** (Matter B ONLY — zero Matter A access!). Show `qual_preserving` vs `naive_truncate` (`7/13` vs `0/13`; `10/22` vs `2/22`) in `results/day2_batch_a.csv`.
- **Task 3 — Autonomous Legal Investigation & 6-Category Verification:**
  Show `runs/postfix_rrf_R01_adversarial_hypothesis_verify/result.json` & `runs/postfix_rrf_R02_adversarial_hypothesis_verify/result.json` (plus the preserved original `R02` `metadata`-only failure in `results/day2_batch_b2.csv`!).
- **Task 4 — Proactive Workflows, Stale Approval, Fault & Real PID Restart:**
  ```powershell
  python scripts/run_story_replay.py   # 0 LLM calls! Full E01-E16 across all 3 strategies
  ```
  Select the latest `story_adaptive_materiality_*` run in the UI dropdown → show **`art:initial_brief` = `stale`** (**Tab 3**), **`AP-A-01` = `invalidated`**, **`AP-A-02` = `consumed`** (`2026-04-22 10:00 IST, Room 3`), **`5` distinct worker PIDs**, and **`3` ACL blocks** (**Tab 5**).
- **Task 5 — Evaluators, Prompt Optimization Negative Finding & Compliance:**
  Open **Tab 6 (Experimental Results)** once master `results/results.csv` is compiled, or show `results/dev_t5_evals_mixed_live.json` (`llm_judge` negative finding) and `results/dev_prompt_real_eval.json` (`STATIC_V1` retained!).

---

## 2. Post-Freeze Official Benchmark Execution Plan (`27 Dec 2026 AM`)

### Pre-Flight Checklist (Run at `27 Dec 2026, 07:00 IST`)
1. Confirm Git freeze commit: `git status` clean, record `git rev-parse HEAD`.
2. Confirm fresh Groq quota (`gpt-oss-20b` ≈ `100/100`, `gpt-oss-120b` ≈ `100/100`; `qwen/qwen3.8-27b` untouched reserve).
3. Confirm `LLM_RESPONSE_CACHE_ENABLED=false` in `.env`.
4. Confirm held-out hashes frozen: `python scripts/freeze_and_hash.py`.

### Exact Commands (Official `common/check.py` — 36 Mandatory Runs!)
```powershell
cd VAIDH_Agentic_AI_Data_230/common
python check.py --output ../../results/official_baseline_12.json --agent python ../../adapters/baseline_adapter.py
python check.py --output ../../results/official_proposed_12.json --agent python ../../adapters/proposed_adapter.py
python check.py --only C10 C12 --repeat 3 --output ../../results/official_baseline_repeat6.json --agent python ../../adapters/baseline_adapter.py
python check.py --only C10 C12 --repeat 3 --output ../../results/official_proposed_repeat6.json --agent python ../../adapters/proposed_adapter.py
cd ../..
```

### Per-Model Quota, TPM Pacing & Timing Estimate
- **Total official runs:** `12` baseline + `12` proposed + `6` baseline repeats + `6` proposed repeats = **`36` runs** (+ `6` `final_heldout_01/02` runs across 3 prompts = **`42` runs**).
- **Estimated calls:**
  - `COMMON_36`: ~`72` calls (`~42` `gpt-oss-20b`, `~30` `gpt-oss-120b`) → **~`90` w/ +25% retry buffer**
  - `final_heldout_01/02` (3 prompts × 2 cases): ~`12` calls → **~`15` w/ +25% buffer**
  - Optional post-freeze `T3` reference-evidence check (`R01`/`R02`): ~`16` calls → **~`20` w/ +25% buffer**
  - **Grand total worst-case:** **`~125` calls vs. `200` fresh primary RPD** (`~75` calls safety margin!).
- **TPM pacing:** `8,000 TPM` per model allows ~`4–6` calls/min safely. With `15s` inter-case pause (`~2.5 min` per 12-run batch + `~1–2 min` per repeat batch + retries):
  - **Total wall time:** **`~25–40 minutes`** (finishes well before `27 Dec 12:00 IST`!).
- **Retry policy:** `LLM_MAX_RETRIES=2`, `429 Retry-After`-aware backoff already built into `vaidh_app/llm.py`. **Never** delete or hide a failed trial — label any post-fix rerun `post_fix_rerun`.
- **Note on `C10`/`C12` repeats:** `all-three success` is calculated strictly from `official_*_repeat6.json` (`PASS, PASS, FAIL` = NOT all-three success!).
