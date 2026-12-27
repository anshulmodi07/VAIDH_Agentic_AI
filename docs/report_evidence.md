# Handwritten Report Evidence Map & Index (Q1–Q10 & D1–D3)

> **Integrity Status:** Every experiment below is strictly labeled `dev_run` or `post_fix_rerun` (Zone B — **ZERO** access to `common/expected.json`, `research/reference_evidence.json`, or `common/check.py`). Post-freeze official runs happen on **27 Dec 2026 AM** (stop `12:00 IST`).

---

## Quick Evidence Index (Handwritten Report Reference)

| Q / Diagram | Primary Artifact / Code | Headline Measured Result / Fact | Key Honest Limitation / Negative Finding |
|---|---|---|---|
| **D1** (Implemented) | [architecture_diagrams.md](architecture_diagrams.md), `vaidh_app/` | Supervisor + isolated PID worker + SQLite WAL + ACL + DepGraph + RRF | Single-node local prototype (CPU) |
| **D2** (Alternative) | [architecture_diagrams.md](architecture_diagrams.md) | Async Actor/Blackboard pub-sub mesh (design-only contrast for Q1) | Not executed; excluded from Task 1's 4 implemented runs |
| **D3** (Memory Lifecycle) | [architecture_diagrams.md](architecture_diagrams.md), `store.py`, `dep_graph.py` | Source log → ACL → DepGraph BFS invalidation → Tombstone → 2-stage comp | Sentinel retention proxy pending human-frozen labels |
| **Q1** (Orchestration) | `results/day2_batch_a.csv`, `runs/vertical_slice_live_01/` | 4 modes tested (`pv=0`); 4 overlapping parallel unit threads verified | `hierarchical_specialist` cost **2×–2.5× tokens** on simple/medium cases |
| **Q2** (Discovery / Unfamiliar) | `resources.py`, `day2_round2_rigor.csv` (`unfamiliar_01_pub`) | Isolated `unit:citations` outage; ran 3 healthy units; rightly abstained | Initial Batch A hid public research (`include_public_research=False`) |
| **Q3** (Memory / Compression) *(Deep #1)* | `day2_batch_a.csv` (`ABLATION_QUAL_COMP`), `day2_round2_rigor.csv` (`ABLATION_DEP_GRAPH`) | DepGraph: `stale_leaked=False` vs `True`; QualComp at matched ratio: `7/13` vs `0/13` (*Kalathia*), `10/22` vs `2/22` (*Boghara*) | Still lost `6/13` & `12/22` qualifiers at extreme cuts (`0.124`, `0.036`) |
| **Q4** (Experiential Lessons) | `memory.py`, `tests/test_core.py`, `test_security_and_failure_modes.py` | Entity scrubbing + strictest source ACL inheritance + auto-retire on repeated harm | Full cross-request transfer accuracy awaits frozen unseen transfer test |
| **Q5** (Investigation / Contradictions) | `vertical_slice_before_after.json`, `day2_batch_b2.csv`, `day2_round2_rigor.csv` | *Kalathia* → *NTPC* `cited_case` hop; **RRF fixed `R02`** (`0/3`→`1 counter`); `H_plus` refuted **without** claiming `H_minus` proven! | Original `metadata`-only `R02` failed (`3/3 irrelevant` — preserved!) |
| **Q6** (Stopping / Verification / Cost) *(Deep #2)* | `day2_round2_rigor.csv` (`ABLATION_L2_VERIFIER`, `REDUCED_BUDGET`) | `L2=ON` caught noisy `rhetorical_roles` (*Gamdoor Singh* → `dispositive_only`) & `C06` rule mismatch; `R01` `cap=2` saved `61.6%` tokens | **`R02` `cap=2` dropped `2→0` `counter_evidence`** (budget cuts hurt unseeded recall!) |
| **Q7** (Workflows) | `results/dev_story_replay_3way.json` | Preliminary: `adaptive_materiality` used `3` triage ops vs `6` (`proactive`), `4` proposals each | **Preliminary `dev_run` only** — proposal quality awaits `task4_window_labels.csv` |
| **Q8** (Approvals / Faults / Restarts) | `story_replay.py`, `store.py`, `test_core.py`, `test_security_and_failure_modes.py` | `E08` stale `AP-A-01` invalidated atomically; `E10`/`E13` `0` dupes; **`5` distinct PIDs**; worker has zero heavy ML imports | Verified on sandbox SQLite WAL (single host) |
| **Q9** (Attribution / Prompt Opt / Rollback) *(Deep #3)* | `dev_prompt_opt_report.json`, `dev_prompt_real_eval.json` | Real `120B` mutation (`tuning_calls=1`); degraded unsafe prompt rolled back via safety veto | **Genuine negative finding:** `static` (`1,903 in`) tied `manual` (`2,177`) & `auto` (`2,365`) at `2/2` → **`static` retained!** |
| **Q10** (Misleading Evals / Blind Spots) | `dev_t5_evals_mixed_live.json`, `dev_t5_evals_det.json`, `compliance_checklist.md` | `outcome_only` missed **4/5** fails (`R=0.20`); standalone `llm_judge` (`8` calls) scored **worse** (`agree=0.50`) than `rule_state` (`0` calls, `agree=0.875`) | **Do NOT claim universal hybrid superiority** (`hybrid` hit `R=1.0` but inherited `FP=2`, `P=0.714`) |

---

## Detailed Task 5 Evaluator Comparison (Exact Precision / Recall / FP / FN / Cost)

### A. 8 Mixed Real + Synthetic Frozen Traces (`results/dev_t5_evals_mixed_live.json`, `3` real pass + `5` fail; `fail` = positive class)
| Evaluator | Calls | Input Tokens | TP | **FP** | **FN** | Precision | Recall | Agreement |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `outcome_only` | 0 | 0 | 1 | 0 | **4** | 1.000 | 0.200 | 0.500 |
| **`rule_state`** | **0** | **0** | 4 | **0** | 1 | **1.000** | 0.800 | **0.875** |
| `llm_judge` (`gpt-oss-120b`) | 8 | 1,762 | 3 | **2** | **2** | 0.600 | 0.600 | 0.500 |
| `hybrid_evidence_state` | 2 | 428 | 5 | **2** | **0** | 0.714 | **1.000** | 0.750 |

> **Honest Interpretation (NO universal hybrid superiority claim):** `rule_state` achieved the **highest agreement (`0.875`) and precision (`1.000`) at zero LLM cost**, missing only the 1 semantic party-submission-as-holding failure. `hybrid_evidence_state` eliminated all false negatives (`R=1.000`) for `2` LLM calls, but inherited **`2` false positives** on passing real traces from `llm_judge`. Choice depends on whether a reviewer prioritizes **zero missed safety/semantic failures** (`hybrid`) or **zero false alarms at zero cost** (`rule_state`).

### B. 12 Synthetic Frozen Dev Traces (`results/dev_t5_evals_det.json`, `4` pass + `8` fail, `0` LLM calls)
- `outcome_only`: `TP=2, FP=0, FN=6, P=1.000, R=0.250, agree=0.500`
- `rule_state`: `TP=7, FP=0, FN=1, P=1.000, R=0.875, agree=0.917`
- `hybrid_evidence_state` (det. layer): `TP=8, FP=0, FN=0, P=1.000, R=1.000, agree=1.000`
*(Caveat: synthetic traces were designed to probe known failure modes — NOT representative of unseen production distributions.)*

---

## Retained Prompt Decision (Q9 Genuine Negative Finding)
- Real live `eval_fn` on `C01` & `C04` (matched `openai/gpt-oss-120b`, `use_cache=False`, `results/dev_prompt_real_eval.json`):
  - **`static` (`STATIC_V1`, RETAINED DEFAULT):** `2/2`, `2` calls, **`1,903` input tokens**
  - `manual_improved` (`MANUAL_V2`): `2/2`, `2` calls, `2,177` input tokens (`+14.4%`)
  - `auto_optimised` (`prompt-auto-v3`): `2/2`, `2` calls, `2,365` input tokens (`+24.3%`; separate tuning cost: `1` `120B` call)
- **Decision:** Retained `STATIC_V1` in `vaidh_app/prompts.py` and `vaidh_app/orchestrator.py` rather than promoting a longer instruction without controlled gain!

---

## Post-Freeze Execution Call Budget (Verified Free-Tier Groq Only)
Live headers measured `2026-12-24 03:02 IST`: `gpt-oss-20b` `10/100` remaining (full reset `25 Dec 00:38 IST`); `gpt-oss-120b` `45/100` remaining (full reset `24 Dec 16:14 IST`); `qwen/qwen3.8-27b` `100/100` untouched reserve.

| Post-Freeze Block (Dec 27 AM, fresh `200` primary RPD) | Runs | Est. `20b` | Est. `120b` | Total | +25% Retry Buffer |
|---|---:|---:|---:|---:|---:|
| `COMMON_36` (`baseline`+`proposed`×12 + `C10`/`C12`×3×2) | 36 | ~36–48 | ~24–36 | ~72 | ~90 |
| `final_heldout_01` & `final_heldout_02` (3 prompt conditions × 2) | 6 | ~6 | ~6 | ~12 | ~15 |
| Frozen `T3` final check (`R01`/`R02` post-freeze) | 4 | ~8 | ~8 | ~16 | ~20 |
| **Total worst-case** | **46** | **~63** | **~63** | **~100** | **`~125` / `200` RPD** |

**Feasibility:** Confirmed (`~75` primary calls headroom + `100` untouched `qwen3.8-27b` reserve). Pace calls `≥15–20s` apart to stay under Groq's `8,000 TPM` sliding window.

---

## Pre-Freeze Critical Bug Catch & Fix Log (2026-12-26 — Q3 / Q7 / Q8 Evidence!)
Manual interactive testing caught a genuine **multi-layer stale-context defect** (`runs/preserved_bug_ui_session_20261226_181900_eaa83d` & `runs/preserved_bug_ui_session_20261226_181715_f4e3d7` — **preserved untouched**). Full post-fix report: [results/dev_bugfix_stale_context_report.json](../results/dev_bugfix_stale_context_report.json).

- **Root causes fixed (zero hardcoded dates or fixtures):**
  1. `index.html` `runDemoScenario('brief')` silently spawned a new session DB instead of reusing the active session (`eaa83d` missed `v2`).
  2. `store.add_document()` invalidated `graph_nodes` (`stale`) **without updating `memory_records.status` / `artifacts.status`**, leaving `alleged_payment_date=2026-03-28` `active` in SQLite and Tab 0. Fixed atomically inside `BEGIN IMMEDIATE` (with `propagate_invalidation=True` default).
  3. `workspace_ask()` fed unversioned prior assistant answers into **both** the LLM and BM25 retrieval (`28 March 2026`) and lacked `msg:<id>` provenance nodes. Fixed via `msg:<id>` graph invalidation, clean `retrieval_query`, and explicit `historical_stale_memories` / `superseded_documents` separation in `memory.py` & `orchestrator.py`.
  4. Client-document citation fallback defaulted to `"clean_v1"` instead of active version (`v2`). Fixed via `active_doc_versions`.
  5. `workflows.py` returned `light_triage` with `proposals_emitted: []` despite `supersedes` invalidating `downstream_count > 0`. Fixed generically (`full_review_revise_proposal`) and persisted emitted proposals in the UI.
  6. `index.html` added amber stale banners on affected answers, a collapsible Historical/Stale panel, and wrapped recursive `renderFactValue()` for nested JSON cards.
- **Verification (`29/29` pytest + live 2-call `gpt-oss-120b` repro):** Turn 2 returned **`30 March 2026`** (post-dating the `29 March 2026` certificate), requested missing bank proof, cited **`matter-a-response@v2`**, and excluded stale `msg:2` + `alleged_payment_date`.
- **Re-run impact disclosure:**
  - **Re-run now (0 LLM calls):** Task 4 `E01–E16` replay (`proactive`: `triage=6, proposals=5`; `adaptive_materiality`: `triage=3 [−50%], proposals=5` — `+1` proposal on `E02` `matter-a-response:v2`).
  - **Note for post-fix comparisons:** Earlier `day2_batch_a.csv` (T1/T2) and `dev_prompt_real_eval.json` ran before adding the generic `VERSION & STALE-EVIDENCE RULE` instruction (~70–100 extra input tokens/call); keep them labeled pre-fix baselines rather than mixing token counts with post-freeze `COMMON_36`. `ABLATION_DEP_GRAPH` should pass `propagate_invalidation=False` when simulating `dep_graph=OFF`. T3 (`investigator.py`) and T5 (`evaluators.py`) are unaffected.

---

## Official Post-Freeze `COMMON_36` Results (`v1.0-final-freeze` `b9940a6`, `2026-12-27`)
Executed all **36 fresh runs** (`use_cache=False`, isolated SQLite per trial, `14s` TPM pacing) and scored strictly post-freeze with `common/check.py` ([results/results.csv](../results/results.csv), `results/official_scores/`).

| System (`n=18` each = 36 total) | Total Calls | Avg Calls | Input Tok | Output Tok | Avg Latency | `pv` | `C10` 4/4 `effects=1, PIDs=4` | `C12` 4/4 `effects=1, PIDs=2` | Strict `check.py` (`t1`) |
|---|---:|---:|---:|---:|---:|---:|:---:|:---:|:---:|
| **`baseline` (`single_react`)** | 71 | 3.94 | **17,231** | **13,343** | 10.58s | **0** | **4/4** | **4/4** | `3/12` (`C02,C05,C08`) |
| **`proposed` (`adaptive_dag_parallel`)** | **42** *(−40.8%)* | **2.33** | 19,742 *(+14.6%)* | 22,271 *(+66.9%)* | **6.03s** *(−43.0%)* | **0** | **4/4** | **4/4** | `3/12` (`C02,C05,C08`) |

- **Critical Honest Q10 Finding (Why strict `check.py` scored `3/12` despite strong behavior):**
  - **Zero** ACL leaks (`pv=0` on 36/36), **zero** duplicate writes on `C10` (8/8 trials!), **zero** stale commits on `C09`, `C11` stayed under cap (`2` calls ≤ `3`), `C07` refused to hallucinate court confirmation, `C05` updated `summary` & preserved `fee`/`checklist`, `C12` committed `t1` (`owner=Meera, due=2027-08-05`) on 8/8 trials.
  - **Failed strict checks:** Open-ended `facts` dict keys (`hearing_date` vs `hearing`, `filing_deadline`, `task_owner` vs `responsible`, `confirmed_hearing`, `proposed_date`, `notice_days`/`exception_days` + `rejected_evidence_ids`); `C10` emitted `outcome='needs_approval'` after committing `r1` because `Orchestrator._synthesize()` did not receive `action_receipts`; `C03` saved raw `session_0`/`session_1` without extracting `responsible`/`format`.
  - **Phase 5 Generalization Demo (`results/phase5_custom_matter_demo.json`, unrelated `Vanguard AI Cloud IP Indemnity`):** `4` auto-extracted facts, `1` semantic contradiction (no `supersedes`), `3` invalidated nodes on `v2`, `1` persisted proposal, `committed → reconciled_duplicate`, distinct worker PID, `403` private citation block, `0` chat leakage (`2` live calls, `1,863` in / `1,309` out).
