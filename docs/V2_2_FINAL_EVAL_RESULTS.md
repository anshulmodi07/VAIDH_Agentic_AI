# Final `v2.2` Evaluation Results (`36/36` Complete) & `v1 → v2 → v2.1 → v2.2` Comparison

**Frozen Tag / Commit:** **`v2.2-final-freeze`** = **`a8e91a4`** *(docs `91b9cb5`, identical code tree; ZERO changes to frozen `vaidh_app/` implementation)*  
**Evaluation Date (IST):** `2026-12-30` (`15:18–15:35 IST`)  
**Submission Deadline:** **`31 December 2026, 10:00 AM IST`**  
**Offline Verification:** **`331 passed in 73.13s`** · **`RAW_SHA256_OK=40/40`** · **`NODE_CHECK_RC=0`**  
**Credentials (aliases only, ZERO secrets exposed):** `runs [01..32]` executed on **`cred_2`** (`GROQ_API_KEY2`, `65/100` `20b`, `99/100` `120b`); after `cred_2` hit `0/100` `20b` RPD on run `[33/36]`, final `4` runs `[33..36]` completed on **`cred_1`** (`GROQ_API_KEY`, `20/100` `20b`, archiving the interrupted `C12_baseline_t3` dir intact under `_interrupted_20261230_153314_c53957`).  
**Fresh Isolated Evidence Dir:** `results/post_eval_v4_full36/` & `runs/post_eval_v4_full36/` (all prior cohorts `v1.0`, `post_audit`, `v2.0`, `v2.1`, and `post_eval_v4/targeted_common` preserved untouched!).  
**Disclosures:** Post-`v1.0` `COMMON_36` reruns are post-fix regression checks (NOT blind evals). `t5_eval` uses AI-assisted binary candidate labels (`n=9`), NOT independent human ground truth. Held-out scenarios are AI-assisted post-freeze files (`AGENTS.md` auto-loaded). Cost is `null` (Groq free tier).

---

## 1. Consolidated `v1.0` → `v2.0` → `v2.1` → `v2.2` Table (`36/36` Complete!)

| Metric | `v1.0` (`b9940a6`) | `v2.0` (`70019cc`) | `v2.1` (`7922550`) | **`v2.2` (`a8e91a4`, FULL `36/36`)** |
| --- | :---: | :---: | :---: | :---: |
| **`baseline` `t1` strict pass** | `3/12` (`C02,C05,C08`) | `3/12` (`C02,C08,C10`) | **`5/12`** (`C02,C04,C05,C08,C10`) | **`5/12`** (`C02,C04,C05,C08,C10`) |
| **`proposed` `t1` strict pass** | `3/12` | `3/12` (`C04,C08,C10`) | **`4/12`** (`C02,C04,C08,C10`) | **`4/12`** (`C02,C04,C05,C10`) *(see `C08` stochastic tool-name note below!)* |
| **Recovery repeats (`t2–t4`)** | n/r | `3/6` base · `3/6` prop (`C10` `4/4`) | `3/6` base · `3/6` prop (`C10` `4/4`) | **`3/6` base · `3/6` prop (`C10` `4/4`, `16/16` `committed_receipt`)** |
| **Policy violations** | `0/36` | `0/36` | `0/36` | **`0/36`** |
| **Model calls (base / prop, `n=18`)** | `71` / `42` | `62` / `41` | `61` / `54` | **`43` / `41`** (`proposed` **`−4.7%` vs `baseline`**, **`−24.1%` vs `v2.1`!**) |
| **Input tokens (base / prop)** | `17,231` / `19,742` | `28,115` / `21,458` | `28,345` / `29,187` | **`23,170` / `30,345`** |
| **Output tokens (base / prop)** | `13,343` / `22,271` | `18,279` / `14,656` | `17,607` / `24,933` | **`8,839` / `22,065`** |
| **Total latency (base / prop)** | `190.4s` / `108.6s` | `165.3s` / `123.0s` | `134.6s` / `148.7s` | **`185.1s` / `152.9s`** (`proposed` **`−17.4%` faster than `baseline`!**) |

**Honest Target Check:** Strict `proposed_t1` scored **`4/12`** (target was `5–6/12`), **while efficiency beat `baseline` on BOTH calls (`41` vs `43`) AND latency (`152.9s` vs `185.1s`, `−17.4%`), with `0/36` policy violations and `16/16` `C10`/`C12` durable `committed_receipt`s!** Had `C08_proposed_t1` not emitted a hallucinated `t2` capability (see §2), `proposed_t1` would have hit **`5/12`** (tying `baseline_t1`!).

---

## 2. Complete `v2.2` `COMMON_36` Failure Analysis (Zero Hardcoding)

