# Corrected Post-Audit `COMMON_36` Execution Plan (`docs/POST_AUDIT_COMMON36_PLAN.md`)

**Extended Submission Deadline:** `29 December 2026, 12:00 noon IST`
**Generated:** `2026-12-27 21:28 IST` (offline planning, `0` live API calls spent)
**Purpose:** Run the **corrected (`post_audit_rerun`)** 36-run benchmark matrix (`C01–C12` × `{baseline, proposed}` + `3×` repeats on `C10`/`C12`) **strictly separate** from untouched `v1.0-final-freeze` (`b9940a6`). **Do NOT describe this rerun as an untouched blind evaluation!**

---

## 1. Exact Quota Estimates (Calibrated From Measured Runs + 25% Retry Headroom)

### Historical `v1.0` Measured Baseline (`results/results.csv`, `b9940a6`)
- `baseline` (`single_react`, `18` runs): **`71` calls** (`avg 3.94/run`, `max 6` on `C01` & `C12_t3`) · `17,231` in / `13,343` out
- `proposed` (`adaptive_dag_parallel`, `18` runs): **`42` calls** (`avg 2.33/run`, `max 5` on `C01`) · `19,742` in / `22,271` out
- **Total `v1.0`:** **`113` calls** (under dual-tier `T1_fast=gpt-oss-20b`, `T2_deep=gpt-oss-120b`).

### Post-Audit `de1c63e+` Realistic Estimate (Why Higher Than `v1.0`!)
In live `t1_orch` (`de1c63e`), genuine multi-step `single_react` observation loops used **`14` calls on `C01`** (vs `6` in `v1.0`) and **`11` calls on `C06`** (vs `3` in `v1.0`), while `adaptive_dag_parallel` used **`7` on `C01`** (vs `5`) and **`3` on `C06`** (vs `2`).

| System | Runs | Expected Base Calls | +25% Retry Headroom | Realistic Call Range | Primary Tier(s) Used |
| --- | :---: | :---: | :---: | :---: | --- |
| **`baseline` (`single_react`)** | `18` | `~95–120` | `+24–30` | **`~119–150`** | `T1_fast` (`openai/gpt-oss-20b`) |
| **`proposed` (`adaptive_dag_parallel`)** | `18` | `~50–65` | `+13–16` | **`~63–81`** | `T1_fast` (`20b`) + `T2_deep` (`120b`) |
| **TOTAL `COMMON_36`** | **`36`** | **`~145–185`** | **`+37–46`** | **`~182–231`** | Dual-tier (`20b` + `120b`) |

*(Note: `C11` is hard-capped at `3` model calls by contract; `C10`/`C12` repeats include real `worker.py` subprocesses.)*

---

## 2. Groq Free-Tier Reset Windows & Exact Consistency Schedule

Last verified snapshot (`2026-12-27 20:26 IST`):
- `qwen/qwen3.8-27b`: `38/100` remaining → **resets `28 Dec ~11:20 IST` (`100` fresh)**
- `openai/gpt-oss-20b`: `22/100` remaining → **resets `28 Dec ~14:52 IST` (`100` fresh)**
- `openai/gpt-oss-120b`: `12/100` remaining → **resets `28 Dec ~17:15 IST` (`100` fresh)**

