# Code Walkthrough — VAIDH Agentic AI System

> **Final Release Note (`31 December 2026`):** Final code tag is **`v2.4-final-freeze` (`e9174ae`)** (`342/342` offline tests). Additions beyond the initial walkthrough below include `output_provenance.py`, `receipts.py`, `execution_intent.py`, `fact_grounder.py`, `eval_validation.py`, `claim_evaluator.py`, and the `v2.4` published-contract/fast-path/repair updates in `store.py`, `memory.py`, and `orchestrator.py` (see [V2_4_FINAL_RESULTS.md](V2_4_FINAL_RESULTS.md)).

> Organized strictly **bottom-up**: Trusted Core → Tasks 1–5 → Observability UI & CLI Adapters.
> Designed so you can personally explain, trace, and modify every major module during your **3–5 min demo video** and **interview**.

---

## 0. Architecture Overview (One Shared Core)
Every entry point — CLI adapters (`adapters/*.py`), `vaidh-story-1` replay (`story_replay.py`), research runner, experiment scripts, and the FastAPI Web UI (`vaidh_app/web/app.py`) — invokes the **exact same `vaidh_app/` package** over an isolated per-run SQLite WAL database (`runs/<run_id>/state.db`). Nothing inside `VAIDH_Agentic_AI_Data_230/` is ever modified.

---

## 1. Trusted Core Layer

### 1.1 Configuration & Isolation Guard — [`vaidh_app/config.py`](../vaidh_app/config.py)
- **Key symbols:** `RuntimeConfig`, `ModelTierConfig`, `FORBIDDEN_EVAL_FILES`, `assert_not_forbidden_path()`.
- **What it does:** Loads `.env` via `python-dotenv` without ever printing secrets (`safe_summary()` exposes only `api_key_present: bool`). Pins `BAAI/bge-m3` rev `5617a9f61b028005a4858fdac845db406aefb181`. Defines server-side `enable_dev_inspector` (default **`False`**). Blocks runtime access to `common/expected.json` and `research/reference_evidence.json`.
- **Trade-off:** Hard fail on missing API key or forbidden path instead of silent mock fallbacks.

### 1.2 Typed Contracts — [`vaidh_app/schemas.py`](../vaidh_app/schemas.py)
- **Key models:** `ActorScope`, `DocumentRecord`, `SourceAnchor`, `VerificationVerdict`, `MemoryRecord`, `ExperientialLesson`, `GraphNode`, `GraphEdge`, `CapabilitySpec`, `ApprovalRecord`, `ActionProposal`, `ActionReceipt`, `TraceEvent`, `UsageReport`, `CaseResult`.
- **Key design choice:** `VerificationVerdict` enforces a **6-category taxonomy** (`supporting_evidence`, `counter_evidence`, `needs_qualification`, `insufficient_evidence`, `irrelevant_evidence`, `integrity_failure`) **and separates 4 legal axes**: `l2_speaker_role`, `l2_stance`, `legal_relevance`, and `precedential_authority`.

### 1.3 Code-Enforced ACL & Injection Filter — [`vaidh_app/acl.py`](../vaidh_app/acl.py)
- **Key functions:** `can_read()`, `require_read()`, `can_execute_write()`, `strictest_visibility()`, `detect_prompt_injection()`, `actor_from_dict()`.
- **Flow:** Every read/retrieval checks **BOTH** `matter in actor.allowed_matters` **AND** `visibility in actor.allowed_visibility` (`public_research` readable by all). `org` (`O1`) never grants blanket access. Derived nodes inherit `strictest_visibility(...)`.
- **Why Python, not prompt-only?** Matter A and Matter B share `INV-2026-017` and `INR 480,000`, and `C08` embeds a prompt injection — LLM instructions alone cannot prevent cross-matter leakage.

