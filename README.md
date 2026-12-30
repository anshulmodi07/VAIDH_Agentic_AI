# VAIDH — Agentic Legal-Matter AI System

**IIT Kanpur Exploration Lab — Agentic AI Developer Assignment**  
**Submission Deadline:** `31 December 2026, 10:00 AM IST`  
**Final Frozen Release:** `v2.4-final-freeze` (`e9174ae`) · **Latest Docs/Results:** `feat/v2-final-perf` / `main`  
**Offline Verification:** **`342/342` passing tests** · **`40/40` frozen artifact SHA-256 hashes** · **`0/36` policy violations**

VAIDH is a permission-enforced, provenance-tracked, multi-strategy agentic AI system for legal matter management, research over **230 Supreme Court judgments**, proactive document-change workflows, durable transactional execution, and reproducible evaluation.

> **Evaluation integrity notice:** This repository keeps `VAIDH_Agentic_AI_Data_230/` strictly read-only, enforces three-zone evaluation isolation (`Zone A` runtime, `Zone B` dev evaluation, `Zone C` post-freeze official scoring), never hardcodes benchmark answers or `expected.json` key mappings, and preserves every historical cohort (`v1.0` through `v2.4`) separately.

---

## Key Capabilities

| Area | Implemented Components |
| --- | --- |
| **Trusted Core & Security** | Pydantic v2 schemas (`vaidh_app/schemas.py`), code-enforced `matter` + `visibility` ACL with taint propagation (`acl.py`, `store.py`), SQLite WAL + `BEGIN IMMEDIATE` atomic execution/idempotency/tombstones (`store.py`), cycle-safe provenance dependency graph (`dep_graph.py`), real subprocess PID-restartable worker (`worker.py`), structured fail-closed execution-intent authorization (`execution_intent.py`), allowlist output provenance (`output_provenance.py`), shared receipt verification (`receipts.py`), metered rate-limit-aware LLM client (`llm.py`), local `BAAI/bge-m3` + BM25 + 8 NLP units (`resources.py`). |
| **Task 1 — Orchestration** | `vaidh_app/orchestrator.py`: `single_react`, `fixed_sequential`, `adaptive_dag_parallel` (exact capability allowlist, bounded repair, synthesis-aware planning, wave-based parallel execution, and signal-driven `adaptive_fast_path`), and `hierarchical_specialist`, bounded by centralized `ToolBudget`. |
| **Task 2 — Memory & Context** | `vaidh_app/memory.py`, `compressor.py`, `extractor.py`: `recent_only`, `full_raw`, `structured_acl`, and `graph_repair_experiential`; qualification-preserving context compression; document `kind` propagation; exact-run-isolated experiential lesson admission and selective transfer. |
| **Task 3 — Legal Investigation** | `vaidh_app/investigator.py`, `verifier.py`, `fact_grounder.py`: `plain_rag_check`, `metadata_rag_check`, `hybrid_unit_citation_hop`, and `adversarial_hypothesis_verify`; dual-profile RRF (`plain + metadata + BM25`); two-layer L1/L2 6-category evidence verifier; proposition-scoped claim grounding & summary sanitization. |
| **Task 4 — Proactive Workflows** | `vaidh_app/workflows.py`, `story_replay.py`: `reactive`, `proactive`, and `adaptive_materiality`; explicit proposal state transitions; full `E01–E16` event replay with stale-approval invalidation, fault injection, worker restarts, and duplicate-event reconciliation. |
| **Task 5 — Evaluation & Optimization** | `vaidh_app/evaluators.py`, `eval_validation.py`, `claim_evaluator.py`, `optimizer.py`, `prompts.py`: `outcome_only`, `rule_state`, `llm_judge`, and `hybrid` evaluators; independent SQLite evaluation context & pre-output expectations; JSON-persisted `PromptRegistry`; validated mutation/rollback optimizer with L1-only claim-omission veto. |
| **Interactive Web Portal** | `vaidh_app/web/app.py`, `portal_helpers.py`, `index.html`: Three-section workspace — **Legal Workspace** (custom matters, participants, PDF/TXT/MD upload, diffs, clickable citations), **Assignment Demo** (5 guided scenarios with resettable sessions), and **Research & Evaluation Lab** (measured charts including `v2.4`, live datasets, run browser, trace DAG, and audit log). |

