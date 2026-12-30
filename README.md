# VAIDH — Agentic Legal-Matter AI System

**IIT Kanpur Exploration Lab — Agentic AI Developer Assignment**  
**Submission Deadline:** `30 December 2026, 12:00 PM IST`

VAIDH is a permission-enforced, provenance-tracked, multi-strategy agentic AI system for legal matter management, research over **230 Supreme Court judgments**, proactive document-change workflows, durable transactional execution, and reproducible evaluation.

> **Evaluation integrity notice:** This repository strictly preserves read-only access to `VAIDH_Agentic_AI_Data_230/`, enforces three-zone evaluation isolation (`Zone A` runtime, `Zone B` dev evaluation, `Zone C` post-freeze official scoring), and keeps all historical benchmark cohorts separate from later fixes.

---

## Key Capabilities

| Area | Implemented Components |
| --- | --- |
| **Trusted Core & Security** | Pydantic v2 schemas (`vaidh_app/schemas.py`), code-enforced `matter` + `visibility` ACL with taint propagation (`acl.py`, `store.py`), SQLite WAL + `BEGIN IMMEDIATE` atomic execution/idempotency/tombstones (`store.py`), cycle-safe provenance dependency graph (`dep_graph.py`), real subprocess PID-restartable worker (`worker.py`), structured fail-closed execution-intent authorization (`execution_intent.py`), allowlist output provenance (`output_provenance.py`), shared receipt verification (`receipts.py`), metered rate-limit-aware LLM client (`llm.py`), local `BAAI/bge-m3` + BM25 + 8 NLP units (`resources.py`). |
| **Task 1 — Orchestration** | `vaidh_app/orchestrator.py`: `single_react`, `fixed_sequential`, `adaptive_dag_parallel` (wave-based parallel DAG with argument normalization & degradation tracking), and `hierarchical_specialist`, bounded by centralized `ToolBudget`. |
| **Task 2 — Memory & Context** | `vaidh_app/memory.py`, `compressor.py`, `extractor.py`: `recent_only`, `full_raw`, `structured_acl`, and `graph_repair_experiential`; qualification-preserving context compression; exact-run-isolated experiential lesson admission and selective transfer. |
| **Task 3 — Legal Investigation** | `vaidh_app/investigator.py`, `verifier.py`, `fact_grounder.py`: `plain_rag_check`, `metadata_rag_check`, `hybrid_unit_citation_hop`, and `adversarial_hypothesis_verify`; dual-profile RRF (`plain + metadata + BM25`); two-layer L1/L2 6-category evidence verifier; proposition-scoped claim grounding & summary sanitization. |
| **Task 4 — Proactive Workflows** | `vaidh_app/workflows.py`, `story_replay.py`: `reactive`, `proactive`, and `adaptive_materiality`; explicit proposal state transitions; full `E01–E16` event replay with stale-approval invalidation, fault injection, worker restarts, and duplicate-event reconciliation. |
| **Task 5 — Evaluation & Optimization** | `vaidh_app/evaluators.py`, `eval_validation.py`, `claim_evaluator.py`, `optimizer.py`, `prompts.py`: `outcome_only`, `rule_state`, `llm_judge`, and `hybrid` evaluators; independent SQLite evaluation context & pre-output expectations; JSON-persisted `PromptRegistry`; validated mutation/rollback prompt optimizer. |
| **Interactive Web Portal** | `vaidh_app/web/app.py`, `portal_helpers.py`, `index.html`: Three-section workspace — **Legal Workspace** (custom matters, participants, PDF/TXT/MD upload, diff, clickable citations), **Assignment Demo** (5 guided scenarios with resettable sessions), and **Research & Evaluation Lab** (measured charts, live datasets, run browser, trace DAG, and audit log). |

---

## Repository Structure

