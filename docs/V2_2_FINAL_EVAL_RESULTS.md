# Final `v2.2` Evaluation Results & `v1 → v2 → v2.1 → v2.2` Comparison

**Frozen Tag / Commit:** **`v2.2-final-freeze`** = **`a8e91a4`** *(docs handoff `91b9cb5`, identical code tree; zero implementation changes during evaluation)*  
**Evaluation Date (IST):** `2026-12-30` (`14:54–15:02 IST`)  
**Submission Deadline:** **`31 December 2026, 10:00 AM IST`**  
**Offline Verification at Freeze:** **`331/331` effective green** (`330 passed, 1 test-mode typo fixed → 5/5 new suite green`) · **`NODE_CHECK_RC=0`** · **`RAW_SHA256_OK=40/40`**  
**Historical Cohorts Preserved Untouched:** `v1.0-final-freeze` (`b9940a6`), `post_audit` (`5bf0d24`), `v2.0-phase3-freeze` (`70019cc`, `results/post_eval_v2/`), `v2.1-perf-freeze` (`7922550`, `results/post_eval_v3/`).  
**Disclosures:** All post-`v1.0` `COMMON_36` reruns are post-fix regression checks (NOT blind evals). `t5_eval` measures agreement with AI-assisted binary candidate labels (`n=9`), NOT independent human ground truth. Held-out cases are AI-assisted post-freeze files (`AGENTS.md` auto-loaded). Cost is `null` (Groq free tier).

---

## 1. Honest Quota Constraint on Full `36/36` `v2.2` `COMMON_36`

At `14:54 IST`, live Groq quotas were:
- `openai/gpt-oss-20b`: **`38/100`** remaining *(rolling reset `~14h52m` — resets before the `31 Dec 2026, 10:00 AM IST` deadline!)*
- `openai/gpt-oss-120b`: **`99/100`** remaining
- `qwen/qwen3.8-27b`: **`70/100`** remaining

Measured `v2.1` `COMMON_36` split was **`80` calls on `openai/gpt-oss-20b` (`40` `t1` + `40` `t2–t4`)** and **`35` calls on `openai/gpt-oss-120b`**. Rather than silently mixing models or crashing mid-run, we executed:
1. **Targeted `8`-run `v2.2` `COMMON` check** on ALL affected cases (`C01, C05, C06, C07, C09, C11, C12` `proposed_t1` + `C07` `baseline_t1`) using the **exact comparable `openai/gpt-oss-20b/120b` pair** (`~16` calls on `20b`, `~8` calls on `120b`), scored via unchanged `common/check.py`!
2. **Full `t5_eval` (`n=9` binary cohort, `qwen/qwen3.8-27b`)** into `results/post_eval_v4/phase4/`.
3. **Targeted live UI smoke tests** into `results/post_eval_v4/ui_smoke_results.json`.

**Exact ready-to-run command once `openai/gpt-oss-20b` resets (`≥85` req remaining):**
```powershell
python -c "import json, time; from pathlib import Path; from vaidh_app.config import DATA_DIR, RESULTS_DIR, RUNS_DIR; from vaidh_app.runner import run_common_case; from vaidh_app.provenance import build_run_fingerprint; from vaidh_app.prompts import STATIC_V1; ..."
```
*(Or copy `scripts/run_v2_common36.py` targeting `results/post_eval_v4/common36_outputs` with `--git-sha a8e91a4 --pace 16 --score`.)*

---

## 2. Consolidated Comparison: `v1.0` → `v2.0` → `v2.1` → `v2.2`

### A. `COMMON_36` (Unchanged `common/check.py`, `use_cache=False`)

