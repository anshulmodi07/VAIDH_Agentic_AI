# PROJECT_CONTEXT.md — Living Project State

**Project:** IIT Kanpur Exploration Lab — VAIDH Agentic AI Developer Assignment
**Updated Submission Deadline:** **`31 December 2026, 10:00 AM IST`** *(extended from 28 Dec → 29 Dec → 30 Dec → 31 Dec 2026, 10:00 AM IST)*
**Agent Roles:** **Antigravity = sole implementation agent** · **Codex = independent reviewer**
**Current Active Branch:** **`feat/v2-final-perf`** — tagged **`v2.4-final-freeze`** at **`e9174ae`** (**`342/342` pytest**, **`40/40` raw SHA-256**, **`NODE_CHECK_RC=0`**; report: [docs/V2_4_FINAL_RESULTS.md](docs/V2_4_FINAL_RESULTS.md)):
- **`v2.4` FULL Matched `GPT-OSS-120B` `COMMON_36` (`results/post_eval_v6_v24_120b/`, `36/36`, `0/36` pv, `cred_1` `[01..28]` + failover `cred_2` `[29..36]`):**
  - *Model disclosure:* BOTH `single_react` baseline and `adaptive_dag_parallel` proposed pinned to **`openai/gpt-oss-120b`** (`spillover=False`, `cache=False`, fresh inference) because `openai/gpt-oss-20b` had only `~17/200` RPD left.
  - **Strict `t1`:** `baseline` **`5/12`** · `proposed` **`4/12`** (`C02,C04,C08,C10`; `C05` honest negative `clarification_needed` 1c/2.0s; `C11` baseline crashed `BudgetExhaustedError 3/3` vs proposed `needs_approval` **1c/2.1s**!).
  - **Repeats `t2–t4`:** `3/6` each (`C10` `4/4`, **`16/16` committed receipts**).
  - **Published-contract sub-checks flipped LIVE:** **`C12` `state.tasks` `FAIL → PASS` on `8/8` runs** (exact `{owner, due, status}`), **`C01` `facts.required_documents` `FAIL → PASS`** (`['contract','invoice']`), **`C07` `outcome` `FAIL → PASS`** (`abstained/missing_confirmation`, `ev=['email']`), **`C08` `PASS`** (`2c/4.2s`).
  - **Efficiency (`n=18` matched `120b`):** `proposed` **`34` calls / `47,469` tok / `93.5s`** vs `baseline` **`111` calls / `65,057` tok / `390.5s`** (**`−69.4%` calls, `−27.0%` tokens, `−76.1%` latency / `4.18×` faster!**). `adaptive_fast_path` fired on `5/18` proposed runs (`C11_t1`, `C12_t1..t4`: **`1` call each**).
- **`v2.3` Targeted Live (`results/post_eval_v5/`, `6ddad4e`, `3/3` fixed!):** `C08` `FAIL→PASS` (`120b`), `C01` `abstained→success` (`120b`), `S3` `v2` UI `abstained→success` (`qwen3.8-27b`, `4.14s`, `4/4` ok, `l1_verified`).
- **`v2.2` FULL `COMMON_36` (`a8e91a4`, mixed `20b/120b`, `0/36` pv):** `baseline_t1` `5/12` (`43` calls, `185.1s`) · `proposed_t1` `4/12` (`C02,C04,C05,C10`, `41` calls, `152.9s`); `t5_eval` `hybrid` `3/2/0` (`4` insuff, `P=0.60`, decided `R=1.00`, `dec=1/2`+`1/2` insuff).
- **Complete `v2.1` (`7922550`, `36/36`):** `t5_opt` `static-v1` dev `0/2→2/2` (`manual-v2` blocked by omission gate); `t2_mem`/`ablation` `10/10` ok (`cap=4`: `2/2` vs `0/2` qual); held-out `full`/`full`, strict G6 `outbox=0`.
**Last Updated:** **`2026-12-30 19:01 IST`**
**`v2.1` Status (Entry 014, `7922550` — offline ONLY, awaiting Codex review before live `results/post_eval_v3/` sweep):**
- **Batch A (P0):** Lowercase semicolon supersession split + anaphora/morphology/soft-wrap + anaphoric `speaker_class` inheritance + `_PARTY_ALLEGATION_RE` (`says/said/submits/...`) in `fact_grounder.py`; soft-wrap unwrap + revision-recital filter + generic `payment_date` cues in `extractor.py`; `:vN` suffix split + conflict rejection + structured `active_docs` + single HTTP 400 non-JSON-mode retry in `orchestrator.py`; actual `attempts_made` error + configurable `llm_max_429_wait_seconds` & interactive-only logged `llm_allow_tier_spillover` (`False` in controlled benchmarks) in `config.py`/`llm.py`.
- **Batch B (P1):** Post-event SQLite docs + active memories in `claim_evaluator.py`; `l2_verified_pass_count`/`l1_only_pass_count` omission gate in `optimizer.py`/`run_phase4_matrix_v2.py`; matched `--t2-budget-cap` (default `4`, logged in provenance) & `export_trace_bundle_snapshot()`; `dataclasses.replace(...)` `FrozenInstanceError` fix in `eval_heldout_harness_v2.py`; verifier consistency warning; `qualified_finding` (`h_plus_refuted_h_qual_open` ONLY with verified counter-evidence + open `H_qual`, true abstentions stay `abstained`).
- **Minimal P2 UI Status Polish:** Persists compact `grounding_report` + `outcome_reason` + `investigation_outcome` in `ui_chat_messages.meta_json`; Brief L1-only active citations marked `"l1_verified"` (blue `.dot-info`, distinct from amber `"needs_qualification"`); renders grounding line inside existing collapsible `Advanced details`.
**UI Polish Branch (`ui/final-polish-v2` — frontend `vaidh_app/web/index.html` ONLY, ZERO backend edits):** Fixed `syncModeSelect()` crash (`orchMode`/`invMode`), added matter/session quick switcher, actor role chip, soft composer fade + spinner, safe Markdown prose rendering, searchable/filterable Documents & Memory views with inline delete confirmation, approval lifecycle stepper (`Pending → Approved → Executed` / `Invalidated` warning), interactive filterable/zoomable SVG Evidence Graph with provenance-chain highlight & Node Inspector, clickable Lab Execution Trace DAG, smartly collapsible Guided Assignment Demo with `X/5` progress dots, error banners/skeletons, `Escape` closing, and updated Research & Evaluation Lab (`299/299` offline tests, `40/40` frozen hashes, `30 Dec 2026, 12:00 PM IST`, separate Wave 1–3 offline-only status & unresolved limitations table — ZERO unmeasured claims presented as live results).
**Improvement Ledger:** [docs/POST_EVALUATION_IMPROVEMENT_LOG.md](docs/POST_EVALUATION_IMPROVEMENT_LOG.md)

---

## 0. Current Authoritative Snapshot (`2026-12-28 20:17 IST`)

### A. Architecture & Implemented Capabilities
- **Trusted Core (`vaidh_app/`):** Pydantic v2 schemas (`schemas.py`), code-enforced `matter` + `visibility` ACL with taint/non-downgrade/strictest-inheritance (`acl.py`, `store.py`), SQLite WAL + `BEGIN IMMEDIATE` atomic execution/idempotency/tombstones (`store.py`), generic cycle-safe dependency graph (`dep_graph.py`), real subprocess PID-restartable worker (`worker.py`), NFKC-normalized fail-closed execution-intent parser (`execution_intent.py`), generic fact/contradiction extractor (`extractor.py`), strict provenance fingerprinting (`provenance.py`), metered rate-limit-aware LLM client (`llm.py`), local `BAAI/bge-m3` (`cosine=1.0`, `D:/hf_cache/local_bge_m3`) + BM25 + 8 NLP units (`resources.py`).
- **Task 1 (`orchestrator.py`):** 4 modes — `single_react`, `fixed_sequential`, `adaptive_dag_parallel`, `hierarchical_specialist` — with wave-based DAG scheduling, `ToolBudget` pre-dispatch enforcement, and observation-driven fallback.
- **Task 2 (`memory.py`, `compressor.py`):** 4 memory/context strategies (`recent_only`, `full_raw`, `structured_acl`, `graph_repair_experiential`), qualification-preserving compression, and exact-run-isolated experiential lesson admission & transfer.
- **Task 3 (`investigator.py`, `verifier.py`):** 4 modes (`plain_rag_check`, `metadata_rag_check`, `hybrid_unit_citation_hop`, `adversarial_hypothesis_verify`), dual-profile RRF (`plain + metadata + BM25`), 2-layer L1/L2 6-category verifier separating 4 legal axes, and open `H_qual` competing-hypothesis logic.
- **Task 4 (`workflows.py`, `story_replay.py`):** 3 modes (`reactive`, `proactive`, `adaptive_materiality`), materiality gating, explicit `PROPOSAL_TRANSITIONS`, and full `E01–E16` replay with real worker restarts.
- **Task 5 (`evaluators.py`, `eval_validation.py`, `claim_evaluator.py`, `optimizer.py`, `prompts.py`):** 4 evaluators (`outcome_only`, `rule_state`, `llm_judge`, `hybrid`), strict Pydantic pre-filter input validator, 2-layer claim evaluator, JSON-persisted `PromptRegistry`, and validated mutation/rollback optimizer.
- **3-Section Web Portal (`vaidh_app/web/app.py`, `portal_helpers.py`, `index.html`):** Polished **Legal Workspace** (custom matters, participants, PDF/TXT/MD upload, diff, citations, approvals), **Assignment Demo** (5 guided scenarios, resettable sessions), and **Research & Evaluation Lab** (real charts, exact SHAs/models, read-only run browser; `/api/dev/*` gated `404` by default).