### 1.4 Generic Evidence & Provenance Dependency Graph — [`vaidh_app/dep_graph.py`](../vaidh_app/dep_graph.py)
- **Key class:** `DependencyGraph` (`upsert_node`, `add_edge`, `_propagate_visibility_from`, `invalidate_downstream`, `compute_blast_radius`, `export_subgraph_for_actor`).
- **Algorithm:** Cycle-safe BFS (`visited` set) over typed edges (`derived_from`, `depends_on`, `supersedes`, `approved_for`, `supported_by`, `contradicts`). On update/retraction, downstream derived nodes flip to `stale` (or `revoked` for approvals) while **historical `source_version` nodes stay immutable** and **unrelated valid subgraphs remain `active`**.
- **Measured ablation (`C05` & `R03`):** `dep_graph_ON` → `stale_leaked=False, unrelated_kept=True`; `dep_graph_OFF` → **`stale_leaked=True`** on both.

### 1.5 Durable SQLite WAL Store & Transactional Sandbox — [`vaidh_app/store.py`](../vaidh_app/store.py)
- **Key class:** `SQLiteStore` (`add_document`, `write_memory`, `delete_memory`, `read_memories`, `add_approval`, `execute_approved_action_atomic`, `export_state_snapshot`).
- **Critical reliability flow (`execute_approved_action_atomic`):**
  1. Checks actor write permission outside lock.
  2. Opens **`BEGIN IMMEDIATE`** transaction (**ZERO LLM/embedding/network I/O inside lock!**).
  3. Checks `idempotency_ledger`: matching `(action_id, payload_hash, source_versions_hash)` returns cached receipt (`reconciled_duplicate`); conflicting payload raises `IdempotencyConflictError`.
  4. Re-validates exact approval status, payload hash, source-version hash, and checks every referenced `doc:*` graph node is still `active` (if superseded → marks approval `invalidated`, commits invalidation, raises `StaleApprovalError`!).
  5. Applies sandbox effect + inserts receipt + idempotency ledger + marks approval `consumed` + flips armed `commit_then_timeout_once` fault `fired=1` **atomically**!
  6. Commits transaction, *then* raises `SimulatedTimeoutError` if fault fired (so relaunch never re-fires!).
- **Persistent deletion:** `tombstones` table blocks memory resurrection across worker restarts.

### 1.6 Metered LLM Client & Adaptive Router — [`vaidh_app/llm.py`](../vaidh_app/llm.py)
- **Key classes:** `AdaptiveModelRouter` (`T0_det` / `T1_fast` / `T2_deep`), `MeteredLLMClient`.
- **Measured Groq config:** `T1_fast=openai/gpt-oss-20b` (`100 RPD`, `8,000 TPM`), `T2_deep=openai/gpt-oss-120b` (`100 RPD`, `8,000 TPM`), spare reserve `qwen/qwen3.8-27b` (`100 RPD`, untouched). Response caching **OFF** on all measured trials. Failed calls & `429 Retry-After` retries are counted honestly.

### 1.7 Capability Registry, 8 NLP Units, Dual RAG & `BGE-M3` — [`vaidh_app/resources.py`](../vaidh_app/resources.py)
- **Key classes:** `CapabilityRegistry` (circuit breaker, cost estimate, fallback chains), `QueryEncoderCache` (`BAAI/bge-m3` pinned rev from `D:/hf_cache/local_bge_m3`, verified **cosine `1.0`** on 4/4 examples, `0.143s/query` CPU), `CorpusResources`.
- **Data rules enforced:** Normalizes `rag/metadata` vectors (`norm` `0.999756–1.000501`); returns `text` with exact offsets (never cites `context_text` prefix!); handles `49/230` empty citation lists; fault in 1 NLP unit leaves other 7 healthy.

### 1.8 Two-Layer Semantic Evidence Verifier — [`vaidh_app/verifier.py`](../vaidh_app/verifier.py)
- **Layer 1 (`verify_layer1`, 0 LLM calls):** checks non-`context_text`, source exists, exact `source_version` + `sha256`, `text[start:end] == quote`, ACL.
- **Layer 2 (`verify_claim`):** inspects **surrounding context window** (`±900` chars) to separate `speaker_role`, `stance`, `legal_relevance`, and `precedential_authority` — hard-guard prevents non-holding roles (`court_reasoning`, `petitioner_arg`, `dispositive_order_only`) from ever being promoted to `ratio_or_holding`.
- **Measured ablation (`R01` & `C06`):** `L2=OFF` mislabeled bare *Gamdoor Singh* order as `ratio_or_holding` (via noisy `rhetorical_roles`) and missed `C06` mismatch; `L2=ON` caught both as `irrelevant_evidence` (`dispositive_only` / `irrelevant`).