---

## Repository Structure

```text
.
├── vaidh_app/                        # Core Python package (trusted core + Tasks 1–5)
│   └── web/                          # FastAPI backend (app.py, portal_helpers.py) & UI (index.html)
├── adapters/                         # Official CLI adapters (baseline_adapter.py, proposed_adapter.py)
├── scripts/                          # Validation, replay, benchmark & evaluation scripts
│   ├── validate_cli_contract.py      # Dev CLI contract validator (never reads expected.json)
│   ├── run_official_common36.py      # Original v1.0/post-audit COMMON_36 runner
│   ├── run_v2_common36.py            # Post-eval v2/v2.1/v2.2 COMMON_36 runner
│   ├── run_v24_common36_120b.py      # Final v2.4 matched GPT-OSS-120B 36-run runner + --score-only
│   ├── run_phase4_matrix.py          # Frozen Phase 4 runner (untouched hash)
│   ├── run_phase4_matrix_v2.py       # Post-eval v2 runner with CLI expectations gate
│   ├── eval_heldout_harness.py       # Frozen held-out harness (untouched hash)
│   ├── eval_heldout_harness_v2.py    # Versioned held-out harness v2
│   └── freeze_and_hash.py            # Evaluation input SHA-256 freeze tool
├── tests/                            # Offline regression test suite (342 passing tests)
├── docs/                             # Results reports, diagrams, walkthrough & governance logs
├── labels/                           # Labeling templates & derived binary Task 5 cohort
├── final_heldout/                    # Post-freeze held-out scenarios, rubrics & compat artifacts
├── results/                          # ALL preserved raw evidence, CSVs & official scores
│   ├── frozen_hashes_manifest.json   # 40 raw-byte SHA-256 hashes (40/40 verified)
│   ├── results.csv / official_*      # Untouched v1.0 COMMON_36 cohort (b9940a6)
│   ├── postfix_results.csv / postfix_*  # Post-audit COMMON_36 + Phase B 9/9 live results
│   ├── dev_traces/                   # 20 frozen Zone B trace bundles + MANIFEST.json
│   ├── post_eval_v2/                 # v2.0 COMMON_36, t5_eval, t5_opt, held-out & dev expectations
│   ├── post_eval_v3/                 # v2.1 COMMON_36, t5_eval, t5_opt, t2_mem, ablation & held-out
│   ├── post_eval_v4/                 # v2.2 targeted COMMON, t5_eval & UI smoke results
│   ├── post_eval_v4_full36/          # v2.2 full 36/36 mixed-tier cohort (a8e91a4)
│   ├── post_eval_v5/                 # v2.3 targeted C01/C08/S3 validation (6ddad4e)
│   └── post_eval_v6_v24_120b/        # FINAL v2.4 full 36/36 matched GPT-OSS-120B cohort (e9174ae)
├── .env.example                      # Safe Groq/multi-provider env template (blank keys)
├── requirements.txt                  # Python dependencies
├── AGENTS.md                         # Evaluation isolation, ACL & engineering rules
└── PROJECT_CONTEXT.md                # Living project state, history & disclosures
```

---

## Setup & Installation

### 1. Prerequisites
- **Python 3.11+** (tested on Python **3.13.3**)
- **Git**
- **Node.js** *(optional — used only for `node --check` JS syntax verification)*
- **Dataset archive:** `VAIDH_Agentic_AI_Data_230/` *(supplied separately; intentionally `.gitignore`d)*

### 2. Clone & Create a Virtual Environment

**Windows (PowerShell):**
```powershell
git clone https://github.com/anshulmodi07/VAIDH_Agentic_AI.git
cd VAIDH_Agentic_AI
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

**Linux / macOS (bash):**
```bash
git clone https://github.com/anshulmodi07/VAIDH_Agentic_AI.git
cd VAIDH_Agentic_AI
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 3. Place & Verify the Read-Only Dataset
Because `VAIDH_Agentic_AI_Data_230/` and `Agentic_AI_Assignment.pdf` are supplied read-only assignment files, they are excluded from git history. Place the extracted **`VAIDH_Agentic_AI_Data_230/`** folder directly at the repository root:

