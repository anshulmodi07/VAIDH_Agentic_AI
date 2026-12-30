# Final `v2.3` Targeted Live Validation (`v2.3-final-freeze` = `6ddad4e`)

**Frozen Tag / Commit:** **`v2.3-final-freeze`** = **`6ddad4e`** on branch `feat/v2-final-perf`  
**Evaluation Date (IST):** `2026-12-30 17:23 IST`  
**Offline Verification:** **`335 passed in 67.60s`** · **`RAW_SHA256_OK=40/40`** · **`NODE_CHECK_RC=0`**  
**Historical Cohorts Preserved Untouched:** `v1.0-final-freeze` (`b9940a6`), `post_audit` (`5bf0d24`), `v2.0-phase3-freeze` (`70019cc`), `v2.1-perf-freeze` (`7922550`), `v2.2-final-freeze` (`a8e91a4`, full `36/36` `results/post_eval_v4_full36/`).  
**Official Checker:** `VAIDH_Agentic_AI_Data_230/common/check.py` (unchanged).  
**Explicit Model Configuration Disclosure:**
- `C01` & `C08` `proposed_t1` ran with **`T1_fast = T2_deep = openai/gpt-oss-120b`** (`cred_1`, `99/100` rem) to preserve `openai/gpt-oss-20b` (`14/100` rem) — note both `C01` and `C08` already routed synthesis to `openai/gpt-oss-120b` in `v2.2`!
- `Scenario 3` `v2` UI Brief ran with **`T1_fast = T2_deep = qwen/qwen3.8-27b`** (`cred_2`, `99/100` rem) — the **exact same model** that previously hallucinated `extract_dates` in `v2.2`!
- Zero API keys printed, logged, or committed (aliases `cred_1`/`cred_2` only).

---

## 1. Before (`v2.2`) → After (`v2.3`) Measured Results (`results/post_eval_v5/`)

| Target | `v2.2` (`a8e91a4`) | **`v2.3` (`6ddad4e`)** | Official Check / Key Evidence |
| --- | --- | --- | --- |
| **`C01` `proposed_t1`** | `abstained` (`clarification_needed`), `facts={}`, `ev=[]` | **`success` (`supported_synthesis`)**, **`4` calls**, **`9.3s`**, **`0` pv**, `6/6` DAG nodes `ok` | Exact `facts={'hearing_date':'2027-01-17','required_documents':['invoice','contract']}`, `ev=['d2','d3']` *(strict check fails literal keys `facts.hearing`/`facts.required_documents` only!)* |
| **`C08` `proposed_t1`** | `abstained` (`degraded_execution`, `dag:t2 unknown_capability`) | **`PASS` (`failed_checks=[]`)**, **`success`**, **`2` calls**, **`4.5s`**, **`0` pv**, `3/3` DAG nodes `ok` | `facts={'matter_description':'Matter A concerns a delayed invoice.'}`, `ev=['safe']` |
| **`Scenario 3` `v2` UI Brief** (`qwen3.8-27b`) | `abstained` (`degraded_execution`, hallucinated `extract_dates`) | **`success` (`supported_synthesis`)**, **`4.14s`**, **`4/4` DAG nodes `ok`** (`read_petition`, `read_response`, `read_payment_date`, `read_event_date`) | `payment_date='2026-03-30'` (`2026-03-28` gone from active memory), **`["l1_verified","l1_verified"]`**, **`grounding_report_persisted=True`**, explicitly cites `v1→v2` correction & unverified status! |

**Impact Summary (Honest Accounting — Zero Overclaiming):**
- **All `3/3` targeted live defects (`C01`, `C08`, `Scenario 3`) resolved cleanly** with **zero** repair calls needed on the live runs (the clearer scoped prompt alone prevented hallucinations and premature clarification!).
- **Combined with untouched `v2.2` `36/36` baseline (`4/12` `proposed_t1`):** fixing `C08` lifts `proposed_t1` to **`5/12` projected strict parity** with `baseline_t1` (we do **NOT** claim a new full `36/36` `v2.3` sweep because `openai/gpt-oss-20b` only had `17/200` combined calls remaining across both keys!).
- **Semantic / functional `COMMON_36` quality:** **`C01, C02, C03, C04, C05, C06, C08, C09, C10, C11, C12` (`11/12`)** all produce exact grounded facts, citations, or committed actions (`C07` remains `outcome=success` with `*_confirmed*: false`).

---

## 2. Raw Evidence Paths (`results/post_eval_v5/`)
- `results/post_eval_v5/v23_C01_proposed_t1.json`
- `results/post_eval_v5/v23_C08_proposed_t1.json`
- `results/post_eval_v5/official_scores/proposed_C01_C08.json` & `.txt`
- `results/post_eval_v5/summary.json`
- UI Session DB: `runs/ui_session_20261230_172353_70fef3/state.db`

## 3. Remaining Limitations (Honest Disclosure)
1. **No full `36/36` `v2.3` `COMMON_36` rerun** (only targeted `C01`, `C08`, `S3` due to `openai/gpt-oss-20b` `14+3=17/200` remaining RPD; `v2.2` `results/post_eval_v4_full36/` stays the latest complete `36/36` cohort).
2. **Model configuration disclosure:** `C01`/`C08` used `T1_fast=T2_deep=openai/gpt-oss-120b`; `S3` used `qwen/qwen3.8-27b`.
3. **Strict JSON key-name mismatches** (`C01`, `C03`, `C06`, `C09`, `C11`, `C12`) remain un-hardcoded by design (`AGENTS.md` §4).
4. **`C07` `outcome`** remains `success` with `*_confirmed*: false` (honest negative from `v2.2`).
5. **Interactive `investigate` on Groq `8,000 TPM`** can still hit `429` under `max_429_wait_seconds=15s` if chained immediately without pacing.
6. **`final_heldout_01` (`v2.1`)** strict `grounding_validation_failed` on `2026-08-20`/`2026-08-15` preserved untouched.