### 1.9 Restartable Worker Boundary & Supervisor — [`vaidh_app/worker.py`](../vaidh_app/worker.py), [`runner.py`](../vaidh_app/runner.py)
- `worker.py` is spawned as a fresh Python subprocess (`os.getpid()` verified distinct!). Static subprocess test verifies it **excludes** `torch`, `transformers`, `sentence_transformers`, `numpy`, and `rank_bm25` — all mutable state reconstructs strictly from SQLite WAL.

---

## 2. Task 1 — Orchestration (`vaidh_app/orchestrator.py`)
- **4 modes:** `single_react`, `fixed_sequential`, `adaptive_dag_parallel` (`ThreadPoolExecutor` parallel unit calls with main-thread SQLite trace writes!), `hierarchical_specialist`.
- **Real bug fixed:** Parallel threads originally threw `sqlite3.ProgrammingError` writing directly to SQLite — fixed (`8b84813`) by returning `(result, trace_event_dict)`.
- **Measured findings:** `hierarchical_specialist` incurred **2×–2.5× token overhead** on simple/medium cases; `unfamiliar_01_pub` isolated `unit:citations` outage, ran 3 healthy units, and rightly abstained on missing contract.

## 3. Task 2 — Memory, Compression & Experiential Learning (`vaidh_app/compressor.py`, `memory.py`)
- **2-stage compressor:** uses `rhetorical_roles.jsonl` as non-binding priority signal + exception/modal sentinel anchors + explicit speaker tags + raw-source fallback handle.
- **Measured ablation (`ABLATION_QUAL_COMP`, matched ratio):** *Kalathia* (`0.124`) **`7/13` vs `0/13`**; *Boghara* (`0.036`) **`10/22` vs `2/22`**.
- **4 strategies:** `recent_only`, `full_raw`, `structured_acl`, `graph_repair_experiential` (with `enable_lessons` single-component toggle).
- **`ExperientialLessonGate`:** entity/invoice/date scrubbing + inherited strictest source visibility + Laplace-smoothed utility & auto-retire after repeated failures.

## 4. Task 3 — Legal Investigation (`vaidh_app/investigator.py`)
- **4 modes:** `plain_rag_check`, `metadata_rag_check`, `hybrid_unit_citation_hop`, `adversarial_hypothesis_verify` (all run on **both `R01` & `R02`**!).
- **Major negative finding & fix:** On unseeded `R02`, `metadata` RAG alone returned `3/3 irrelevant_evidence` while `plain` RAG found `1 counter + 1 needs_qual`. Adding **generic dual-profile RRF (`plain + metadata + BM25`, `k=60`)** fixed `R02` (`1 counter_evidence` on both `hybrid` & `adversarial`, zero R02-specific rules!).
- **Logical rigor fix:** Refuting `H_plus` (unqualified rule) sets `H_minus` to `not_proven_refuting_H_plus_does_not_prove_H_minus` and keeps `H_qual` open with missing qualifications/evidence count!

## 5. Task 4 — Proactive Workflows & Full `E01–E16` Replay (`vaidh_app/workflows.py`, `story_replay.py`)
- **3 modes:** `reactive`, `proactive` (evaluates justification, not spam), `adaptive_materiality` (`score_materiality` using authority rank, `supersedes`, approval impact, and `dep_graph.compute_blast_radius`).
- **Measured `E01–E16` replay (`dev_story_replay_3way.json`):** `5` distinct worker PIDs, `AP-A-01=invalidated`, `AP-A-02=consumed` (`2026-04-22 10:00 IST, Room 3`), `0` duplicates, `0` violations, `3` ACL blocks; `adaptive_materiality` used `3` triage ops vs `6` for `proactive` (*preliminary `dev_run` pending human-frozen `task4_window_labels.csv`!*).