```text
.
├── vaidh_app/                  # Core Python package (trusted core + Tasks 1–5)
│   └── web/                    # FastAPI backend (app.py, portal_helpers.py) & UI (index.html)
├── adapters/                   # CLI adapters (baseline_adapter.py, proposed_adapter.py)
├── scripts/                    # Validation, replay, benchmark & evaluation scripts
│   ├── validate_cli_contract.py        # Dev CLI contract validator (no expected.json)
│   ├── run_official_common36.py        # COMMON_36 benchmark runner
│   ├── run_phase4_matrix.py            # Frozen Phase 4 runner (untouched hash)
│   ├── run_phase4_matrix_v2.py         # Post-eval v2 runner with CLI pre-LLM expectations gate
│   ├── eval_heldout_harness.py         # Frozen held-out harness (untouched hash)
│   ├── eval_heldout_harness_v2.py      # Versioned scenario harness v2 (calendar/tasks/memory)
│   └── freeze_and_hash.py              # Evaluation input SHA-256 freeze tool
├── tests/                      # Offline unit & integration test suite (299 passing tests)
├── docs/                       # Architecture diagrams, audit/review handoffs & results docs
├── labels/                     # Human/AI-assisted labeling templates & eval cohorts
├── results/                    # Preserved frozen cohorts, manifests & dev traces
│   ├── frozen_hashes_manifest.json     # 40 raw-byte SHA-256 hashes (40/40 matched)
│   ├── dev_traces/                     # 20 frozen Zone B trace bundles
│   ├── postfix_phase4/                 # Phase B 9/9 + t5_eval snapshots
│   └── post_eval_v2/                   # Zone B dev expectations manifest
├── final_heldout/              # Post-freeze held-out scenarios, rubrics & compat artifacts
├── VAIDH_Agentic_AI_Data_230/  # Read-only assignment dataset (never modify!)
├── .env.example                # Environment variable template (no real secrets)
├── requirements.txt            # Python dependencies
├── AGENTS.md                   # Governance, isolation & engineering rules
└── PROJECT_CONTEXT.md          # Living project state, results & open limitations
```

---

## Setup & Installation

### 1. Prerequisites
- Python **3.11+** (tested on Python **3.13.3**, Windows PowerShell)
- Git
- Optional: local `BAAI/bge-m3` model cache (`D:/hf_cache/local_bge_m3` or set `BGE_M3_LOCAL_DIR`) for semantic retrieval

### 2. Install Dependencies
```powershell
python -m pip install -r requirements.txt
```

### 3. Configure Environment Variables
Copy `.env.example` to `.env` and fill in your chosen provider key (`LLM_PROVIDER=groq`, `gemini`, `openrouter`, `openai`, or `ollama`). **Never commit `.env` or print API keys.**

```powershell
Copy-Item .env.example .env
```

Key settings in `.env.example`:
- `LLM_PROVIDER`, `LLM_MODEL_FAST`, `LLM_MODEL_DEEP`
- `LLM_TIMEOUT_SECONDS`, `LLM_MAX_RETRIES`, `LLM_MIN_INTERVAL_SECONDS`
- `BGE_M3_DEVICE`, `BGE_M3_LOCAL_DIR`, `EMBEDDING_CACHE_DIR`
- `LLM_RESPONSE_CACHE_ENABLED=false` (keep disabled for independent measured trials)
- `VAIDH_ENABLE_DEV_INSPECTOR=false` (server-side gate for privileged `/api/dev/*` trace endpoints)

---

## Running the Web Portal

### Reviewer / Demo Mode (enables Research & Evaluation trace inspector)
```powershell
$env:VAIDH_ENABLE_DEV_INSPECTOR="true"
python -m uvicorn vaidh_app.web.app:app --host 127.0.0.1 --port 8001
```
Open `http://127.0.0.1:8001`.

### Ordinary User Mode (privileged `/api/dev/*` endpoints return `404`)
```powershell
$env:VAIDH_ENABLE_DEV_INSPECTOR="false"
python -m uvicorn vaidh_app.web.app:app --host 127.0.0.1 --port 8001
```