### B. Frozen Tags, Manifests & Preserved Result Locations
- **Frozen Git Tags (UNTOUCHED):**
  - `v1.0-final-freeze` = **`b9940a6`** (original `COMMON_36` cohort)
  - `v1.1-post-audit-freeze` = **`de1c63e`** (Codex-cleared core; `t4_wf`, `t1_orch`, `t2_mem`, `ablation`, `t2_models`)
  - `v1.1.1-budget-guards` = **`18210e0`** (`t2_lesson`, `budget`, `t3_inv`)
  - `v1.1.2-t5opt-mode-fix` = **`ef04934`** (`t5_opt` `fixed_sequential` + `verify_cap=24`)
- **UI & Launch Commits:** `ui/polish-portal` = **`17b0fa4`** → merged to `main` as **`6f3cdb7`**; launch/demo guide = **`5bf0d24`** ([docs/FINAL_DEMO_AND_LAUNCH.md](docs/FINAL_DEMO_AND_LAUNCH.md)).
- **Frozen Evaluation Manifests:**
  - `results/frozen_hashes_manifest.json` — **`40` files verified (`mismatches: []`)**: original `final_heldout_01/02.json` & `rubric_01/02.json`, `COMPATIBILITY_REPORT.md`, `final_heldout/compat/*.json`, 5 harness/eval scripts, all 4 original `labels/templates/*.csv`, both `labels/eval_cohorts/*`, `results/dev_traces/MANIFEST.json`, and all `20` frozen trace bundles.
  - `results/dev_traces/MANIFEST.json` — **`20` Zone B trace bundles** (zero `expected.json`).
- **Key Result Locations (NEVER overwrite historical cohorts!):**
  - **Untouched `v1.0` `COMMON_36`:** `results/results.csv`, `results/official_common36_outputs/` (`36`), `results/official_scores/` (`9`), `runs/v1_official_archive/` (`36` archived DBs).
  - **Post-audit `COMMON_36` (`post_audit_rerun`, NOT blind eval):** `results/postfix_results.csv`, `results/postfix_common36_outputs/` (`36`), `results/postfix_official_scores/` (`baseline_t1..t4`, `proposed_t1..t4`), [docs/POST_AUDIT_COMMON36_RESULTS.md](docs/POST_AUDIT_COMMON36_RESULTS.md).
  - **Phase B `9/9` live sections:** `results/postfix_phase4/` (`t4_wf_846a38b579.json`, `t1_orch_384929c8cf.json`, `t2_mem_e54ef6cc86.json`, `ablation_qual_false_df43715eff.json`, `t2_models_9226990c3e.json`, `t2_lesson_6d104cc134.json`, `budget_0e4ec014b9.json`, `t3_inv_69f28af6e1.json`, `t5_opt_bff5e0314e.json`, `prompt_lineage_bff5e031.json`, plus preserved partial `prompt_lineage_39815c51.json`), [docs/PHASE4_LIVE_RESULTS.md](docs/PHASE4_LIVE_RESULTS.md).
  - **`t5_eval` (9-trace binary cohort):** `results/postfix_phase4/t5_eval_96bfc571ef.json`.
  - **Held-out stress runs (`partial` coverage, strict G6 ACL):** `results/post_freeze_heldout/` (`final_heldout_01` `ee0379c7` + prior DNS-interrupted `642e1c3c`; `final_heldout_02` `40260f3b`), [docs/FINAL_EVALUATION_SUMMARY.md](docs/FINAL_EVALUATION_SUMMARY.md), [final_heldout/COMPATIBILITY_REPORT.md](final_heldout/COMPATIBILITY_REPORT.md).

