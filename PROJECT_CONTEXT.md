# PROJECT_CONTEXT.md — Living Project State

**Project:** IIT Kanpur Exploration Lab — VAIDH Agentic AI Developer Assignment
**Status:** **Consolidation phase COMPLETE — READY FOR `26 Dec 23:00 IST` CODE FREEZE** on engineering core (`24/24` pytest passing, `H_plus/H_minus` logical fix, `STATIC_V1` retained default, generic RRF, `5` distinct PIDs, server-side disabled dev routes, zero scoring-file leakage). Remaining items are human-blind labels, externally authored `final_heldout_01/02`, Dec 27 AM fresh-quota `COMMON_36` official runs, handwritten PDF, and 3–5 min demo video.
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
**Last Updated:** 2026-12-24 01:28 IST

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
| **Task 1** Orchestration — 4 modes (`orchestrator.py`) | ✅ | ✅ | ⚠️ | 2/4 live ✅ | Dev run (2/4) | `C01`/`C02` live (`0` violations); next: run all 4 modes on `S01`/`C01`/`C02`/unfamiliar |
| **Task 2** Compressor & 4 Memory modes (`compressor.py`, `memory.py`) | ✅ | ✅ | ✅ (det.) | ⚠️ | ❌ | Needs human-frozen `task2_qualification_labels.csv` + 4-way live runs + 2-model check |
| **Task 3** Investigation — 4 modes (`investigator.py`) | ✅ | ✅ | ✅ | 3/4 live ✅ | Dev run (3/4 `R01`) | `R01` live (`plain`/`metadata`/`adversarial`); next: `hybrid_unit_citation_hop` + ALL 4 on `R02` |
| **Task 4** Workflows — 3 modes (`workflows.py`, `story_replay.py`) | ✅ | ✅ | ✅ | Replay ✅ (0 LLM) | Dev run (3/3) | Full `E01–E16` replay: `reactive` / `proactive` / `adaptive_materiality` (5 distinct PIDs, 0 dupes, 0 violations, −50% triage!) |
| **Task 5** Evaluators & Prompt Opt (`evaluators.py`, `optimizer.py`) | ✅ | ✅ | ✅ (det.) | ❌ | ❌ | Needs frozen traces + dev-only opt + isolated `final_heldout_01/02` |
| Observability Web UI (`vaidh_app/web/`) | ✅ | ✅ | ✅ | ⏳ | N/A | Dev routes **DISABLED by default** via server config (`404`) |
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

## 3. Security Fix Applied (2026-12-24 01:28 IST)
- **Removed `X-VAIDH-DEV-MODE` header bypass** from `vaidh_app/web/app.py`.
- Privileged `/api/dev/trace` is now **disabled by default** via server-side env flag `VAIDH_ENABLE_DEV_INSPECTOR=false` (returns HTTP **404** regardless of client headers!).
- Ordinary `/api/state`, `/api/graph`, and `/api/document` endpoints strictly enforce trusted actor ACL and never expose traces, approvals, receipts, or ACL audits.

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
- **Next concrete steps (before `26 Dec 23:00 IST` freeze):** (1) Implement `plain + metadata + BM25` **Reciprocal Rank Fusion (RRF)** fix in `investigator.py` and re-test `R02` (`post_fix_rerun`!) vs `plain_rag_check`, (2) collect user-frozen human labels (`labels/templates/*.csv`), (3) add `llm_judge` evaluator run on real frozen traces, (4) author isolated `final_heldout_01/02` and freeze code/prompts/thresholds for **Dec 27 AM post-freeze official 36 runs**!