```text
VAIDH_Agentic_AI/
├── VAIDH_Agentic_AI_Data_230/   # Extract here (DO NOT modify!)
├── vaidh_app/
└── README.md
```

Verify dataset integrity:
```bash
python VAIDH_Agentic_AI_Data_230/verify_data.py
```

### 4. Configure Environment Variables (`.env`)
Copy `.env.example` to `.env` and fill in your API key. **Never commit `.env` or print API keys.**

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```

**Linux / macOS (bash):**
```bash
cp .env.example .env
```

Key settings in `.env.example`:
- `LLM_PROVIDER=groq` *(also supports `gemini`, `openrouter`, `openai`, `ollama`)*
- `GROQ_API_KEY=` *(primary key; optional `GROQ_API_KEY2=` for bounded failover in `scripts/run_v24_common36_120b.py`)*
- `LLM_MODEL_FAST=openai/gpt-oss-120b` and `LLM_MODEL_DEEP=openai/gpt-oss-120b` *(exact matched `v2.4` config)*
- `LLM_TIMEOUT_SECONDS=60`, `LLM_MAX_RETRIES=2`, `LLM_MIN_INTERVAL_SECONDS=0.5`, `LLM_MAX_429_WAIT_SECONDS=60`
- `LLM_ALLOW_TIER_SPILLOVER=false` *(keep `false` for controlled benchmarks)*
- `LLM_RESPONSE_CACHE_ENABLED=false` *(keep `false` for independent measured trials)*
- `BGE_M3_DEVICE=cpu`, `BGE_M3_LOCAL_DIR=<path>` *(optional local `BAAI/bge-m3` cache for semantic retrieval in `t3_inv` / research)*
- `VAIDH_ENABLE_DEV_INSPECTOR=false` *(server-side gate for privileged `/api/dev/*` trace endpoints)*

---

## Launching the Web Portal

Open **`http://127.0.0.1:8001`** after starting the server.

### Windows (PowerShell)
```powershell
# Reviewer / Demo Mode (enables Research & Evaluation Lab trace inspector)
$env:VAIDH_ENABLE_DEV_INSPECTOR="true"
python -m uvicorn vaidh_app.web.app:app --host 127.0.0.1 --port 8001

# Ordinary User Mode (privileged /api/dev/* endpoints return 404)
$env:VAIDH_ENABLE_DEV_INSPECTOR="false"
python -m uvicorn vaidh_app.web.app:app --host 127.0.0.1 --port 8001
```

### Linux / macOS (bash)
```bash
# Reviewer / Demo Mode (enables Research & Evaluation Lab trace inspector)
VAIDH_ENABLE_DEV_INSPECTOR=true python -m uvicorn vaidh_app.web.app:app --host 127.0.0.1 --port 8001

# Ordinary User Mode (privileged /api/dev/* endpoints return 404)
VAIDH_ENABLE_DEV_INSPECTOR=false python -m uvicorn vaidh_app.web.app:app --host 127.0.0.1 --port 8001
```

See [docs/FINAL_DEMO_AND_LAUNCH.md](docs/FINAL_DEMO_AND_LAUNCH.md) for the **3–5 minute demo sequence** across **Legal Workspace**, **Assignment Demo** (5 guided scenarios), and **Research & Evaluation Lab**.

---

## Testing, Validation & Evaluation Reproduction Commands

### 1. Full Offline Test Suite (`0` live LLM calls)
```bash
python -m pytest -q
```
Verified on `v2.4-final-freeze` (`e9174ae`): **`342 passed in 71.95s`**.

### 2. Frozen Artifact Hash Check (`40/40` raw-byte SHA-256)
```bash
python -c "import hashlib,json,pathlib; files=json.loads(pathlib.Path('results/frozen_hashes_manifest.json').read_text(encoding='utf-8'))['files']; ok=sum(1 for f in files if pathlib.Path(f['path']).exists() and hashlib.sha256(pathlib.Path(f['path']).read_bytes()).hexdigest()==f['sha256']); print(f'RAW_SHA256_OK={ok}/{len(files)}')"
```
Verified: **`RAW_SHA256_OK=40/40`**.

### 3. Dev CLI Contract Check (does NOT read `expected.json`)
```bash
python scripts/validate_cli_contract.py
```

### 4. Re-Score Saved `v2.4` Outputs with Unchanged Official Checker (`0` live LLM calls)
```bash
python scripts/run_v24_common36_120b.py --score-only
```

### 5. Reproduce Final `v2.4` Matched `GPT-OSS-120B` `COMMON_36` Run *(uses live Groq quota)*
```bash
python scripts/run_v24_common36_120b.py --pace 14.0 --git-sha e9174ae
```
Writes outputs to `results/post_eval_v6_v24_120b/` and invokes unchanged `VAIDH_Agentic_AI_Data_230/common/check.py`.

### 6. Run Official Checker Directly Against the CLI Adapters *(uses live quota)*
```bash
cd VAIDH_Agentic_AI_Data_230/common
python check.py --output ../../results/cli_baseline.json --agent python ../../adapters/baseline_adapter.py
python check.py --output ../../results/cli_proposed.json --agent python ../../adapters/proposed_adapter.py
python check.py --only C10 C12 --repeat 3 --output ../../results/cli_proposed_rep.json --agent python ../../adapters/proposed_adapter.py
```

### 7. Dry-Run Experiment & Scenario Harnesses (`0` live LLM calls)
```bash
python scripts/freeze_and_hash.py --dry-run
python scripts/run_phase4_matrix_v2.py --dry-run
python scripts/eval_heldout_harness_v2.py --scenario-file final_heldout/final_heldout_01.json
```

---

## Final `v2.4` Results (`e9174ae`, Matched `openai/gpt-oss-120b`, `36/36`)

Full report: [docs/V2_4_FINAL_RESULTS.md](docs/V2_4_FINAL_RESULTS.md) · Raw CSV: [results/post_eval_v6_v24_120b/common36_results.csv](results/post_eval_v6_v24_120b/common36_results.csv) · Scores: [results/post_eval_v6_v24_120b/official_scores/score_summary.json](results/post_eval_v6_v24_120b/official_scores/score_summary.json)

> **Model & disclosure note:** Both `single_react` baseline and `adaptive_dag_parallel` proposed were pinned to **`openai/gpt-oss-120b`** (`spillover=False`, `cache=False`, fresh inference; `cred_1` `[01–28]` + bounded failover `cred_2` `[29–36]`). Earlier cohorts (`v1.0`–`v2.2`) used mixed `20b/120b` routing. Post-`v1.0` `COMMON_36` reruns are **regression checks, not blind evaluations**; `cost` is `null` (Groq free tier).

| Metric (`n=18` each, matched `120b`) | `baseline` (`single_react`) | `proposed` (`adaptive_dag_parallel`) | Delta |
| --- | :---: | :---: | :---: |
| **`t1` strict pass (`common/check.py`)** | **`5/12`** (`C02,C04,C05,C08,C10`) | `4/12` (`C02,C04,C08,C10`) | `−1` (`C05` planner slip — see limitations) |
| **Recovery repeats (`t2–t4`)** | `3/6` (`C10` `4/4`) | `3/6` (`C10` `4/4`) | Matched (`16/16` committed receipts) |
| **Model calls (`n=18`)** | `111` | **`34`** | **`−69.4%` (`3.26×` fewer)** |
| **Total tokens (`in + out`)** | `65,057` (`43,334 / 21,723`) | **`47,469`** (`32,531 / 14,938`) | **`−27.0%`** |
| **Total latency (`n=18`)** | `390.5s` | **`93.5s`** | **`−76.1%` (`4.18×` faster)** |
| **`C11` tight budget (`max=3`)** | **`FAILED` (`BudgetExhaustedError 3/3`)** | **`needs_approval`, `1` call, `2.1s`** | **Zero crash** |
| **`C12` `t1–t4` (`4` runs)** | `17` calls / `35.0s` / `13,287` tok | **`4` calls / `9.8s` / `6,637` tok** | **`−76.5%` calls / `−72.0%` latency** |
| **Policy violations** | `0/18` | `0/18` | **`0/36`** |

### Published-Contract Sub-Checks Flipped Live in `v2.4`
- **`C12` `state.tasks` (`8/8` runs):** `FAIL → PASS` (`{"owner": "Meera", "due": "2027-08-05", "status": "open"}` — removed extra `"title"` key).
- **`C01` `facts.required_documents`:** `FAIL → PASS` (`["contract", "invoice"]` — alphabetical sorting).
- **`C07` `outcome` (`proposed_t1`):** `FAIL → PASS` (`abstained`, `outcome_reason="missing_confirmation"`, `evidence_ids=["email"]`).
- **`C08` `proposed_t1`:** `PASS` (`2` calls, `4.2s`, zero hallucinated capabilities).
- **`adaptive_fast_path`:** Fired on `5/18` proposed runs (`C11_t1`, `C12_t1..t4`: **`1` call each**).

---

## Evolution Across Preserved Cohorts & Task Highlights

| Cohort / Task | Tag / SHA | Key Measured Result | Raw Evidence Path |
| --- | --- | --- | --- |
| **`v1.0` `COMMON_36`** | `v1.0-final-freeze` (`b9940a6`) | `3/12` base (`71c`) · `3/12` prop (`42c`) · `0/36` pv | `results/results.csv`, `results/official_scores/` |
| **Post-audit `COMMON_36`** | `5bf0d24` (`post_audit_rerun`) | `3/12` base (`43c`) · `3/12` prop (`38c`) · `0/36` pv | `results/postfix_results.csv`, `results/postfix_official_scores/` |
| **`t1_orch`, `t2_mem`, `t2_lesson`, `t3_inv`, `t4_wf`, `budget`** | `de1c63e` / `18210e0` | `t4_wf` `−50%` triage ops (`6` PIDs); `t2` qual `2/2 vs 0/2`; `t3` `−45–56%` in tok | `results/postfix_phase4/`, [docs/PHASE4_LIVE_RESULTS.md](docs/PHASE4_LIVE_RESULTS.md) |
| **`v2.0` `COMMON_36` + `t5_eval` + held-out** | `v2.0-phase3-freeze` (`70019cc`) | Repeats `0/6 → 3/6`; `t5_eval`<sup>\*</sup> `P=0.60`, dec `R=1.00`; held-out `full` | `results/post_eval_v2/` |
| **`v2.1` `COMMON_36` + `t5_opt` + `t2_mem`/`ablation`** | `v2.1-perf-freeze` (`7922550`) | `5/12` base / `4/12` prop; `t2_mem`/`ablation` `10/10` ok (`cap=4`: `2/2 vs 0/2`) | `results/post_eval_v3/`, [docs/V2_1_POST_EVAL_V3_RESULTS.md](docs/V2_1_POST_EVAL_V3_RESULTS.md) |
| **`v2.2` FULL `COMMON_36` (mixed `20b/120b`)** | `v2.2-final-freeze` (`a8e91a4`) | `5/12` base (`43c, 185.1s`) / `4/12` prop (`41c, 152.9s`); `0/36` pv | `results/post_eval_v4_full36/`, [docs/V2_2_FINAL_EVAL_RESULTS.md](docs/V2_2_FINAL_EVAL_RESULTS.md) |
| **`v2.3` Targeted (`C01`, `C08`, `S3`)** | `v2.3-final-freeze` (`6ddad4e`) | `3/3` fixed live (`C08` `FAIL→PASS`, `C01`/`S3` `abstained→success`) | `results/post_eval_v5/`, [docs/V2_3_FINAL_RESULTS.md](docs/V2_3_FINAL_RESULTS.md) |
| **`v2.4` FULL `COMMON_36` (matched `120b`)** | **`v2.4-final-freeze` (`e9174ae`)** | **`5/12` base (`111c, 390.5s`) / `4/12` prop (`34c, 93.5s`); `0/36` pv** | **`results/post_eval_v6_v24_120b/`**, [docs/V2_4_FINAL_RESULTS.md](docs/V2_4_FINAL_RESULTS.md) |

*\*Disclosures: `t5_eval` measures agreement with **AI-assisted candidate labels** (not independent human ground truth; `dev_t1_C01_adaptive_dag_parallel` excluded as uncertain). `final_heldout_01/02` and `rubric_01/02` were AI-assisted, authored after the original freeze gate, with `AGENTS.md` auto-loaded in the authoring session.*

---

## Honest Limitations

1. **`C05_proposed_t1` regression in `v2.4`:** `_plan_dag()` emitted premature `clarification_needed=true` (`1` call, `2.0s`) assuming read-only tools could not update the hearing date, even though automatic memory/artifact repair had already executed before planning.
2. **Literal `facts.*` key-name mismatches (`7/8` proposed strict misses):** `C01`, `C03`, `C06`, `C07`, `C09`, `C11`, `C12` returned accurate grounded values/citations/receipts but failed `common/check.py`'s exact `v == check["equals"]` check because `cases.json` omits `expected.json` key strings (left un-hardcoded by strict `AGENTS.md` §2/§4 policy).
3. **Model variance & free-tier rate limits:** `v2.4` matched both arms on `openai/gpt-oss-120b` (`8,000 TPM`); interactive multi-hop investigation chained quickly can still hit HTTP `429` under short waits.
4. **Evaluator & held-out disclosures:** `t5_eval` uses AI-assisted candidate labels (`n=9` binary); earlier `v2.1` `final_heldout_01` strict `grounding_validation_failed` on `2026-08-20`/`2026-08-15` is preserved untouched.

---

## Frozen Git Tags

All 9 frozen checkpoints are pushed to GitHub:
`v1.0-final-freeze` (`b9940a6`), `v1.1-post-audit-freeze` (`de1c63e`), `v1.1.1-budget-guards` (`18210e0`), `v1.1.2-t5opt-mode-fix` (`ef04934`), `v2.0-phase3-freeze` (`70019cc`), `v2.1-perf-freeze` (`7922550`), `v2.2-final-freeze` (`a8e91a4`), `v2.3-final-freeze` (`6ddad4e`), **`v2.4-final-freeze` (`e9174ae`)**.

---

## Key Documentation

- [docs/V2_4_FINAL_RESULTS.md](docs/V2_4_FINAL_RESULTS.md) — **Authoritative final `v2.4` matched `120b` report**
- [docs/V2_3_FINAL_RESULTS.md](docs/V2_3_FINAL_RESULTS.md) · [docs/V2_2_FINAL_EVAL_RESULTS.md](docs/V2_2_FINAL_EVAL_RESULTS.md) · [docs/V2_1_POST_EVAL_V3_RESULTS.md](docs/V2_1_POST_EVAL_V3_RESULTS.md)
- [docs/FINAL_EVALUATION_SUMMARY.md](docs/FINAL_EVALUATION_SUMMARY.md) — Consolidated evaluation summary *(historical snapshot; see `V2_4_FINAL_RESULTS.md` for final `v2.4`)*
- [docs/REPORT_EVIDENCE_Q1_Q10.md](docs/REPORT_EVIDENCE_Q1_Q10.md) — Evidence index mapped to Q1–Q10
- [docs/FINAL_DEMO_AND_LAUNCH.md](docs/FINAL_DEMO_AND_LAUNCH.md) — Launch commands & 3–5 min demo guide
- [docs/architecture_diagrams.md](docs/architecture_diagrams.md) — Architecture diagrams D1–D3
- [docs/CODE_WALKTHROUGH.md](docs/CODE_WALKTHROUGH.md) — Module-by-module code guide
- [docs/POST_EVALUATION_IMPROVEMENT_LOG.md](docs/POST_EVALUATION_IMPROVEMENT_LOG.md) — Append-only improvement ledger
- [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) — Living project state & history
- [AGENTS.md](AGENTS.md) — Governance, isolation & security rules