### C. Completed Experiments & Exact Measured Results
| Experiment / Cohort | SHA / Model | Exact Measured Result |
| --- | :---: | --- |
| **`v1.0` `COMMON_36`** | `b9940a6` · `gpt-oss-20b/120b` | `baseline`: `3/12` (`C02,C05,C08`), `71` calls, `17,231/13,343` tok, `190.4s`, `0` pv · `proposed`: `3/12`, `42` calls (`−40.8%`), `19,742/22,271` tok, `108.6s`, `0` pv. |
| **Post-audit `COMMON_36`** | `5bf0d24` · `gpt-oss-20b/120b` | `baseline`: `3/12`, `t2–t4` `0/6`, `43` calls, `13,243/5,913` tok, `83.8s`, `0` pv · `proposed`: `3/12`, `t2–t4` `0/6`, `38` calls, `9,313/5,890` tok, `109.3s`, `0` pv. `C10`/`C12` abstained (`unknown_target`, `0` writes); all `8/8` `C10` verified `2` distinct PIDs restoring `hearing_date`. |
| **`t1_orch`** (`C01`, `C06`, `n=8`) | `de1c63e` · `gpt-oss-120b` | All `8/8` `success`, `0` pv. `adaptive_dag_parallel` cut calls **`−50%` (`C01`: `7` vs `14`) to `−73%` (`C06`: `3` vs `11`)** vs `single_react`; `fixed_sequential` cheapest (`2,200` / `1,127` tok). |
| **`t2_mem` + `ablation`** (`R02`, `R03`) | `de1c63e` · `gpt-oss-120b` | `graph_repair_experiential` (`use_qual_compression=True`): `0.58` ratio, `2/2` qual retained (`R02: 2,533 in`, `R03: 2,927 in`). Single-component ablation (`False`): `0.60` ratio, **`0/2` qual retained** (`2,502`/`2,926 in`). |
| **`t2_models`** (`R02`, `R03`) | `de1c63e` · `120b` vs `qwen3.8-27b` | `120b`: `R02` `success` (`2` calls), `R03` `success` (`1` call). `qwen3.8-27b`: `R02` `abstained` (`1` call), `R03` `success` (`1` call). |
| **`t2_lesson`** (`4` arms) | `18210e0` · `gpt-oss-120b` | Real recovery chain (`33132→4444→6280`, `receipt=1, effect=1`): positive transfer injected **`1`** (`699` vs `625 in`); negative unrelated query injected **`0`** (`624` vs `624 in`). |
| **`t3_inv`** (`R01`, `R02`, `n=8`) | `18210e0` · `qwen3.8-27b` | `R02` `metadata_rag_check` solo: **`0` counter / `3` irrel**. `adversarial_hypothesis_verify`: `2` counter on both `R01` (`2,326 in`) & `R02` (`2,438 in`), **`−45%` to `−56%` in tok** vs `plain_rag_check`, keeping `H_qual` open. |
| **`budget`** (`R01`, `R02`, `cap=6→3`) | `18210e0` · `gpt-oss-120b` | `R02` saved **`−42%` in tok** (`4,128 → 2,381`), but missed **`2/2` counter-evidence leads (`2 → 0`)**. |
| **`t4_wf`** (`E01–E16`, `0` LLM) | `de1c63e` · deterministic | `adaptive_materiality`: **`3` triage ops (`−50%` vs `proactive`'s `6`)**, `5` proposals, `0` dupes, `6` distinct PIDs, `0` pv, `AP-A-01: invalidated`, `AP-A-02: consumed`. |
| **`t5_opt`** (`C01/C04` dev, `C06/C07` val) | `5bf0d24` · `qwen3.8-27b` | **`retained_baseline_no_validated_gain`** (`active_after = prompt-static-v1`). All 3 longer variants tied dev (`0/2`) & val (`1/2`) while raising val tokens **`+20%` to `+38%`** (`934.5`, `1,056.0`, `1,074.5` vs `779.0`). `2` tuning calls (`1,682` tok), `17/24` L2 checks (`8,460` tok), `0` pv. |
| **`t5_eval`** (`9`-trace binary cohort)* | `5bf0d24` · `qwen3.8-27b` | `outcome_only`: `0/0/4` (`R=0.00`) · `rule_state`: `0/0/4` (`R=0.00`) · `llm_judge`: `1/0/3` (`P=1.00, R=0.25`) · `hybrid`: `2/1/2` (`P=0.67, R=0.50`). **Deceptive catch: `0/2` ALL 4 evaluators!** |
| **`final_heldout_01`** (`ee0379c7`)* | `5bf0d24` · `qwen3.8-27b` | `needs_approval`, `2/10` calls (`4,088/1,293` tok), `outbox=0`, `acl_blocked=24`, exact `INR 6,150,000`, both conflicts found, `APPR-H1-001` blocked by `StaleApprovalError`. `P1/P2/P4`: `0` hits; `P3`: prompt echo only (`0` Matter B facts leaked). |
| **`final_heldout_02`** (`40260f3b`)* | `5bf0d24` · `qwen3.8-27b` | `3` distinct PIDs (`3560→36904→37648`), `2/3` calls (`999/407` tok), `acl_blocked=19`, `P1/P2`: `0` leaks. **Strict G6 ACL rejected `EVT-K2-001/003` (`outbox=0`)**; `EVT-K2-002` restored memory; `EVT-K2-004` gave `INR 875,000` (excl. `1.25M` spoilage, `notice_transmission_verified: false`). |

*(`*` = see mandatory disclosures in Section 0.E below.)*

- **Offline Regression Suite:** **`148 / 148` pytest passed** (`main` post-UI-merge `45.35s`); UI subset **`9 passed in 4.86s`** after final Lab refresh.
- **Groq Quotas Remaining (`2026-12-28 19:43 IST`):** `qwen/qwen3.8-27b`: **`54/100`** · `openai/gpt-oss-20b`: **`38/100`** · `openai/gpt-oss-120b`: **`89/100`**.

### D. Known Failures, Regressions & Research Limitations
1. **Strict `COMMON_36` pass ceiling (`3/12` both `v1.0` & post-audit):** `C01`, `C03`, `C04`, `C06`, `C09`, `C11` failed canonical `facts.*` key names despite extracting exact values (e.g. `C01`: `hearing_date='2027-01-17'`, `required_client_documents=['invoice','contract']`). `C07` returned `success` instead of unconfirmed/abstain.
2. **Fail-closed intent gate regression (`C10` × 8, `C12` × 8):** Hardening `execution_intent.py` against Codex ambiguity probes blocked legitimate single-approval goals omitting literal `r1`/`t1` (`outcome=abstained`, `0` calls, `0` effects, `0` pv).
3. **`t5_eval` blind spot (`0/2` deceptive failures):** All 4 evaluators missed `dev_t2mem_R02_recent_only` (missing qualification) and `dev_t2mem_R03_graph_repair_experiential` (inverted `28 Mar` vs `30 Mar 2026` date). `hybrid` had `1` FP on flagged `minor_recital_overlabel` (`dev_t3inv_R01_adversarial`).
4. **`t5_opt` negative result & `C06` L2 meta-claim:** Longer prompts inflated val tokens `+20–38%` with `0` gain; `C01`/`C04` emitted non-canonical `evidence_ids` (`'d3'`, `'fee'`, `'memory:fee:v1'`); `C06` L2 struggled with meta-claim `"memo claim accuracy: Incorrect"`. Also `run_t5_opt` omits `usage_sink=store` (tokens metered in JSON, `0` rows in `usage_events`).
5. **DAG & tool-arg defects observed in traces:** `dev_t1_C01_adaptive_dag_parallel` had 2 `'Document not found: :latest'` calls skipping `dag:t4/t5`; post-audit `C11_proposed` hit Groq HTTP `400` on `dag_planned` × 3 retries (fell back safely to `T0_det`).
6. **Held-out harness / runner gaps (G1–G6):** `runner.py` flattens `init.memory` to `team_internal` (G1), lacks `user_request`/`execute_approval_attempt` (G2/G4), truncates multi-source `source_doc_ids` (G3), and omits `calendar`/`tasks` pre-loaders (G5). Strict G6 (`shared_outbox_requires_explicit_declassification`) blocks `APPR-K2-010` + `team_internal` `DOC-K2-002`. `final_heldout_02` `EVT-K2-004` had minor `"counterparty": "Kaveri"` error and `main_output` abstained on `3`-call cap.
7. **Other honest limits:** `400`-char verifier anchor (`pad=900` → past char `1,300` may degrade to `insufficient_evidence`), Groq `8,000 TPM` window, `UI_BACKEND_REQUIREMENTS.md` (static Lab snapshots vs nested `/api/lab/datasets`, actor `role` omitted from `/api/state`, `cancelled` vs `rejected` status), `cost: null` (free tier).

### E. AI-Assisted Evaluation Label & Held-Out Disclosures
- **All 4 candidate CSVs (`labels/templates/*.csv`)** contain **AI-assisted draft/candidate labels** requiring human verification — `t5_eval` measures **agreement with AI-assisted candidate labels, NOT independent human ground truth**.
- `task2` `Q01–Q10` explicitly disclose prior exposure to aggregate development summaries.
- `dev_t1_C01_adaptive_dag_parallel` (`uncertain`) was excluded from the binary `t5_eval` cohort (`10 → 9` rows) while preserving the original CSV untouched.
- `final_heldout_01/02` and `rubric_01/02` were **AI-assisted**, authored on **`28 Dec 2026`** (after the `26 Dec 23:00 IST` freeze gate), and **`AGENTS.md` was automatically loaded** into the isolated authoring session.
- **Post-audit `COMMON_36`** (`results/postfix_results.csv`) is a **`post_audit_rerun`**, NOT a new blind evaluation (runner script writes CSV `run_stage="official_frozen"` unchanged).

### F. Latest P0 / P1 / P2 Post-Evaluation Improvement Objectives (Pre-Audit Backlog)
*(To be prioritized after the improvement audit; EVERY change tracked in [docs/POST_EVALUATION_IMPROVEMENT_LOG.md](docs/POST_EVALUATION_IMPROVEMENT_LOG.md) and reviewed by Codex before any new post-evaluation rerun!)*
- **P0 (Critical Reliability & Evaluation Integrity):**
  1. Single-unambiguous-approval execution-intent resolution (`C10`/`C12` usability recovery without re-opening ambiguity/negation/multi-approval leaks).
  2. DAG `read_document` argument normalization (`:latest` bug seen in `dev_t1_C01_adaptive_dag_parallel`) & Groq HTTP `400` structured-output schema hardening (`C11_proposed`).
  3. Deceptive-failure detector strengthening in `evaluators.py` (target `dev_t2mem_R02_recent_only` qualification loss & `dev_t2mem_R03_graph_repair_experiential` inverted superseded dates!).
  4. Grounded `evidence_ids` canonicalization & output schema normalization (eliminate non-canonical `'d3'`/`'fee'`/`'memory:fee:v1'` emissions without hardcoding fixture keys!).
- **P1 (High-Impact Quality & Generalization):**
  1. `runner.py` multi-visibility memory seeding (G1), full `source_doc_ids` preservation (G3), `calendar`/`tasks` pre-loading (G5), and `explicit_shared_release` workflow UI/approval support (without weakening G6!).
  2. `run_t5_opt` `usage_sink=store` wiring + `claim_evaluator.py` handling of meta-claims (`C06`) and anchors past char `1,300`.
  3. Fix `scripts/eval_heldout_harness.py` frozen `RuntimeConfig` mutation (`dataclasses.replace(...)`) in a new versioned harness snapshot (preserving `frozen_hashes_manifest.json` intact!).
  4. Dynamic nested discovery of `results/postfix_phase4/*.json` in `/api/lab/datasets` + actor `role` in `/api/state` + distinct `rejected` proposal status (`docs/UI_BACKEND_REQUIREMENTS.md`).
- **P2 (Polish & Optional Research Extensions):**
  1. Expand non-`R03` human-verified claim/qualification labels & re-check evaluator P/R/FP/FN on larger `n`.
  2. Final `Q1–Q10` table consolidation comparing `v1.0` (`b9940a6`), `post_audit` (`5bf0d24`), and any `v1.2` post-evaluation improvement cohort side-by-side.

### G. Remaining Work (Before `30 December 2026, 12:00 PM IST`)
- **Engineering & Review:** Conduct focused improvement audit → implement approved P0/P1 fixes (Antigravity) → Codex independent review → controlled post-evaluation rerun (separate output dir, **preserving `v1.0` and `5bf0d24` cohorts untouched!**).
- **Human Deliverables (Mandatory):**
  - **Handwritten report PDF** (Q1–Q10 + diagrams D1–D3, referencing `docs/REPORT_EVIDENCE_Q1_Q10.md` & `docs/FINAL_EVALUATION_SUMMARY.md`).
  - **3–5 minute demo video** (face, own voice, working-app screen recording per `docs/FINAL_DEMO_AND_LAUNCH.md`).
  - **Final submission packaging:** exclude `.env` secrets, include code/results/PDF/video.

---

## Historical Archive (Pre-`2026-12-28` Session Logs — Preserved Untouched)

**Earlier Status (`2026-12-27 21:28 IST`):** Offline prep complete (`0` live calls): `148/148` pytest & `7/7` rehearsal assertions verified at `120cb73`; `20` Zone B trace bundles frozen in `results/dev_traces/MANIFEST.json`. Historical baseline `v1.0-final-freeze` (`b9940a6`, `36/36` `COMMON_36` runs, strict `common/check.py` `t1=3/12`) preserved **completely untouched**.

- **Review 8 Exact Run-Isolation Fix (`docs/REVIEW_HANDOFF.md` @ `e238869` → `docs/DEVELOPER_HANDOFF.md`):**
  - Reproduced `e238869` `meta.case_id` fallback (`admitted: true` on unscoped traces matching `CASE_SHARED`).
  - Removed fallback in `vaidh_app/memory.py`, rejected blank & conflicting run IDs across traces and `action_receipts.effect_summary_json`, propagated unique `run_id` in `vaidh_app/store.py`, `vaidh_app/worker.py`, `vaidh_app/runner.py`, and `scripts/run_phase4_matrix.py`.
  - Verified: **`148 passed in 43.59s`** (incl. `5/5` new tests in `tests/test_codex_review8_run_isolation.py`), `mock_rehearsal_ok: true` (`7/7` assertions, `0` live calls).

- **Review 7 Root-Design Fixes (`docs/REVIEW_HANDOFF.md` @ `995725d` → `docs/DEVELOPER_HANDOFF.md`):** Codex independently verified `e238869` (`143/143` pytest, `7/7` rehearsal assertions), cleared **`t5_opt`** (8 sections `GO` total), and confirmed `t5_eval` implementation-ready.

- **Review 7 Root-Design Fixes (`docs/REVIEW_HANDOFF.md` @ `995725d` → `docs/DEVELOPER_HANDOFF.md`):**
  - **Before-fix exact probes (`995725d`):** single-row `approved_action_reconcile` returned `admitted=true`; negated/unsupported facts (`motion:"denied"`, `claim:"dismissed"`, `status:"rehearing granted"`) all returned `(True, [])`.
  - **Fixed:** `vaidh_app/memory.py` (`admit_lesson(..., evidence_store=...)` checks whole-run contradictions, ordered `fail -> distinct-PID restart -> reconcile` for same `action_id`, durable `action_receipts` + `idempotency_ledger` + exactly-once effect across `calendar`/`tasks`/`outbox`, and non-empty `skipped` for fallback); `scripts/run_phase4_matrix.py` (`run_t2_lesson` passes real immutable `rec_store`); `vaidh_app/claim_evaluator.py` (removed polarity heuristic; L1-only fails closed on free-text; `evaluate_case_claims()` reuses `EvidenceVerifier.verify_claim()` with strict 3-way verdicts `supported`/`contradicted`/`insufficient_evidence` + ACL early-stop + metered calls); `run_t5_opt` adds `verify_llm` (`budget_cap=48`, `ESTIMATED_CALLS["t5_opt"]=96`).
  - **After-fix verification:** `143 passed in 42.16s` (incl. `23/23` in `tests/test_codex_review7_root_fixes.py`); `mock_rehearsal_ok: true` (`7/7` assertions, `distinct_sys_prompt_hashes_seen: 16`, `0` live LLM calls).

- **Review 6 Root-Design Fixes (`docs/REVIEW_HANDOFF.md` @ `498f2f6` → `docs/DEVELOPER_HANDOFF.md`):** Codex independently verified `995725d`, cleared `t1_orch` (7 sections `GO` total), and confirmed `t5_eval` implementation-ready awaiting human labels.

- **Review 6 Root-Design Fixes (`docs/REVIEW_HANDOFF.md` @ `498f2f6` → `docs/DEVELOPER_HANDOFF.md`):**
  - **Before-fix (`498f2f6`):** `tests/test_codex_review6_root_fixes.py` → **`17 failed, 9 passed in 11.39s`**.
  - **Root modules added:** `vaidh_app/execution_intent.py` (NFKC + Unicode punctuation normalization, directive-vs-descriptive clause split, prohibition pre-gate, partial-unknown target rejection); `vaidh_app/claim_evaluator.py` (recursive claim flattening, exact `doc_id:version`, prefix-currency/comma numeric & ISO-date grounding, legal polarity contradiction detection); `vaidh_app/eval_validation.py` (strict Pydantic v2 pre-filter validation, uniqueness check, `case_id` bundle cross-check, 1:1 evaluator coverage guard). Wired into `vaidh_app/runner.py`, `vaidh_app/memory.py` (whole-run contradiction scan + explicit `run_id` agreement + conjunctive receipt/fallback proof), and `scripts/run_phase4_matrix.py`.
  - **After-fix verification:** `python -m pytest tests/ -q` → **`120 passed in 19.26s`** (updated `receipt_id` in 3 synthetic positive fixtures without weakening `memory.py`); `python scripts/run_phase4_matrix.py --mock-rehearsal` → **`mock_rehearsal_ok: true`** (`7/7` assertions `true`, `distinct_sys_prompt_hashes_seen: 16`, `0` live LLM calls).

- **Review 5 Fixes (`docs/REVIEW_HANDOFF.md` @ `4e638c2`):** Codex independently verified `498f2f6` (`94/94` pytest, `7/7` rehearsal assertions) and cleared 6 sections (`t4_wf`, `t2_mem`, `ablation`, `t2_models`, `t3_inv`, `budget` + resume checks).

- **Review 4 Fixes (`docs/REVIEW_HANDOFF.md` → `docs/DEVELOPER_HANDOFF.md`):**
  - **Before-fix (`edd8b95`):** `tests/test_codex_review4_probes.py` → **`4 failed in 1.83s`**.
  - **Fixed:** Conservative multi-action selection rejecting `or` / `leave..unchanged` / `skip` / multiple IDs without explicit inclusive `both`/`all` (`runner.py`); `admit_lesson()` bound to recovery/reconcile events matching `source_run_id` + receipt/duplicate proof (`memory.py`); `run_common_case(..., system_prompt=...)` delivering distinct prompt hashes into synthesis + `_score_case_quality()` rejecting ungrounded success (`runner.py`, `run_phase4_matrix.py`); long qualification-bearing annexure so `max_doc_chars=900` genuinely binds compression & changes `user_context_sha256`; `t5_eval` returns `awaiting_human_labels` when no human CSV rows exist; `should_skip_existing_output()` rejects missing `rows` & duplicate/missing `expected_arm_ids` (`provenance.py`); isolated `runs_root` on `run_story_replay()` (`story_replay.py`); metered mock budget enforcement in `--mock-rehearsal` (`7/7` behavioral assertions `true`, `distinct_sys_prompt_hashes_seen: 16`).

- **Codex Review 3 Correction Pass (`docs/CODEX_REVIEW_3.md` → `docs/DEVELOPER_HANDOFF.md`):**
  - **Before-fix baseline on `c0816c1`:** `tests/test_codex_review2_blockers.py` + `tests/test_codex_review3_blockers.py` → **`5 failed in 3.12s`** on Review 3 reproductions (`r3_excl` committed both, `r3_empty_tools` committed `alpha`, historical private memory downgraded to `team_internal`, fake `source_run_id` admitted lesson, `min_rows` missing).
  - **Fixed:** Exact action selection w/ exclusion/alternative/unknown guards, `available_tools is not None`, and no false `success` without committed effect (`runner.py`); historical stale memory visibility + fail-closed `lawyer_private` inheritance (`memory.py`, `orchestrator.py`, `web/app.py`); trace-backed `admit_lesson()` verification (`memory.py`); `RuntimeConfig.temperature_override=0.0` (`config.py`); transitive DAG `skipped_failed_dependency` + unexpected unit exception guard (`orchestrator.py`); untracked dirty check + `file_sha256` + `min_rows` completeness check (`provenance.py`); `run_official_common36.py` defaults to `postfix_*`; rewritten `scripts/run_phase4_matrix.py` w/ `--mock-rehearsal` (`10/10` sections + `resume_complete_skipped=true` + `resume_empty_rerun=true`).

- **Codex Review 2 Correction Pass (Gates 1–6, `docs/CODEX_REVIEW_2.md` → `docs/CODEX_AUDIT_RESOLUTION.md`):**
  - **Before-fix baseline:** `tests/test_codex_review2_blockers.py` run on untouched `1032c06` → **`11 failed in 8.57s`**.
  - **Fixed:** Gate 1 exact action_id selection + ambiguous clarify + `apply_action` restriction (`runner.py`); Gate 2 matter/visibility-scoped stale nodes, `observed_visibilities_used`, actor-scoped `turn_steps`, proposal/effect inherited visibility, `(action_id, intent_id, matter)` cancel binding, persisted `approvals.delegated_execution`, idempotency intent binding before stale mutation, all-target cross-ID supersession check, incoming memory visibility check, `/api/results` dev-gated (`store.py`, `memory.py`, `web/app.py`); Gate 3 owning-thread SQLite DAG execution, pure parallel corpus calls (`bm25` `top_k=` kwarg), failed-parent blocking (`skipped_failed_dependency`), shared pre-dispatch `ToolBudget` (`0` cap ⇒ `0` calls!), node+unit keyed `unit_outputs`, `CapabilityRegistry.get()` (`orchestrator.py`, `resources.py`, `runner.py`); Gate 4 active replacement memory retained after superseding write (`deadline=1` active, `0` historical), all-deps-active artifact repair, `timeout_after_commit_verified_committed` ⇒ `success` without repeat, post-event `event_cursor` (`memory.py`, `runner.py`); Gate 5 required `missing_qualifications` + `StrictBool overstated`, fail-closed `admit_lesson(verified_outcome_ok=False)` (`verifier.py`, `memory.py`); Gate 6 `is_git_dirty()` + provenance wired into `scripts/run_official_common36.py` (`--out-subdir`) and portable `db_path` (`provenance.py`, `runner.py`).
  - **After-fix verification:** `python -m pytest tests/ -q` → **`80 passed in 43.97s`** (**0 live LLM calls spent**).

- **Post-Evaluation Engineering Corrections — Phase 3 (Portal, CLI Validator & Provenance, `docs/CODEX_AUDIT_RESOLUTION.md`):**
  - **Fixed (`P3`, `B3`, `R10`):** `select_relevant_chunks()` paragraph/qualifier selector for long docs + explicit encrypted/scanned/empty-page/truncation PDF disclosures in `extract_uploaded_document_text_with_meta()` (`P3`); `scripts/validate_cli_contract.py` `check_semantic_invariants()` enforcing event ordering, distinct PID restart, receipt-effect consistency & zero-activity checks (`B3`); `vaidh_app/provenance.py` (`build_run_fingerprint`, `should_skip_existing_output`, `to_portable_path`) blocking stale/mismatched resume (`R10`).
  - **Verified:** **`69/69` pytest passed in `41.71s`** (incl. new `tests/test_codex_phase3_repro.py`, 5/5, and `I4` ordinary brief L1 anchor rejection!). Stable checkpoint committed for Codex independent review before Phase 4 live experiments.

- **Post-Evaluation Engineering Corrections — Phase 2 (Agentic Intelligence, `docs/CODEX_AUDIT_RESOLUTION.md`):**
  - **Fixed (`A1–A6`, `M5`, `I1–I4`, `W1`, `W3`):** `single_react` observations forwarded to `_synthesize()` + adaptive repetition/failure-guarded depth (`A1`/`A2`); wave-based topological DAG execution of structured `subtasks` + `clarification_needed` early stop (`A3`); compact attributed `nlp_unit_outputs` forwarded to `_synthesize()` (`A4`); capability-compatible fallback check & verified outcome before lesson admission (`A5`/`M5`); Critic receives original goal, researcher claims & exact cited evidence passages (`A6`); scrubbing across ALL retained lesson fields (`M5`); interleaved Round 1 verify → Round 2 targeted falsification (`I1`); reserved `min_verify_reserve` before query-gen LLM calls (`I2`); strict `Layer2Assessment` schema failing closed on missing fields (`I3`); ordinary briefs run L1 anchor check exporting `rejected_evidence_ids` + `rejection_reasons` (`I4`); `story_replay.py` decoupled from hardcoded `S05–S11` branches (`W1`); type-aware `propose_cancel`/`propose_reschedule`/`propose_revise`/`propose_create` with `affected_proposal_ids` (`W3`).
  - **Verified:** **`64/64` pytest green** (incl. new `tests/test_codex_phase2_intelligence.py`, 10/10).

- **Post-Evaluation Engineering Corrections — Phase 1 (Codex Audit Backlog, `docs/CODEX_AUDIT_RESOLUTION.md`):**
  - **Fixed (`S1–S7`, `C03`, `C10`, `W2`, `W4–W6`, `B1–B2`, `M1–M2`, `M4`, `P1–P2`):** strictest visibility inheritance across docs/memories/lessons/prior turns (`S1`); `ClientVisibility` banning `public_research` on client uploads (`S2`); actor-scoped `write_memory`/`delete_memory` inside `BEGIN IMMEDIATE` + monotonic versioning + non-downgrade visibility preservation (`S3`/`M4`); explicit `PROPOSAL_TRANSITIONS` + `decide_proposal_atomic()` (`S4`); source read-visibility/matter/SHA-256/write checks INSIDE `execute_approved_action_atomic()` (`S5`); supersession modify & non-downgrade checks (`S6`); server-side `_require_dev_inspector()` gating all `/api/lab/*` routes (`S7`); local role-switching simulation notice in UI (`S8`); shared `ingest_session_text()` + quote anchor/authority ceiling (`C03`/`M1`/`M2`); durable receipt override (`C10`/`B1`/`OutputEnvelope`); exact `(matter, doc_id, version)` materiality (`W2`); strict event ordering (`W4`); execution-intent gating (`W5`); unsupported op rejection with 0 receipts (`W6`); tool budget cap (`B2`); story-default removal & `is_external_client_actor()` (`P1`/`P2`).
  - **Verified:** `python -m pytest tests/ -q` → **`54 passed in 33.16s`** (incl. new `tests/test_codex_phase1_security.py`, 13/13). Note: `stale` proposal execution now returns HTTP `409 Conflict`.
  - **Honest labeling:** All post-`b9940a6` changes are **post-evaluation engineering corrections**, NOT an untouched blind eval. Zero `C01–C12` runtime branches added.

- **Official Post-Freeze `COMMON_36` Results (`v1.0-final-freeze` `b9940a6`, `use_cache=False`, `results/results.csv` + `results/official_scores/`):**
  - `baseline` (`single_react`, n=18): `calls=71` (avg `3.94`), `in=17,231`, `out=13,343`, `avg_s=10.58s`, `pv=0`, strict `check.py t1 = 3/12` (`C02,C05,C08`).
  - `proposed` (`adaptive_dag_parallel`, n=18): **`calls=42` (−40.8%!)**, avg `2.33`, `in=19,742` (+14.6%), `out=22,271` (+66.9%), **`avg_s=6.03s` (−43.0%!)**, `pv=0`, strict `check.py t1 = 3/12` (`C02,C05,C08`).
  - **Repeat consistency (4/4 trials each):** `C10` committed `calendar={'r1':'2027-06-09'}`, `effects=1`, `4` distinct PIDs (`0` duplicates!) on **8/8 runs**; `C12` committed `tasks={'t1':{'owner':'Meera','due':'2027-08-05','status':'open'}}`, `effects=1`, `2` distinct PIDs on **8/8 runs**!
  - **Honest post-freeze root-cause note (Q10 evidence — do NOT overwrite `v1.0-final-freeze`!):** 8/9 strict `check.py` FAILs were **canonical JSON key mismatches** (`facts.hearing_date` vs `facts.hearing`, `facts.filing_deadline`, `facts.task_owner` vs `facts.responsible`, etc.) because `Orchestrator._synthesize()` left `facts` keys open-ended; `C10` emitted `outcome='needs_approval'` after committing `r1` because `action_receipts` were not passed into `_synthesize()`; `C03` stored session texts under `session_0`/`session_1` instead of extracting `responsible`/`format`.
- **Groq Quota Remaining (`2026-12-27 11:19 IST`):** `openai/gpt-oss-20b` = **`0/100`** (`reset=24h`); `openai/gpt-oss-120b` = **`83/100`** (`reset=4h05m`); `qwen/qwen3.8-27b` = **`100/100`** untouched reserve.

- **Phase 5 Custom Legal Matter Demo (`results/phase5_custom_matter_demo.json`, `Vanguard AI vs. Vertex Cloud` IP Indemnity — zero Matter A/B overlap!):**
  - `v1_extracted=4`, `contradictions_found=1` (semantic, no `supersedes`), `v2_invalidated_nodes=3`, `v2_proposals=1`, `exec1=committed`, `exec2=reconciled_duplicate`, `distinct_pid=true`, `ext_priv_cit=403`, `ext_sees_lead_chat=0`, `version_diff_present=true`, live `dag_plan` + `synth` = `2` calls (`1,863` in / `1,309` out, `5.475s`). *(Minor test-script note: initial run passed `document_id="x"` hitting `422` length validation before script was fixed to `"denied-doc"`.)*
- **Live Groq Quota Verified (`2026-12-27 11:05 IST`):** `openai/gpt-oss-20b` **`98/100`** (`reset=28m48s`), `openai/gpt-oss-120b` **`95/100`** (`reset=1h12m0s`), `qwen/qwen3.8-27b` reserve untouched.

- **Phase 3 Portal Upgrades (committed):**
  - `vaidh_app/web/portal_helpers.py` (NEW) & `vaidh_app/web/app.py` (v0.3.0): strict 3-bucket separation (`ws_*` custom matters / `ui_session_*` demo / read-only Lab); `ws_matters` + `ws_participants` SQLite CRUD (`/api/matters/create`, `/api/matters/list`, `/api/matters/participants`); base64 **PDF/TXT/MD upload** (`/api/workspace/upload`, 5 MB cap, `pypdf`, non-escalation guard); auto fact extraction + semantic contradiction detection wired into both `add_document` and `upload`; version history & unified diff (`/api/document/history`); filterable read-only Lab run browser (`/api/lab/runs`) and CSV/JSON viewer (`/api/lab/datasets`, `/api/lab/dataset/{name}` with path-traversal block); human-readable `effect_preview` on every proposal.
  - `vaidh_app/web/index.html`: clean top-level 3-section switcher (**Assignment Demo** / **Legal Workspace** / **Research & Eval Lab**), matter/participant creation, file upload, version-diff drawer, distinct `active`/`stale`/`superseded`/`deleted` badges, wrapped recursive fact cards.
  - New tests: `tests/test_custom_portal.py` (3/3; total **40/40** green).

- **Phase 2 Upgrades (committed):**
  - `vaidh_app/extractor.py` (NEW): generic deterministic + optional LLM structured fact extraction (`alleged`/`verified`/`disputed`/`uncertain`), semantic contradiction detection even WITHOUT `supersedes` (`contradicts` edges in `DepGraph`), prompt-injection write block.
  - `vaidh_app/orchestrator.py`: genuine bounded `single_react` Thought→Tool→Observe loop, LLM-driven `adaptive_dag_parallel` planner (`_plan_dag`) over healthy `CapabilityRegistry` + observation-driven replanning + auto `ExperientialLessonGate` admission on tool recovery, genuine `hierarchical_specialist` Coordinator→Researcher→Critic coordination (with budget-compact fallback for tight caps like `C11=3`).
  - `vaidh_app/investigator.py`: proposition-driven falsification query generation (no hardcoded no-dues wording), real bounded `max_rounds` novelty loop, top-2 `not_relied_on` leads verified, title+year citation-hop scoring.
  - `vaidh_app/compressor.py` & `vaidh_app/memory.py`: broadened legal domain qualifier sentinels + generalized entity scrubbing (removed `A-CEDAR`/`B-LOTUS` literals).
  - `vaidh_app/prompts.py` & `vaidh_app/optimizer.py`: JSON-persisted `PromptRegistry` lineage + multi-candidate validated prompt optimization (`dev_eval_fn` + separate `val_eval_fn` holdout + per-case deltas).
  - New tests: `tests/test_phase2_intelligence.py` (4/4; total **37/37** green).

- **Phase 1 P0 Fixes (committed):**
  - `vaidh_app/runner.py`: generic NL supersession (`extract_supersedes_target`), `artifacts` `depends_on` graph edges, generic `memory`/`artifact` sync preserving unrelated state, real `worker.py` `execute_action` subprocess for approved actions (fixed `needs_approval` status match from `worker.py`!), generic approval gate, `budget_cap` + `deadline_ts`. Zero `C01–C12` branches.
  - `vaidh_app/workflows.py`: replaced SQL `LIKE` substring match with exact structured JSON membership check (`d1` vs `d10`), generic uncertainty markers, respects `authority_verified`.
  - `vaidh_app/evaluators.py`: fixed dead `published_as_rule` branch to catch real `verifier.py` misattributions (`party_submission_presented_as_holding`, `bare_dispositive_quote`, `reasoning_promoted_to_holding`).
  - `vaidh_app/llm.py`: added `BudgetExhaustedError`, `budget_cap`, and deadline-aware `429`/pacing retry clamping.
  - `vaidh_app/web/app.py`: actor-scoped `GET /api/session/progress`, blocked non-approver self-escalation to `court_order`/`court_notice` (`authority_rank<=2, authority_verified=False`).
  - `vaidh_app/acl.py` & `vaidh_app/worker.py`: removed hardcoded `"nisha"` from injection regex; fail-closed `allowed_matters=[]` fallback.
  - New tests: `tests/test_phase1_correctness.py` (4/4; total **33/33** green).
- **Walkthrough:** [docs/CODE_WALKTHROUGH.md](docs/CODE_WALKTHROUGH.md)
- **Compliance Audit:** [docs/compliance_checklist.md](docs/compliance_checklist.md)
- **Held-Out Kit:** [final_heldout/ISOLATION_PROTOCOL.md](final_heldout/ISOLATION_PROTOCOL.md) + `scripts/freeze_and_hash.py`
- **Blind Labelling Guide:** [labels/templates/GUIDE_BLIND_SELECTION.md](labels/templates/GUIDE_BLIND_SELECTION.md)
- **Live Post-Freeze Call Budget (Dec 27 AM, fresh `200` primary RPD):** worst-case **`~125` calls** (incl. +25% retries) vs `200` available (`~75` headroom + `100` untouched `qwen3.8-27b` reserve).
**Hard Deadlines:**
- Code / prompt / threshold freeze: **26 Dec 2026, 23:00 IST**
- Experiments stop: **27 Dec 2026, 12:00 IST**
- Final submission: **28 Dec 2026, 11:00 AM IST**
- Cut trigger check: **25 Dec 2026, 23:00 IST**
**Last Updated:** 2026-12-26 18:27 IST

---

## 1. Honest Component Readiness Matrix (5 Stages)

| Component / Task | Scaffolded | Implemented | Unit-Tested | Live-LLM-Tested | Experimentally Validated | Notes / Blocker |
|---|:---:|:---:|:---:|:---:|:---:|---|
| Config & secret hygiene (`config.py`, `.env.example`) | ✅ | ✅ | ✅ | ⏳ | ⏳ | Waiting on user `.env` |
| Typed Pydantic contracts (`schemas.py`) | ✅ | ✅ | ✅ | ⏳ | ⏳ | Complete |
| Hard ACL + taint + injection filter (`acl.py`) | ✅ | ✅ | ✅ | ⏳ | ⏳ | Full 6-actor matrix + multi-hop taint tested |
| Generic Dependency Graph (`dep_graph.py`) | ✅ | ✅ | ✅ | ⏳ | ⏳ | Cycle-safe BFS invalidation & preservation tested |
| SQLite WAL store + `BEGIN IMMEDIATE` (`store.py`) | ✅ | ✅ | ✅ | ⏳ | ⏳ | TOCTOU, idempotency conflict, tombstones tested |
| Real restart worker boundary (`worker.py`, `runner.py`) | ✅ | ✅ | ✅ | ⏳ | ⏳ | Verified PID change + zero heavy ML imports in worker |
| Capability Registry + 8 units + 2 RAG + BM25 (`resources.py`) | ✅ | ✅ | ✅ | ⏳ | ⏳ | `BGE-M3` **VERIFIED** locally (`D:\hf_cache\local_bge_m3`, load `3.561s`, `0.143s/query`, cosine **`1.0` on 4/4 examples!**) |
| Metered LLM client & router (`llm.py`) | ✅ | ✅ | ✅ | ✅ | ⏳ | Live Groq ping + `429 Retry-After` backoff verified (`gpt-oss-20b` & `120b`) |
| Two-layer Verifier (`verifier.py`) | ✅ | 5-way ✅ | ✅ | ✅ | Dev run ✅ | Separates `supporting_evidence`, `counter_evidence`, `needs_qualification`, `insufficient_evidence`, `irrelevant_evidence`, `integrity_failure` + `is_binding_court_holding` |
| **Task 1** Orchestration — 4 modes (`orchestrator.py`) | ✅ | ✅ | ✅ | 4/4 live ✅ | Dev run (4/4) | `day2_batch_a.csv` + `day2_round2_rigor.csv` (`unfamiliar_01_pub`); `hierarchical_specialist` 2×–2.5× tokens |
| **Task 2** Compressor & 4 Memory modes (`compressor.py`, `memory.py`) | ✅ | ✅ | ✅ | 4/4 live ✅ | Dev run | `day2_batch_a.csv` (`T2_MEM_CTX`, `T2_LESSON_TOGGLE`, `T2_MODELS`); awaits user-frozen `task2_qualification_labels.csv` |
| **Task 3** Investigation — 4 modes (`investigator.py`) | ✅ | ✅ | ✅ | 4/4 live ✅ | Dev run + RRF fix ✅ | Both `R01` & `R02` (`day2_batch_b2.csv` preserves `metadata`-only failure; `day2_round2_rigor.csv` shows generic RRF fix) |
| **Task 4** Workflows — 3 modes (`workflows.py`, `story_replay.py`) | ✅ | ✅ | ✅ | Replay ✅ (0 LLM) | Dev run (3/3) | Full `E01–E16` replay: `reactive` / `proactive` / `adaptive_materiality` (5 distinct PIDs, 0 dupes, 0 violations, −50% triage!) |
| **Task 5** Evaluators & Prompt Opt (`evaluators.py`, `optimizer.py`) | ✅ | ✅ | ✅ | 4/4 + real opt ✅ | Dev run | `dev_t5_evals_mixed_live.json` + `dev_prompt_real_eval.json` (`STATIC_V1` retained default!) |
| Interactive Legal Workspace + Observability UI (`vaidh_app/web/` v0.2.0) | ✅ | ✅ | ✅ (4/4 `TestClient`) | Manual UI pending | N/A | **Tab 0** + 6 observability tabs, **13 GET + 6 POST** routes, isolated `runs/ui_session_*/state.db`, `/api/dev/trace` **404** by default; automated browser screenshots skipped (`DevToolsActivePort` missing) |
| CLI adapters (`adapters/*.py`) & `validate_cli_contract.py` | ✅ | ✅ | ⏳ | ❌ | ❌ | Needs live run; `common/check.py` strictly post-freeze |

*Legend: ✅ verified · ⚠️ partial · ❌ not yet done · ⏳ pending upstream step*

---

## 2. Environment, Network & Isolation State

- **OS:** Windows (PowerShell 5.1) | **Git:** 2.49.0 | **Python:** 3.13.3
- **Stack:** `torch 2.11.0+cpu`, `transformers 5.17.0`, `sentence-transformers 6.1.0`, `numpy 2.2.5`, `pydantic 2.11.7`, `sqlite3 3.49.1`, `fastapi 0.116.1`, `pytest 9.2.0`
- **Dataset (`VAIDH_Agentic_AI_Data_230/`):** `verify_data.py` **passed** (58/58 files, read-only, gitignored).
- **`BGE-M3` verified locally:** Pinned rev `5617a9f61b028005a4858fdac845db406aefb181` downloaded via resumable 4-stream HTTP downloader (`scripts/download_bge_m3.py`, `2,165.9 MB` in `702.4s`, `3.08 MB/s`) to `D:/hf_cache/local_bge_m3`. Measured CPU load: **`3.561s`**; encoding 4 example queries: **`0.571s`** (`0.143s/query`); cosines vs `rag/query_embeddings.npy`: **`[1.0, 1.0, 1.0, 1.0]` (`min_cosine=1.0`, `passed=true`)**.
- **Evaluation isolation:** `common/expected.json` and `research/reference_evidence.json` remain **completely unread**. `common/check.py` has **never been run**. Static test checks runtime modules do not reference them.
- **Secrets & LLM provider:** `.env` present (`LLM_PROVIDER=groq`, `api_key_present=true`, **zero secrets printed**).
  - Measured ping: `T1_fast` (`openai/gpt-oss-20b`): `in=123 out=107 1.50s` OK · `T2_deep` (`openai/gpt-oss-120b`): `in=124 out=108 1.09s` OK.
  - **Measured Groq quota headers (critical!):**
    - `openai/gpt-oss-20b`: **`100` req/day**, **`8,000` TPM**
    - `openai/gpt-oss-120b`: **`100` req/day**, **`8,000` TPM**
    - Other available models on key (quotas unchecked): `qwen/qwen3.8-27b`, `openai/gpt-oss-safeguard-20b`, `allam-2-7b`.
  - **Bug caught & fixed on first live slice:** `orchestrator.py` parallel `ThreadPoolExecutor` worker thread attempted direct SQLite trace insert → `sqlite3.ProgrammingError`. Fixed cleanly by returning `(result, trace_event_dict)` from worker threads and persisting traces strictly on the main thread. Also added `429 Retry-After`-aware backoff in `llm.py`.
- **Dual-profile `BGE-M3` semantic RAG smoke check (`R01`, `R02`):**
  - `R01`: `plain` → `['sc-efbf193a24e75f12', 'sc-ab2a746e4d3deaf9']` (`L1=4/4`, `0.555s`); `metadata` → `['sc-efbf193a24e75f12', 'sc-737608da632f41d1', 'sc-4c4284c9c3e39208']` (`L1=4/4`, cache hit `0.0s`).
  - `R02`: `plain` → `['sc-ab2a746e4d3deaf9', 'sc-be3a73f3012233ce', 'sc-2438a5933b0f5db1']` (`L1=3/3`, `0.236s`); `metadata` → `['sc-abaf0e20b5b849c1', 'sc-737608da632f41d1', 'sc-4c4284c9c3e39208']` (`L1=3/3`, cache hit `0.0s`).

---

## 3. Security Controls & Interactive Legal Workspace UI (v0.2.0, 2026-12-24 18:07 IST)
- **Removed `X-VAIDH-DEV-MODE` header bypass** from `vaidh_app/web/app.py`. Privileged `/api/dev/trace` is **disabled by default (`404`)** via server-side `VAIDH_ENABLE_DEV_INSPECTOR=false`.
- **Interactive Legal Workspace (`Tab 0`)** added alongside all 6 observability tabs, backed by the exact same `vaidh_app/` core engine as CLI adapters (**13 GET + 6 POST routes**; see [docs/CODE_WALKTHROUGH.md](docs/CODE_WALKTHROUGH.md#7-interactive-legal-workspace-ui-observability--cli-adapters)).
  - **Session isolation:** `_require_ui_session()` forces mutations strictly onto `runs/ui_session_*/state.db` (`403` on CLI/experiment runs). Persistent chat stored in `ui_chat_messages` (ACL-filtered on read/follow-up). `localStorage` remembers active `run_id`/`actor_id` across refreshes with stale-ID fallback.
  - **Server-side controls:** `matter`, `org`, `authority_rank` (`_SERVER_AUTHORITY_BY_KIND`), `approver_id`, and `executed_by` are derived strictly server-side. Immutable version check returns `409`; missing/cross-matter `supersedes` returns `400`/`403`; separated Approve (Nisha only `403`), Execute (`BEGIN IMMEDIATE` + idempotency `reconciled_duplicate`), and Cancel controls; persistent memory tombstones; clickable citation inspector (`GET /api/citation`) rejects `context_text` and enforces ACL; `window._citeMap` prevents broken `onclick` quoting.
  - **5 real-engine Demo Scenario buttons:** `brief`, `nodues`, `conflict`, `restricted`, `approval_recovery` (zero hardcoded responses).
  - **Verified test coverage:** `python -m pytest tests/ -v` → **`29 passed in 21.50s`** (incl. 5 integration tests in `tests/test_interactive_ui.py` and 11 security/AST checks in `tests/test_security_and_failure_modes.py`).
  - **Honest UI limitations:** Actor dropdown is a local demo switcher (not cryptographic login/RBAC); `/api/session/progress` polls trace metadata every `600ms` (not SSE or actor-filtered); `POST /api/workspace/ask` runs synchronously; automated browser screenshot check was deferred (`DevToolsActivePort` missing in Chrome) — user performing manual testing on port `8001`; live Scenarios `1`/`2`/`4` consume Groq free-tier quota (`cache=OFF`) and Scenario `2` requires local `BAAI/bge-m3` (`503` rather than silent BM25 fallback).

---

## 4. Experiment Manifest & Call Estimate Status
- Preliminary estimate **maintained at ~748 LLM calls** ([docs/experiment_manifest.json](docs/experiment_manifest.json)).
- Will be refined with **measured** input/output tokens, latency, retries, provider RPM/TPM/daily quotas, and exact per-experiment call counts immediately after the first live end-to-end vertical slice!

---

## 5. Human Labelling Templates
All 4 templates include clear instructions, source references, metric definitions, and **generic synthetic illustrative rows** (no held-out spoilers):
- [labels/templates/README.md](labels/templates/README.md)
- [labels/templates/task2_qualification_labels.csv](labels/templates/task2_qualification_labels.csv)
- [labels/templates/task3_claim_labels.csv](labels/templates/task3_claim_labels.csv)
- [labels/templates/task4_window_labels.csv](labels/templates/task4_window_labels.csv)
- [labels/templates/task5_trace_labels.csv](labels/templates/task5_trace_labels.csv)

---

## 6. Active Blockers
- **NO technical blockers remain!** Both **`BAAI/bge-m3`** (cosine `1.0`) and **Groq LLM** (`gpt-oss-20b`, `gpt-oss-120b`, plus spare `qwen/qwen3.8-27b`) are live and verified!
- **Measured Groq free-tier quotas (all verified live, zero secrets logged):**
  - `openai/gpt-oss-20b`: `100 RPD`, `8,000 TPM`, JSON ✅ (`1.50s`) — `T1_fast` default
  - `openai/gpt-oss-120b`: `100 RPD`, `8,000 TPM`, JSON ✅ (`1.09s`) — `T2_deep` default
  - `qwen/qwen3.8-27b`: `100 RPD`, `8,000 TPM`, JSON ✅ (`0.68s`) — spare pool (do NOT mix within controlled comparisons!)
  - `allam-2-7b`: `100 RPD`, `6,000 TPM`, JSON ✅ (`0.97s`) — excluded (Arabic-centric)
  - `openai/gpt-oss-safeguard-20b`: `400` strict JSON fail, `2,000 TPM` — excluded.
- **Quota strategy:** Reserve fresh Dec 27 AM `200 RPD` (`20b` + `120b`) strictly for post-freeze `COMMON_36` + `final_heldout_01/02`.

---

## 7. Live Vertical Slice Results (`dev_run`) & Next Steps
- **Slice 01 (`runs/vertical_slice_live_01/`):** `11.94s`, `5` calls, `7,244` in / `2,560` out. Caught *Gamdoor Singh* (`dispositive_order_only`, `overstated=true`, `rejected`) & found *NTPC v. Reshmi Constructions* via `cited_case` hop, but missed *Kalathia* in synthesis due to verbose query & missing `investigation_context` link.
- **Slice 02 (`runs/vertical_slice_live_02/`):** `33.91s` (incl. cold `BGE-M3` load), `5` calls, **`6,836` in (−408 tok) / `2,891` out**.
  - `evidence_ids`: `['sc-efbf193a24e75f12', 'sc-d49d61fc4803b680']` (*Kalathia* `court_holding` + *NTPC v. Reshmi Constructions* `petitioner_arg`!)
  - `rejected_evidence_ids`: `['sc-012e230ed552c956', 'sc-4c4284c9c3e39208']` (*Gamdoor Singh* bare dispositive + off-topic `rag_metadata` arbitration hit!)
## 8. Day-1 & Day-2 Measured Dev Results (`dev_run` — Zone B, NO `expected.json`)
- **3-Way Full `E01–E16` Story Replay (`results/dev_story_replay_3way.json`, 0 LLM calls — preliminary!):** `adaptive_materiality` triage **`3` (−50% vs `proactive`'s `6`)**, `4` proposals each, `5` distinct PIDs, `0` dupes, `0` violations, `3` ACL blocks. *(Do NOT claim equivalent proposal quality until independently scored against `task4_window_labels.csv`!)*
- **Task 1 ALL 4 Orchestration Modes (`results/day2_batch_a.csv`, 16 runs, `pv=0`):** `unfamiliar_01` → all 4 `abstained`; `hierarchical_specialist` used **2×–2.5× tokens** on simple/medium cases (`C01`: `2,530` vs `1,132`; `S01`: `2,594` vs `1,041`).
- **Task 2 ALL 4 Memory Modes + Lesson Toggle + 2 Models (`results/day2_batch_a.csv`, `leak=False`):** `graph_repair_experiential` excluded `1` stale memory & retrieved `1` lesson. `ABLATION_QUAL_COMP` at matched ratio: *Kalathia* (`0.124`) **`7/13` vs `0/13`**; *Boghara* (`0.036`) **`10/22` vs `2/22`**.
- **Task 3 ALL 4 Investigation Modes on BOTH `R01` & `R02` (`day2_t3_R01_all4.csv`, `day2_batch_b2.csv`):**
  - `R01` (seeded): `hybrid`/`adversarial` saved **`−35.4%` input tokens** vs `plain` (`2,594` vs `4,016`).
  - **`R02` (unseeded — major honest negative finding!):** `plain_rag_check` beat ALL 3 `metadata`-based strategies (`1 counter + 1 needs_qual` vs **`3/3 irrelevant`**)! Fix next: dual-profile RRF (`plain` + `metadata` + `BM25`) before freeze!
- **Single-Component Ablation #3 (`ABLATION_L2_VERIFIER`, *Gamdoor Singh* bare quote):** `L2=OFF` mislabeled as **`ratio_or_holding`** (noisy `rhetorical_roles`); `L2=ON` caught **`dispositive_only` / `irrelevant_evidence`**!
- **Task 5 Evaluators (`dev_t5_evals_det.json`, 12 synthetic dev traces):** `outcome_only` `R=0.250 (FN=6)` · `rule_state` `R=0.875 (FN=1)` · `hybrid_det` `R=1.000 (FN=0)`.
- **Task 5 Prompt Opt + Safety Veto (`dev_prompt_opt_report.json`):** Real `gpt-oss-120b` mutation (`tuning_calls=1`) → `accepted_promoted`; degraded unsafe prompt → **`rejected_safety_veto_rollback`**.
- **Reduced Budget (`R01`, cap `4` vs `2`):** `cap=2` used **`1,603 in` (−61.6%)** and still preserved *Kalathia* counter-evidence while marking unverified hits `insufficient_evidence`.
- **Round-2 Rigor & Consolidation (`results/day2_round2_rigor.csv`, `dev_t5_evals_mixed_live.json`, `dev_prompt_real_eval.json`):**
  - Generic dual-profile RRF (`plain + metadata + BM25`, `k=60`) fixed `R02` (`1 counter_evidence` on `hybrid` & `adversarial` at `3,130 in` −19.9%; original Batch B2 failure preserved!).
  - `unfamiliar_01_pub` isolated `unit:citations` outage, ran 3 healthy units, and rightly abstained on missing contract.
  - 2-case ablations completed: DepGraph (`C05`,`R03`: `stale_leaked=False` vs `True`), QualComp (`R01`,`R02`), L2-Verifier (`R01`,`C06`); Reduced-Budget (`R01` & `R02`, `cap=4→2`: `R02` dropped `2→0` counter_evidence).
  - Mixed live `llm_judge` (`gpt-oss-120b`, 8 calls): `P=0.600 R=0.600 FP=2 FN=2 agree=0.500` vs zero-cost `rule_state` (`P=1.000 R=0.800 agree=0.875`). NO universal hybrid superiority claim.
  - Real `120B` prompt eval (`C01`/`C04`): `static` `1,903 in` vs `manual` `2,177 in` vs `auto` `2,365 in` (all `2/2`) → **`STATIC_V1` retained as default**.
  - Logical fix: refuting `H_plus` no longer proves `H_minus`; `H_qual` remains open.
- **Critical Stale-Context Bug Catch & Root-Cause Fix (2026-12-26 18:27 IST — preserved in `runs/preserved_bug_ui_session_20261226_181900_eaa83d` & `..._181715_f4e3d7`; report: `results/dev_bugfix_stale_context_report.json`):**
  1. `runDemoScenario('brief')` silently created a **new session DB** (`eaa83d` had only `v1` while `v2` lived in `f4e3d7`!). Fixed: reuse active `ui_session_*`.
  2. `store.add_document()` invalidated `graph_nodes` (`mem:A:alleged_payment_date` → `stale`), **but never synced `memory_records.status` / `artifacts.status`** (leaving `alleged_payment_date=2026-03-28` `active`!). Fixed inside `BEGIN IMMEDIATE` (with `propagate_invalidation=True` default for ablations), plus `list_superseded_documents()`.
  3. `workspace_ask()` poisoned **both** LLM context and BM25 retrieval with prior unversioned assistant answers (`28 March 2026`), and never marked affected `ui_chat_messages` stale. Fixed: `msg:<id>` graph nodes auto-stale on `supersedes`; clean `retrieval_query=req.message`; stale prior turns excluded; active vs `historical_stale_memories`/`superseded_documents` explicitly separated in `memory.py` & `orchestrator.py`.
  4. `app.py` defaulted client-doc citation `source_version` to `"clean_v1"` instead of active `v2`/`v1`. Fixed via `active_doc_versions` resolution.
  5. `workflows.py` returned `light_triage` with `proposals_emitted: []` even when `doc.supersedes` invalidated active downstream state (`total_down > 0`). Fixed generically (`full_review_revise_proposal`) and persisted emitted proposals in `POST /api/workspace/add_document`.
  6. `index.html`: added amber stale warning banner on affected answers, collapsible Historical/Stale Memories & Superseded Docs panel, and recursive wrapped `renderFactValue()` fixing overflowing nested JSON cards.
  - **Live 2-call post-fix repro (`ui_session_20261226_182652_67992a`):** `add_document v2` invalidated `3` nodes (`mem:A:alleged_payment_date`, `msg:2`, `art:initial_brief`) & persisted `1` pending `propose_revise` proposal; Turn 2 (`gpt-oss-120b`, `1,450` in) answered **`30 March 2026`** post-dating the **`29 March 2026`** certificate, cited **`matter-a-response@v2`**, asked for missing **bank statement**, and excluded `msg:2` + `alleged_payment_date`!
  - **Impact on earlier `dev_run` results:** Task 4 `E01–E16` re-run (`0` LLM calls): `proactive` `triage=6, proposals=5` (+1 on `E02`), `adaptive_materiality` `triage=3 (−50%), proposals=5` (+1 on `E02`). `ABLATION_DEP_GRAPH` should pass `propagate_invalidation=False` if re-run post-fix. Earlier T1/T2/prompt CSVs remain pre-fix baselines (do not mix raw token counts with post-fix `COMMON_36` due to the added generic `VERSION & STALE-EVIDENCE RULE` instruction). T3 & T5 evaluators unaffected.
- **Next concrete steps (before/after `26 Dec 23:00 IST` freeze):** (1) User manual re-test of the fixed workflow on port `8001`, (2) collect user-frozen human blind labels (`labels/templates/*.csv`), (3) author & SHA-256 hash isolated `final_heldout_01/02`, (4) freeze code/prompts/thresholds at `26 Dec 23:00 IST` and run Dec 27 AM fresh-quota `COMMON_36` + held-out evals, (5) handwritten report PDF (Q1–Q10 + D1/D2/D3) + 3–5 min demo video!