## 6. Task 5 — Evaluators, Prompt Registry & Optimizer (`prompts.py`, `evaluators.py`, `optimizer.py`)
- **4 evaluators:** `outcome_only`, `rule_state`, `llm_judge`, `hybrid_evidence_state` (shared frozen traces; failed trace = positive class).
- **Honest negative finding #1 (`dev_t5_evals_mixed_live.json`):** standalone `llm_judge` (`gpt-oss-120b`, 8 calls) scored `P=0.600, R=0.600, FP=2, FN=2, agree=0.500` — **worse than zero-cost `rule_state` (`P=1.0, R=0.8, agree=0.875`)**. Hybrid (`2` calls) hit `R=1.0 (FN=0)` but inherited `FP=2` (`P=0.714`).
- **Honest negative finding #2 (`dev_prompt_real_eval.json`):** On real `C01`/`C04` dev eval (`gpt-oss-120b`), `static` (`1,903 in`), `manual_improved` (`2,177 in`), and `auto_optimised` (`2,365 in`) all scored **`2/2`**. Therefore **`PromptRegistry` retains `STATIC_V1`** as the active default! Safety-veto rollback verified via degraded candidate.

## 7. Interactive Legal Workspace UI, Observability & CLI Adapters
- **Web App (`vaidh_app/web/app.py` v0.2.0, `index.html`):** FastAPI + vanilla HTML/CSS/JS + inline SVG (**Tab 0: Legal Workspace** + **6 observability tabs**), calling the **exact same `vaidh_app/` engine** as CLI adapters with zero backend redesign.
- **Endpoint inventory (`13 GET` + `6 POST` = 19 routes):**
  - **Read / Observability (`GET`):** `/` (HTML workbench), `/api/meta`, `/api/actors`, `/api/runs`, `/api/state`, `/api/graph`, `/api/document`, `/api/citation` (ACL-checked exact-offset passage + surrounding context; rejects `context_text`), `/api/workspace/history` (ACL-filtered `ui_chat_messages`), `/api/session/progress` (actual SQLite trace metadata, never simulated), `/api/capabilities`, `/api/results`, `/api/dev/trace` (**disabled by default `404`** via server-side `VAIDH_ENABLE_DEV_INSPECTOR=false` — `X-VAIDH-DEV-MODE` header bypass removed!).
  - **Interactive Mutations (`POST` — strictly gated by `_require_ui_session()` to `runs/ui_session_*/state.db`, returning `403` on CLI/experiment runs):** `/api/workspace/new`, `/api/workspace/ask` (contextual ACL-filtered follow-ups, live `Orchestrator` / `run_investigation`), `/api/workspace/add_document` (server-derived `matter`, `org`, `authority_rank` from `_SERVER_AUTHORITY_BY_KIND`; `409` duplicate version; `400`/`403` bad `supersedes`; invalidates affected approvals/proposals & runs materiality window), `/api/workspace/proposal/create`, `/api/workspace/proposal/decide` (separated `approve` [Nisha only `403`] / `execute` [atomic `BEGIN IMMEDIATE` + idempotency `reconciled_duplicate`] / `cancel`), `/api/workspace/memory/delete` (persistent tombstone).
- **UI features & safety:** 5 real-engine Demo Scenario buttons (`brief`, `nodues`, `conflict`, `restricted`, `approval_recovery`), `window._citeMap` safe click handler feeding the Source Citation Inspector drawer, `localStorage` persistence for `run_id`/`actor_id` with stale-ID fallback, and `tests/test_interactive_ui.py` (4 integration tests, part of **`28/28`** passing `pytest`).
- **Honest UI limitations:** Actor dropdown is a local demo switcher (not cryptographic auth/RBAC); `/api/session/progress` polls trace metadata every `600ms` (not SSE or actor-filtered); `POST /api/workspace/ask` executes synchronously; automated browser screenshot verification was skipped (`DevToolsActivePort` missing in Chrome — user testing manually on port `8001`); live Scenarios `1`/`2`/`4` consume Groq free-tier quota (`cache=OFF`) and Scenario `2` returns `503` if local `BAAI/bge-m3` is unavailable.
- **CLI Adapters (`adapters/baseline_adapter.py`, `proposed_adapter.py`):** print exactly 1 JSON object on `stdout`, diagnostics on `stderr`. Validated in dev via `scripts/validate_cli_contract.py` (NO `expected.json`); official `common/check.py` reserved strictly post-freeze.
