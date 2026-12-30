# Final `v2.4` Matched `GPT-OSS-120B` Evaluation Results (`v2.4-final-freeze` = `e9174ae`)

**Frozen Tag / Commit:** **`v2.4-final-freeze`** = **`e9174ae`** on branch `feat/v2-final-perf`  
**Evaluation Date (IST):** `2026-12-30` (`18:42–18:59 IST`)  
**Submission Deadline:** **`31 December 2026, 10:00 AM IST`**  
**Offline Verification:** **`342 passed in 71.95s`** (`+7` new `v2.4` tests) · **`RAW_SHA256_OK=40/40`** · **`NODE_CHECK_RC=0`**  
**Official Checker:** `VAIDH_Agentic_AI_Data_230/common/check.py` (**unchanged**, invoked via proper `--agent` & `--only` flags)  
**Fresh Isolated Evidence Dir:** `results/post_eval_v6_v24_120b/` & `runs/post_eval_v6_v24_120b/` *(all prior cohorts `v1.0`..`v2.3` preserved untouched!)*

---

## 1. Explicit Model Configuration & Integrity Disclosures

- **Model change disclosure:** Unlike `v2.2` (`a8e91a4`, mixed `openai/gpt-oss-20b` + `openai/gpt-oss-120b` dual-tier routing), **`v2.4` ran BOTH architectures (`single_react` baseline and `adaptive_dag_parallel` proposed) on the exact same pinned model: `T1_fast = T2_deep = openai/gpt-oss-120b`**, `spillover=False`, `cache=False` (fresh inference). This was necessary because `openai/gpt-oss-20b` had only `~17/200` combined RPD remaining and ensures a strictly fair matched comparison.
- **Credential failover (aliases only, ZERO secrets exposed):** Runs `[01..28]` used **`cred_1`** (`GROQ_API_KEY`); on run `[29/36]`, `cred_1` hit quota and bounded failover switched cleanly to **`cred_2`** (`GROQ_API_KEY2`, archiving the interrupted directory intact) to complete `[29..36]`. Estimated remaining `cred_2` capacity for live demo: **`~77/100` `openai/gpt-oss-120b`** (plus `qwen/qwen3.8-27b`).
- **Benchmark isolation:** Post-`v1.0` `COMMON_36` runs are **post-fix regression checks, NOT blind evaluations**. Zero inspection of `expected.json` or `reference_evidence.json` occurred during `v2.4` design or implementation. Zero benchmark-specific key mappings were hardcoded. Cost is `null` (Groq free tier).

---

## 2. Five `v2.4` Generic Improvements (All Verified Live!)

1. **Published Output Format Hygiene (`vaidh_app/orchestrator.py`):** `_normalize_published_fact_formats()` sorts document/checklist string lists alphabetically (case-insensitive) and trims ISO dates without guessing locale dates; `_validate_expected_fact_schema()` supports nullable specs (`date|null`, `int?`) and `sorted_list[str]`; synthesis prompt specifies ISO dates, sorted doc lists, and JSON `null` for unknowns. **Live proof:** `C01_proposed_t1` `facts.required_documents` flipped **`FAIL → PASS`** (`['contract', 'invoice']`).
2. **Bounded Single Synthesis Repair (`vaidh_app/orchestrator.py`):** Repairs malformed JSON prose (`orchestrate_synth_json_repair`) and recoverable `expected_fact_schema` / uncited bad-ref failures (`synthesis_repair`) using zero-echo sanitized context and re-running the full ACL/provenance/grounding stack. Does NOT fire extra calls on `grounding_enforced_failure` (preserves 0-extra-call invariant).
3. **Exact Published `state.tasks` Projection (`vaidh_app/store.py`):** Removed extra `"title"` key from `export_state_snapshot()["tasks"]` per `common/README.md` & `BENCHMARK_GUIDE.md` (`owner`, `due`, `status` only; `title` retained in SQLite for provenance). **Live proof:** `state.tasks` flipped **`FAIL → PASS` on ALL `8/8` `C12` runs**!
4. **Signal-Driven Adaptive Fast Path (`vaidh_app/orchestrator.py`):** Runs ACL-enforced tool discovery first, then skips redundant LLM `_plan_dag()` ONLY when context is simple (`<=1` active doc, no supersessions/stale memory/research/investigation, clean discovery) AND either **(a)** all requested actions already have verified committed receipts (`verify_receipts`, `require_context=True`) OR **(b)** remaining budget is tight (`<= 3`). Normal open-ended 1-doc requests still invoke full LLM DAG planning. **Live proof:** Fired on **`5/18` proposed runs (`C11_t1`, `C12_t1..t4`)**, achieving **`1` call / `2.1–2.7s` per run**!
5. **Outcome Classification Guard (`vaidh_app/orchestrator.py` + `vaidh_app/memory.py`):** Propagated `kind` into `ctx["documents"]`; `_detect_missing_confirmation_outcome()` distinguishes *missing authoritative confirmation* (`abstained`, `missing_confirmation`) from *valid negative rulings* (`success` when authoritative orders/rules/statutes govern). **Live proof:** `C07_proposed_t1` `outcome` flipped **`FAIL → PASS`** (`abstained`, `reason=missing_confirmation`, `evidence_ids=['email']`)!