See [docs/FINAL_DEMO_AND_LAUNCH.md](docs/FINAL_DEMO_AND_LAUNCH.md) for the recommended **3–5 minute recorded demo sequence** across:
1. **Legal Workspace** — create custom matters, add participants with role-based permissions, upload PDF/TXT/MD documents, inspect version diffs, ask grounded questions, and click source citations.
2. **Assignment Demo** — run all 5 guided scenarios (`Legal Brief`, `No-Dues Investigation`, `Conflicting Update`, `Access Boundary`, `Stale Approval Recovery`).
3. **Research & Eval Lab** — inspect measured benchmark charts, ablations, negative findings, live datasets, run browser, and execution trace DAGs.

---

## Testing, CLI Validation & Reproducibility

### Full Offline Test Suite (`0` live LLM calls)
```powershell
python -m pytest tests/ -q
```
- Latest reviewed backend suite (`4836e01`): **`299 passed in 60.31s`**
- UI subset (`tests/test_interactive_ui.py tests/test_custom_portal.py`): **`9 passed in 3.84s`**

### Frozen Evaluation Hash Check (`40` files)
Verify `results/frozen_hashes_manifest.json` using raw-byte SHA-256 comparison:
```powershell
python -c "import hashlib,json,pathlib; files=json.loads(pathlib.Path('results/frozen_hashes_manifest.json').read_text())['files']; ok=sum(1 for f in files if pathlib.Path(f['path']).exists() and hashlib.sha256(pathlib.Path(f['path']).read_bytes()).hexdigest()==f['sha256']); print(f'RAW_SHA256_OK={ok}/{len(files)}')"
```

### CLI Contract Validation (dev-safe, never reads `expected.json`)
```powershell
python scripts/validate_cli_contract.py
```

### Dry-Run Experiment & Scenario Harnesses (`0` live calls by default)
```powershell
python scripts/run_phase4_matrix_v2.py --dry-run
python scripts/eval_heldout_harness_v2.py --scenario-file <path-to-scenario.json>
```

---

## Measured Experimental Snapshot

All live numbers below come from preserved frozen cohorts (`b9940a6`, `de1c63e`, `18210e0`, `5bf0d24`) — **no post-evaluation offline code changes are reported as live benchmark wins**.