### Model-Consistency Rule (STRICT)
1. **Never switch models silently mid-arm or inside a single `baseline` vs `proposed` pair!**
2. **Wave Schedule on `28 Dec 2026` (all finishing `>= 15h` before `29 Dec 12:00 noon IST`):**
   - **`11:20 IST` (`qwen3.8-27b` = `100` fresh):**
     1. Run **`t5_opt`** (`~38–44` calls, `pace=22s`, pinned `qwen/qwen3.8-27b`).
     2. Run **`t5_eval`** once user fills `labels/templates/task5_trace_labels.csv` (`<= 20` LLM-judge calls, pinned `qwen/qwen3.8-27b`).
     3. Reserve remaining `~35` `qwen3.8-27b` calls for **`final_heldout_01/02`** (once user freezes them!).
   - **`14:52 IST` + `17:15 IST` (`gpt-oss-20b` = `100` + `gpt-oss-120b` = `100` = `200` fresh calls):**
     - **Pin `.env` explicitly to the exact same dual-tier config as `v1.0`:**
       `LLM_MODEL_FAST=openai/gpt-oss-20b`, `LLM_MODEL_DEEP=openai/gpt-oss-120b`, `LLM_TEMPERATURE=0.0` (verify via 1-call header check before launching!).
     - **Important `baseline` `20b` cap check:** Because `single_react` defaults to `T1_fast` (`20b`), `18` `baseline` runs may approach `20b`'s `100` RPD limit! **Check `x-ratelimit-remaining-requests` after run #18:** if `gpt-oss-20b` drops below `25` remaining, **do NOT mix models inside a case** — stop, record exact completed pairs, and finish any remaining matched `(baseline, proposed)` pairs on `qwen/qwen3.8-27b` OR next reset, explicitly flagging the cohort split! (Even cleaner: start **`proposed` + `baseline`** pairs in order `C01..C12` `t1`, then `C10/C12` `t2..t4` — `run_official_common36.py` already schedules in exact matched pairs!)

---

## 3. Mandatory Pre-Launch Safety Checks for `scripts/run_official_common36.py`

Before running `run_official_common36.py` on `28 Dec`, note **3 verified details** from inspecting the script (`lines 36–130`):

1. **Protect existing `runs/official_*` SQLite DBs!**
   `run_official_common36.py` writes SQLite DBs to `runs/official_<cid>_<sys>_t<trial>/state.db` — which currently holds the **`v1.0`** DBs! **Move/copy `runs/official_*` to `runs/v1_official_archive/` BEFORE launching** so Phase D NEVER reuses or overwrites `v1.0` DBs!
   ```powershell
   New-Item -ItemType Directory -Force runs\v1_official_archive | Out-Null
   Move-Item runs\official_* runs\v1_official_archive\
   ```
2. **Protect `results/official_common36_outputs/` & `results/results.csv`!**
   Always pass explicit separate output paths:
   ```powershell
   python scripts/run_official_common36.py `
     --pace 22 `
     --out-subdir postfix_common36_outputs `
     --csv-name postfix_results.csv `
     --git-sha (git rev-parse --short HEAD)
   ```
   *(TPM note: `--pace 22` respects Groq's `8,000 TPM` sliding window; `36` runs ≈ `25–35` minutes wall time.)*
3. **Stage label honesty:** `run_official_common36.py:101` currently writes `"run_stage": "official_frozen"` into CSV rows. When compiling your final report tables, explicitly label `results/postfix_results.csv` as **`post_audit_rerun` (NOT untouched blind evaluation)**!
4. **Post-run scoring (Zone C ONLY — never feed back into code/prompts!):**
   After ALL 36 runs finish and are frozen, invoke `VAIDH_Agentic_AI_Data_230/common/check.py` externally on each saved JSON in `results/postfix_common36_outputs/` and write scores to a **separate** folder `results/postfix_official_scores/` (leaving `results/official_scores/` untouched!).

---

## 4. Ready-to-Run Post-Reset Command Queue (`28 Dec 2026`)

```powershell
# A. After 28 Dec ~11:20 IST (qwen/qwen3.8-27b = 100 fresh):
python scripts/run_phase4_matrix.py --section t5_opt --model qwen/qwen3.8-27b --pace-seconds 22 --confirm-live

# B. Once you fill labels/templates/task5_trace_labels.csv (matching results/dev_traces/*.json):
python scripts/freeze_and_hash.py
python scripts/run_phase4_matrix.py --section t5_eval --model qwen/qwen3.8-27b --pace-seconds 22 --confirm-live

# C. After 28 Dec ~14:52 IST & ~17:15 IST (gpt-oss-20b + gpt-oss-120b = 200 fresh):
#    First archive v1.0 DBs so state.db files are 100% fresh!
New-Item -ItemType Directory -Force runs\v1_official_archive | Out-Null
Move-Item runs\official_* runs\v1_official_archive\
python scripts/run_official_common36.py --pace 22 --out-subdir postfix_common36_outputs --csv-name postfix_results.csv
```