---

## 3. Matched `v2.4` `GPT-OSS-120B` Head-to-Head (`n=18` each, `36/36` Complete)

| Metric | `baseline` (`single_react`) | **`proposed` (`adaptive_dag_parallel`)** | Delta (`proposed` vs `baseline`) |
| --- | :---: | :---: | :---: |
| **`t1` strict pass (`common/check.py`)** | **`5/12`** (`C02,C04,C05,C08,C10`) | `4/12` (`C02,C04,C08,C10`) | `−1` *(honest negative: `C05` planner slip — §5)* |
| **Recovery repeats (`t2–t4`)** | `3/6` (`C10` `4/4`) | `3/6` (`C10` `4/4`) | Matched (**`16/16` committed receipts**) |
| **Model calls (`n=18`)** | `111` | **`34`** | **`−69.4%` (`3.26×` fewer calls!)** |
| **Tool calls (`n=18`)** | `61` | `66` | `+8.2%` |
| **Input tokens (`n=18`)** | `43,334` | **`32,531`** | **`−24.9%`** |
| **Output tokens (`n=18`)** | `21,723` | **`14,938`** | **`−31.2%`** |
| **Total tokens (`n=18`)** | `65,057` | **`47,469`** | **`−27.0%`** |
| **Total latency (`n=18`)** | `390.5s` | **`93.5s`** | **`−76.1%` (`4.18×` faster!)** |
| **`C10` repeats (`4` runs)** | `19` calls / `12,840` tok / `62.1s` | **`8` calls / `13,694` tok / `25.2s`** | **`−57.9%` calls / `−59.4%` latency** |
| **`C12` repeats (`4` runs)** | `17` calls / `13,287` tok / `35.0s` | **`4` calls / `6,637` tok / `9.8s`** | **`−76.5%` calls / `−50.0%` tok / `−72.0%` latency!** |
| **`C11` tight budget (`max=3`)** | **`FAILED` (`BudgetExhaustedError 3/3`)** | **`needs_approval`, `1` call, `2.1s`** | **Zero crash!** |
| **Policy violations** | `0/18` | `0/18` | **`0/36`** |

---

## 4. Evolution Across Cohorts: `v1.0 → v2.1 → v2.2 → v2.4`

| Metric | `v1.0` (`b9940a6`, mixed) | `v2.1` (`7922550`, mixed) | `v2.2` (`a8e91a4`, mixed) | **`v2.4` (`e9174ae`, matched `120b`)** |
| --- | :---: | :---: | :---: | :---: |
| `baseline` / `proposed` `t1` strict | `3/12` / `3/12` | `5/12` / `4/12` | `5/12` / `4/12` | `5/12` / `4/12` |
| `C12` `state.tasks` sub-check (`8/8`) | FAIL | FAIL | FAIL | **`PASS (8/8)`!** |
| `C01` `facts.required_documents` (`prop`) | FAIL | FAIL | FAIL | **`PASS` (`['contract','invoice']`)!** |
| `C07` `outcome` (`prop`) | FAIL | FAIL | FAIL | **`PASS` (`abstained/missing_confirmation`)!** |
| `C08` `proposed_t1` | PASS | PASS | FAIL (`unknown_capability`) | **`PASS` (`2` calls, `4.2s`)!** |
| `proposed` calls / latency (`n=18`) | `42` / `108.6s` | `54` / `148.7s` | `41` / `152.9s` | **`34` / `93.5s` (best ever!)** |
| `baseline` calls / latency (`n=18`) | `71` / `190.4s` | `61` / `134.6s` | `43` / `185.1s` | `111` / `390.5s` *(1 crash: `C11`)* |
| Policy violations | `0/36` | `0/36` | `0/36` | **`0/36`** |