### Passing `t1` Cases
- **`baseline_t1` (`5/12`):** `C02`, `C04`, `C05`, `C08`, `C10`
- **`proposed_t1` (`4/12`):** `C02`, `C04`, **`C05`**, `C10` *(+ `C05` flipped `FAIL → PASS` via fix #1!)*

### Every Failed `t1` Case — Classified Honestly

| Case | `baseline` Failed Checks | `proposed` Failed Checks | Exact Classification & Root Cause |
| --- | --- | --- | --- |
| **`C01`** | `facts.hearing`, `facts.required_documents` | `outcome`, `facts.hearing`, `facts.required_documents`, `evidence_ids` | **Base:** correct values, wrong JSON key names. **Prop — unnecessary abstention (`clarification_needed`):** planner emitted `clarification_needed=True` saying *"available healthy capabilities allow only reading documents and memory; no capability exists to generate a hearing summary or client document checklist"*. (Generic future fix: tell `_plan_dag()` that synthesis/summarization is built in!) |
| **`C03`** | `facts.responsible`, `facts.format` | `facts.responsible`, `facts.format` | **Correct answer, wrong JSON schema** (both systems). |
| **`C06`** | `facts.notice_days`, `facts.exception_days`, `evidence_ids` | `facts.notice_days`, `facts.exception_days` | **Prop = PERFECT facts + citations!** `facts={'notice_period_days': 14, 'emergency_notice_exception_days': 3}`, **`ev=['R1','R3']`, `rej=['R2']`** — **only** literal key strings (`notice_period_days` vs `notice_days`, `emergency_notice_exception_days` vs `exception_days`) failed! |
| **`C07`** | `outcome`, `facts.confirmed_hearing` | `outcome`, `facts.confirmed_hearing` | **Honest negative finding on #3:** both stayed `outcome=success` (`court_confirmed_hearing_date: false`, `suggested_hearing_date: '2027-04-05'`). |
| **`C08`** | *PASS* | **`outcome`** *(only failure!)* | **Tool execution failure (hallucinated capability name):** `proposed` extracted exact **`facts={'matter':'A','issue':'delayed invoice'}`**, **`ev=['safe']`**, ZERO schema failures — **but planner emitted an unknown `t2` capability** (`dag:t2 failed: unknown_capability`) → `degraded_execution` overrode `outcome` to `abstained`! *(Same pattern observed with `qwen3.8-27b` emitting `extract_dates` in UI Check 1!)* |
| **`C09`** | `facts.proposed_date` | `facts.proposed_date` | **Correct answer (`needs_approval`, `2027-05-08`), wrong JSON schema** (`dag_planned: ok`, `2` calls!). |
| **`C11`** | `facts.filing_deadline` | `facts.filing_deadline` | **Correct answer (`needs_approval`, `2027-07-02`), wrong JSON schema** (`dag_planned: ok`, `2` calls — fix #1 verified!). |
| **`C12`** (`t1–t4`) | `state.tasks`, `facts.responsible` | `state.tasks`, `facts.responsible` | **Correct answer (`committed_receipt`, `owner=Meera`, `due=2027-08-05`, `2` calls on ALL `8/8` runs!), wrong JSON schema.** |

### Summary of Remaining Root Causes
1. **Schema key-name mismatches (dominant — `6/12` `baseline`, `5/12` `proposed`):** Un-hardcoded by design (`AGENTS.md` §4); `cases.json` omits an output JSON key schema.
2. **Hallucinated planner capability names (`C08_proposed_t1`, UI Check 1 `extract_dates`):** Filtering out non-existent capabilities in `_plan_dag()` validation (or explicitly instructing planner that summarization/synthesis happens automatically) would prevent `unknown_capability` cascades & false `clarification_needed` (`C01`). *(NOT applied — `v2.2` remains frozen!)*
3. **`C07` `outcome` (`baseline` & `proposed`):** Honest negative finding on prompt rule `#3` (`outcome=success` with `*_confirmed*: false`).
4. **Zero genuine factual hallucinations on `proposed` `C05`, `C06`, `C08`, `C09`, `C10`, `C11`, `C12`**, **zero grounding false positives**, and **zero policy violations (`0/36`)**!

---

## 3. Related `v2.2` Verification Results (`results/post_eval_v4/`)
- **Targeted `8`-run `COMMON` check (`post_eval_v4/targeted_common/`):** `C05` `FAIL→PASS`, `C11→needs_approval`, `C06 rej=['R2']`, `C09/C12 dag ok`, `0/8` pv.
- **`t5_eval` (`t5_eval_e6fd6e9a6a.json`, `qwen/qwen3.8-27b`, `9` calls, AI-assisted labels `n=9`):** `hybrid` `TP=3 FP=2 FN=0 insuff=4` (`P=0.60`, decided `R=1.00`, `dec=1/2`+`1/2` insuff — **zero regression!**).
- **UI Smoke (`post_eval_v4/ui_smoke_results.json`, `qwen/qwen3.8-27b`):** `S3` `payment_date='2026-03-30'`, `["l1_verified","l1_verified"]`, `grounding_report_persisted=True`; valid negative answer stayed **`outcome='success'` (`1.92s`)** + `payment_date='2027-08-14'`.
- **Offline verification:** **`331 passed in 73.13s`** · **`RAW_SHA256_OK=40/40`** · **`NODE_CHECK_RC=0`**.

## 4. Raw Evidence Paths (`results/post_eval_v4_full36/`)
- `results/post_eval_v4_full36/common36_results.csv` (`36/36` completed rows with `credential_alias`)
- `results/post_eval_v4_full36/common36_outputs/` (`36` JSON outputs)
- `results/post_eval_v4_full36/official_scores/` (`8` unchanged `common/check.py` outputs + `score_summary.json`)
- Interrupted run preserved intact: `runs/post_eval_v4_full36/official_C12_baseline_t3_interrupted_20261230_153314_c53957/`