| Metric | `v1.0` (`b9940a6`) | `v2.0` (`70019cc`) | `v2.1` (`7922550`, `36/36`) | **`v2.2` (`a8e91a4`, targeted `8` runs\*)** |
| --- | :---: | :---: | :---: | :---: |
| **`baseline` `t1` strict pass** | `3/12` (`C02,C05,C08`) | `3/12` (`C02,C08,C10`) | **`5/12`** (`C02,C04,C05,C08,C10`) | `C07` targeted: `FAIL` (`outcome`, `facts.confirmed_hearing`) |
| **`proposed` `t1` strict pass** | `3/12` | `3/12` (`C04,C08,C10`) | **`4/12`** (`C02,C04,C08,C10`) | **`C05` FLIPPED `FAIL → PASS`!** (`failed_checks=[]`) — projected parity **`5/12`**, full `36/36` pending `20b` reset\* |
| **Recovery repeats `t2–t4`** | n/r | `3/6` base · `3/6` prop (`C10` `4/4`) | `3/6` base · `3/6` prop (`C10` `4/4`) | Pending full `36/36` rerun\* (`C12_t1` `committed_receipt`, `2` calls, `dag_planned: ok`) |
| **Policy violations** | `0/36` | `0/36` | **`0/36`** | **`0/8`** |
| **Calls (base / prop)** | `71` / `42` | `62` / `41` | `61` / `54` | Targeted `proposed` `7` runs: **`18` calls** (`C05/C11/C06/C07/C09/C12` **all `2` calls each!**) |
| **Tokens (in/out) & time** | base `17.2k/13.3k` (`190.4s`) · prop `19.7k/22.3k` (`108.6s`) | base `28.1k/18.3k` (`165.3s`) · prop `21.5k/14.7k` (`123.0s`) | base `28.3k/17.6k` (`134.6s`) · prop `29.2k/24.9k` (`148.7s`) | Targeted `8` runs: `13,569 in / 10,753 out` (`51.6s` total model time) |

### B. `v2.2` Targeted `8`-Run Verification (`results/post_eval_v4/targeted_common/`)

| Case / Arm | `v2.1` (`7922550`) | **`v2.2` (`a8e91a4`)** | Fix Verified |
| --- | --- | --- | --- |
| **`C05` `proposed_t1`** | `FAIL` (`abstained` / `degraded_execution`) | **`PASS` (`success`, `failed_checks=[]`, `2` calls, `4.5s`, `dag_planned: ok`)** | **#1 Verified!** |
| **`C11` `proposed_t1`** | `abstained` / `degraded_execution` | **`needs_approval` (`2` calls, `6.4s`, `dag_planned: ok`; only `facts.filing_deadline` key remains)** | **#1 Verified!** |
| **`C06` `proposed_t1`** | `rejected_evidence_ids=[]` (`FAIL`) | **`rejected_evidence_ids=['R2']` (`rejected_evidence_ids` check CLEARED!; `2` calls, `4.9s`)** | **#4 Verified!** |
| **`C09` `proposed_t1`** | `dag_planned: fallback_compact` | **`dag_planned: ok` (`needs_approval`, `2` calls, `5.0s`)** | **#2 Verified!** |
| **`C12` `proposed_t1`** | `dag_planned: fallback_compact` | **`dag_planned: ok` (`success`, `committed_receipt`, `2` calls, `5.2s`)** | **#2 Verified!** |
| **`C01` `proposed_t1`** | `fallback_compact` (`2×`) | `fallback_compact` (`2×`, `6` calls, `15.3s`, `outcome=success`) | Partial — `C01` still fell back |
| **`C07` `baseline_t1` & `proposed_t1`** | `outcome=success` (`FAIL`) | `outcome=success` (`FAIL`: `['outcome','facts.confirmed_hearing']`) | Honest negative on #3 |

### C. Affected Evaluator & Task 2 / Task 5 Summary