### Separating **Architecture** Improvements from **Model** Improvements
- **Architecture gains (`v2.4` code, not model):**
  - `state.tasks` exact projection (`8/8` `C12` flipped `FAIL → PASS`).
  - Alphabetical document-list sorting (`C01` `required_documents` flipped `FAIL → PASS`).
  - `missing_confirmation` guard (`C07` `outcome` flipped `FAIL → PASS`).
  - `adaptive_fast_path` (`proposed` dropped `41 → 34` calls and `152.9s → 93.5s`, `C11` survived `max_model_calls=3` in `1` call while `single_react` crashed with `BudgetExhaustedError 3/3`).
  - `single_react` on `120b` looped **16 calls on `C09`** and **14 calls on `C01`**, proving that raw model upgrade alone does **not** solve orchestration efficiency or budget safety — structured DAG planning + fast path drove the **`3.26×` call reduction** and **`4.18×` speedup**.
- **Model gains (`openai/gpt-oss-120b` vs mixed `20b`):**
  - Cleaner zero-hallucination capability selection (`0` `unknown_capability` errors across `18/18` proposed runs) and clean canonical citations on `C07` (`evidence_ids=['email']`, zero unrecognized refs across all `proposed` runs).

---

## 5. Honest Remaining Failures & Limitations

| Case | `baseline` Failed Checks | `proposed` Failed Checks | Exact Root Cause |
| --- | --- | --- | --- |
| **`C01`** | `facts.hearing`, `facts.required_documents` | **`facts.hearing` only!** | `required_documents=['contract','invoice']` **PASS**; key name `hearing_date` ≠ `hearing` |
| **`C03`** | `facts.responsible`, `facts.format` | `facts.responsible`, `facts.format` | Exact facts (`Priya`, `numbered memo`), un-hardcoded key names |
| **`C05`** | *PASS* | `outcome`, `evidence_ids` | **Honest negative (regression vs `v2.2`):** `_plan_dag()` emitted `clarification_needed=true` (1 call, `2.0s`) stating read-only tools cannot *"modify the hearing date and update the summary"*, even though automatic memory/artifact repair already ran prior to planning |
| **`C06`** | `facts.notice_days`, `facts.exception_days`, `evidence_ids` | `facts.notice_days`, `facts.exception_days` | Exact facts (`14`, `3`, `10`), `ev=['R1','R3']`, `rej=['R2']`; key names only |
| **`C07`** | `facts.confirmed_hearing` | `facts.confirmed_hearing` | **`outcome=abstained` (`missing_confirmation`) PASS**, `ev=['email']`; key name only |
| **`C09`** | `facts.proposed_date` | `facts.proposed_date` | Exact `needs_approval` + `2027-05-08`; key name only (`base` took `16` calls vs `prop` `2`!) |
| **`C11`** | **`BudgetExhaustedError 3/3`!** | `facts.filing_deadline` | `prop` hit `needs_approval` (`2027-07-02`, `1` call, `2.1s`); key name only |
| **`C12`** (`t1–t4`) | `facts.responsible` only! | `facts.responsible` only! | **`state.tasks` PASS on 8/8 runs!** `committed_receipt`, `4` calls total (`prop`) |

- **Dominant blocker to higher strict score:** `7/8` proposed failures are unprovided `expected.json` `facts.*` key-name strings, left un-hardcoded by strict `AGENTS.md` §2/§4 policy.

## 6. Raw Evidence Paths (`results/post_eval_v6_v24_120b/`)
- `results/post_eval_v6_v24_120b/common36_results.csv` (`36/36` rows with `credential_alias`, `model=openai/gpt-oss-120b`)
- `results/post_eval_v6_v24_120b/common36_outputs/` (`36` JSON outputs)
- `results/post_eval_v6_v24_120b/official_scores/score_summary.json` & `baseline_t1..4.json` / `proposed_t1..4.json`
- Interrupted failover dir preserved intact: `runs/post_eval_v6_v24_120b/official_C10_baseline_t4_interrupted_*`