| Experiment | Cohort / Model | Key Measured Result |
| --- | --- | --- |
| **`v1.0` `COMMON_36`** | `b9940a6` · `gpt-oss-20b/120b` | `baseline`: `3/12`, `71` calls, `0` pv · `proposed`: `3/12`, `42` calls (`−40.8%`), `0` pv |
| **Post-audit `COMMON_36`** | `5bf0d24` (`post_audit_rerun`) | `baseline`: `3/12`, `43` calls, `0` pv · `proposed`: `3/12`, `38` calls, `0` pv (`C10`/`C12` abstained under hardened intent gate) |
| **`t1_orch` (`C01`, `C06`)** | `de1c63e` · `gpt-oss-120b` | `8/8` `success`, `0` pv; `adaptive_dag_parallel` cut calls `−50%` (`C01`) to `−73%` (`C06`) vs `single_react` |
| **`t2_mem` + ablation** | `de1c63e` · `gpt-oss-120b` | `use_qual_compression=True`: `2/2` qual retained (`0.58` ratio) vs `False`: `0/2` retained (`0.60` ratio) |
| **`t3_inv` (`R01`, `R02`)** | `18210e0` · `qwen3.8-27b` | `metadata_rag_check` solo missed `R02` (`0/3`); `adversarial_hypothesis_verify` found `2` counter-evidence leads at `−45%` to `−56%` input tokens vs `plain_rag_check` |
| **`budget` (`cap=6 → 3`)** | `18210e0` · `gpt-oss-120b` | `R02` saved `−42%` input tokens but missed `2/2` counter-evidence leads (`2 → 0`) |
| **`t4_wf` (`E01–E16`)** | `de1c63e` · deterministic (`0` LLM) | `adaptive_materiality`: `3` triage ops (`−50%` vs `proactive`'s `6`), `5` proposals, `0` dupes, `6` distinct PIDs |
| **`t5_opt`** | `5bf0d24` · `qwen3.8-27b` | Negative finding: longer variants tied dev (`0/2`) & val (`1/2`) while raising val tokens `+20–38%`; retained `prompt-static-v1` |
| **`t5_eval` (`n=9` binary)<sup>\*</sup>** | `5bf0d24` · `qwen3.8-27b` | `hybrid`: `P=0.67, R=0.50` vs `llm_judge`: `P=1.00, R=0.25` vs `outcome_only`/`rule_state`: `0.00`; all 4 missed `0/2` deceptive failures |
| **`final_heldout_01/02`<sup>\*</sup>** | `5bf0d24` · `qwen3.8-27b` | `H1`: `needs_approval`, `outbox=0`, `24` ACL blocked · `H2`: `partial` coverage, strict G6 (`outbox=0`), `3` distinct PIDs |
| **`v2.0` `COMMON_36` (`post_eval_v2_rerun`)** | `70019cc` · `gpt-oss-20b/120b` | `t1`: `3/12` both (`C04,C08,C10` prop) · **repeats `0/6 → 3/6` each (`C10` `4/4`!)** · `0/36` pv · prop **`−33.9%` calls (`41` vs `62`)** |
| **`v2.0` `t5_eval` (`n=9` binary)<sup>\*</sup>** | `70019cc` · `qwen3.8-27b` | `hybrid`: `TP=3 FP=2 FN=0 insuff=4` (`P=0.60`, decided `R=1.00`, `3/4` all fails) · **deceptive `1/2` caught + `1/2` `insufficient_evidence`** |
| **`v2.0` `t5_opt`** | `70019cc` · `qwen3.8-27b` | `prompt-manual-v2` promoted (`val 2/2`, `985 tok`; `C06` via `l1_only_no_free_text_claims`); auto-cand-1/2 rejected |
| **`v2.0` Held-out (`full` coverage)<sup>\*</sup>** | `70019cc` · `qwen3.8-27b` | `H1`: `needs_approval`, `outbox=0`, `acl=27`, `grounding_flags=[]` · `H2`: `3` PIDs, strict G6 (`outbox=0`, `acl=12`) |
| **`v2.1` `COMMON_36` (`36/36`)** | `7922550` · `gpt-oss-20b/120b` | **`baseline_t1`: `5/12` (`+2`) · `proposed_t1`: `4/12` (`+1`)** · repeats `3/6` each (`C10` `4/4`) · `0/36` pv |
| **`v2.1` `t5_opt` & `t2_mem`/`ablation`** | `7922550` · `qwen` / `120b` | `static-v1` dev `0/2→2/2` (`manual-v2` blocked by L1-only omission gate) · `t2_mem`/`ablation` `10/10` ok (`cap=4`: `2/2` vs `0/2` qual) |
| **`v2.2` `COMMON_36` (FULL `36/36`)** | `a8e91a4` · `v2.2-final-freeze` | `baseline_t1`: **`5/12`** · `proposed_t1`: **`4/12`** (`C05` PASS, `C06` exact `14/3`+`rej=['R2']`; `C08` unknown tool, `C01` premature clarif.) · **`16/16` `C10`/`C12` committed** · **`41` vs `43` calls** · **`152.9s` vs `185.1s` (`−17.4%`)** · **`0/36` pv** |
| **`v2.2` `t5_eval` + UI Smoke** | `a8e91a4` · `qwen3.8-27b` | `t5_eval` zero regression (`3/2/0`, `4 insuff`, dec `R=1.00`) · valid negative answer `outcome='success'` (`1.92s`) · `331/331` offline tests · `40/40` frozen hashes |
| **`v2.3` Targeted (`C01`, `C08`, `S3`)** | `6ddad4e` · `v2.3-final-freeze` | **`3/3` fixed live!** `C08` **`FAIL→PASS`** (`120b`, `2c/4.5s`), `C01` **`abstained→success`** (`120b`, `4c/9.3s`, `6/6` DAG ok), `S3` **`abstained→success`** (`qwen3.8-27b`, `4.14s`, `4/4` DAG ok, `l1_verified`) · **`335/335` offline tests** · **`40/40` hashes** *(full `36/36` remains `v2.2`)* |

*\*Disclosures: `t5_eval` measures agreement with **AI-assisted candidate labels** (not independent human ground truth; `dev_t1_C01_adaptive_dag_parallel` excluded as uncertain). `final_heldout_01/02` and `rubric_01/02` were AI-assisted, authored after the original freeze gate, and had `AGENTS.md` auto-loaded in the authoring session. `postfix_results.csv` is a `post_audit_rerun`, not a new blind evaluation.*

---

## Post-Evaluation Branches & Open Limitations

### Git Branches & Frozen Tags
- **`main`** (`5bf0d24`) — original submission baseline with merged portal UI (`6f3cdb7`).
- **Frozen release tags:** `v1.0-final-freeze` (`b9940a6`), `v1.1-post-audit-freeze` (`de1c63e`), `v1.1.1-budget-guards` (`18210e0`), `v1.1.2-t5opt-mode-fix` (`ef04934`).
- **`feat/post-eval-v2-improvements`** (`5f5a687`, backend frozen) — offline-reviewed Wave 1 (`5/5 GO`), Wave 2 (`3/3 GO`), and Wave 3 (`4836e01`: `P2-2 GO`, `299/299` tests, `40/40` frozen hashes; **no live benchmark rerun yet**).
- **`ui/final-polish-v2`** — frontend-only UI/UX polish branch (branched from `5f5a687`, zero backend changes).

### Two Unresolved Wave 3 Review Limitations (`docs/REVIEW_HANDOFF.md`)
1. **`P2-1` quote-level classification (`NO-GO`):** In `vaidh_app/verifier.py`, `classify_legal_quote_category()` prioritizes party/quoted-submission regexes anywhere inside a quote, so a composite genuine holding that quotes and then expressly adopts counsel's argument can still be demoted from `court_holding` / `ratio_or_holding`.
2. **Development expectations manifest readiness (`NO-GO`):** In `results/post_eval_v2/dev_expectations_manifest.json`, all 20 Zone B trace IDs are covered, but `required_subtasks=["llm_synthesize"]` names an implementation step rather than independent semantic task requirements (especially for lesson-transfer/recovery rows), and investigation/budget rows leave `required_subtasks` empty.

---

## Key Documentation

- [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) — Complete living project state, architecture, cohorts & disclosures
- [AGENTS.md](AGENTS.md) — Evaluation isolation, ACL, secret-handling & engineering rules
- [docs/FINAL_EVALUATION_SUMMARY.md](docs/FINAL_EVALUATION_SUMMARY.md) — Consolidated evaluation summary
- [docs/PHASE4_LIVE_RESULTS.md](docs/PHASE4_LIVE_RESULTS.md) — Detailed Phase B live benchmark tables
- [docs/REPORT_EVIDENCE_Q1_Q10.md](docs/REPORT_EVIDENCE_Q1_Q10.md) — Evidence index mapped to Q1–Q10
- [docs/architecture_diagrams.md](docs/architecture_diagrams.md) — Diagrams D1–D3
- [docs/CODE_WALKTHROUGH.md](docs/CODE_WALKTHROUGH.md) — Module-by-module code guide
- [docs/POST_EVALUATION_IMPROVEMENT_LOG.md](docs/POST_EVALUATION_IMPROVEMENT_LOG.md) — Append-only Wave 1–3 improvement ledger
- [docs/REVIEW_HANDOFF.md](docs/REVIEW_HANDOFF.md) — Independent Wave 3 review verdict
- [docs/FINAL_DEMO_AND_LAUNCH.md](docs/FINAL_DEMO_AND_LAUNCH.md) — Launch commands & 3–5 min demo script