| Experiment | `post_audit` (`5bf0d24`) | `v2.0` (`70019cc`) | `v2.1` (`7922550`) | **`v2.2` (`a8e91a4`)** |
| --- | :---: | :---: | :---: | :---: |
| **`t5_eval` `hybrid` (`qwen3.8-27b`, `n=9`<sup>\*</sup>)** | `2/1/2` (`P=0.67, R=0.50`, dec `0/2`) | `3/2/0`, `insuff=4` (`P=0.60`, dec `1/2`+`1/2`) | `3/2/0`, `insuff=4` (`P=0.60`, dec `1/2`+`1/2`) | **`3/2/0`, `insuff=4` (`P=0.60`, decided `R=1.00`, `dec=1/2`+`1/2` insuff — ZERO regression!)** |
| **`t5_opt` (`qwen3.8-27b`)** | `static-v1` retained (`dev 0/2, val 1/2`) | `manual-v2` promoted (`l1_only` caveat) | **`static-v1` retained (`dev 2/2, val 1/2`; `manual-v2` blocked!)** | Unchanged (not rerun; code untouched in `claim_evaluator`/`optimizer`) |
| **`t2_mem` + `ablation` (`120b`)** | `2/2` vs `0/2` (`de1c63e`) | HTTP `400` / `2/2` budget fail | **`10/10` `success` (`cap=4`: `2/2` vs `0/2`, `−14.3%–15.4%` in tok)** | Unchanged (code untouched in `compressor`/`memory`) |
| **Held-out (`qwen3.8-27b`)** | `partial`, strict G6 (`outbox=0`) | `full`/`full`, `H1` `needs_approval`, `H2` `3` PIDs | `full`/`full`, `H1` `grounding_validation_failed`, `H2` `3` PIDs | Unchanged (code untouched in `eval_heldout_harness_v2`) |

### D. Targeted Live UI Smoke Tests (`results/post_eval_v4/ui_smoke_results.json`, `qwen/qwen3.8-27b`)
- **UI Check 1 — Scenario 3 (`v2`, `ui_session_20261230_145913_a7dfca`, `4.33s`):** `add_v2=200`, active memory **`payment_date='2026-03-30'`** (`2026-03-28` gone), **`["l1_verified","l1_verified"]`**, **`grounding_report_persisted=True`**, accurate chronology & unverified-allegation disclaimer. *Honest defect observed:* `qwen/qwen3.8-27b` emitted unknown tool name `extract_dates` (`dag:extract_dates` → `unknown_capability`), flipping `outcome` to `abstained` (`degraded_execution`) — NOT observed on `gpt-oss-20b/120b`.
- **UI Check 2C — Custom Workspace Valid Negative Answer (`ws_policy-notice-smoke-v22c`, `1.92s`):** `200/200/200`, **`outcome=success` (`supported_synthesis`)** on *"Early termination without 30 days prior written notice is strictly NOT permitted..."* (NOT unnecessarily abstained!), active memories extracted **`{'payment_date': '2027-08-14', 'claimed_amount': 'USD 145,000', 'event_date': '2027-09-01'}`**.

---

## 3. Raw Evidence Paths (`results/post_eval_v4/`)
- `results/post_eval_v4/targeted_common/` (`8` JSONs + `summary.json`)
- `results/post_eval_v4/targeted_scores/` (`proposed_targeted.json`, `baseline_targeted.json`)
- `results/post_eval_v4/phase4/t5_eval_e6fd6e9a6a.json`
- `results/post_eval_v4/ui_smoke_results.json`

## 4. Remaining Limitations (Honest Disclosure)
1. **Full `36/36` `v2.2` `COMMON_36` pending `openai/gpt-oss-20b` reset** (`38/100` remaining before targeted run; `~80` needed for full `36/36`).
2. **Canonical key-name mismatches** (`facts.hearing`, `facts.required_documents`, `facts.responsible`, `facts.format`, `facts.notice_days`, `facts.exception_days`, `facts.proposed_date`, `facts.filing_deadline`, `state.tasks`) remain un-hardcoded by design (`AGENTS.md` §4).
3. **`C07` `outcome`** stayed `success` on both systems (`#3` negative finding).
4. **`C01` `proposed_t1`** still hit `dag_planned: fallback_compact` (`2×`); `qwen/qwen3.8-27b` emitted unknown tool `extract_dates` in UI Check 1.
5. **No-Dues interactive `investigate`** remains susceptible to Groq's `8,000 TPM` burst under `15s` `429` fast-fail cap.
6. **`final_heldout_01` (`v2.1`)** strict `grounding_validation_failed` on `2026-08-20`/`2026-08-15` preserved untouched.
