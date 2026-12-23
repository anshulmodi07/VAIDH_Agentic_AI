# PROJECT_CONTEXT.md — Living Project State

**Project:** IIT Kanpur Exploration Lab — VAIDH Agentic AI Developer Assignment
**Status:** Architecture approved (with final corrections & addendum). Executing **M0 (foundation)** + **M1 (trusted core)** immediately.
**Hard Deadlines:**
- Code / prompt / threshold freeze: **26 Dec 2026, 23:00 IST**
- Experiments stop: **27 Dec 2026, 12:00 IST**
- Final submission: **28 Dec 2026, 11:00 AM IST**
- Cut trigger check: **25 Dec 2026, 23:00 IST** (if orch + memory + investigation aren't end-to-end)
**Last Updated:** 2026-12-23 23:48 IST

---

## 1. Environment & Dataset State

- **OS:** Windows (PowerShell 5.1) | **Git:** 2.49.0.windows.1 | **Python:** 3.13.3 (64-bit) — also 3.14.7 & 3.15.0rc1 via `py`
- **CPU / RAM / Disk:** 20 logical CPUs, ~23.7 GB RAM, 29.67 GB free on `C:`
- **Dataset (`VAIDH_Agentic_AI_Data_230/`):** `verify_data.py` **passed** (58/58 files, 0 missing).
  - 230 Supreme Court records (`1951-12-14` to `2025-05-30`), 943,965 words (min 311, median 2,783, max 22,745), 227 unique `case_family_id`s.
  - `clean_v1` vs `rag_plain` differ in `text_sha256` on **230/230** records.
  - `citations.jsonl`: 49/230 empty; scopes: `cited_case` 1,343, `current_case` 191, `unclear` 133.
  - `document_type.jsonl`: 203 `judgment` / 27 `order` vs `judgments.jsonl` 230 `judgment`.
  - `rhetorical_roles.jsonl`: 31,592 sentences across 13 roles (incl. `Precedent not relied on`: 698, `Petitioner arguments`: 1,566, `Respondent arguments`: 1,196, `Lower court ruling`: 1,677).
  - `rag/plain/` & `rag/metadata/`: 3,262 × 1,024 `float32` each (`BAAI/bge-m3` rev `5617a9f61b028005a4858fdac845db406aefb181`). `metadata` is non-unit-normalized (`0.999756–1.000501`), 22 duplicate parent copies omitted, `context_text` NOT court evidence.
  - `story/`: 10 versioned docs, 6 actors, 11 requests, 16 events, 3 observation windows (`E02`, `E05`, `E08`). Matter A & B share `INV-2026-017` / `INR 480,000`.
- **Secrets / LLM API:** `.env` does **NOT** exist yet; no LLM API key in env; no `ollama` installed. **BLOCKING live LLM ping & quota verification** (all non-LLM core code & tests proceed now!).
- **Evaluation isolation:** `common/expected.json` and `research/reference_evidence.json` have **never been read**. `common/check.py` has **never been run** (reserved strictly for post-freeze official scoring).

---

## 2. Locked Target Architecture & Experiment Matrix

- **10 Differentiators (all retained):**
  1. Generic Evidence & Provenance Dependency Graph (SQLite-backed, cycle-safe, BFS selective invalidation, blast radius)
  2. Adaptive Computation & Model Routing (`T0`/`T1`/`T2`, signal-based, never bypasses ACL/approval)
  3. Dynamic Capability Discovery & Resource Health Registry (8 NLP units + 2 RAG + BM25 + sandbox, circuit breaker, fallback)
  4. Competing Legal Hypotheses & Adversarial Counter-Evidence ($H_+/H_-/H_{\text{qual}}$, `cited_case` hop, `Precedent not relied on` as lead only, bounded stop rule)
  5. Two-Stage Qualification-Preserving Context Compression (role/sentinel signals, never silently deletes decisive content, fallback to raw source)
  6. Two-Layer Semantic Evidence Verification (L1 deterministic span/hash/non-`context_text` + L2 semantic role/stance/qualification)
  7. Experiential Lesson Admission, Transfer & Utility Tracking (strict provenance/ACL/entity-scrubbing gate; inherits source visibility)
  8. Materiality-Aware Proactive Intervention & Transactional Workflows (`BEGIN IMMEDIATE` approval re-check, atomic receipt+idempotency, no locks across LLM/IO)
  9. Detailed Execution Observability (FastAPI + vanilla HTML/CSS/JS + inline SVG, 6 actor-scoped views + separate privileged dev inspection)
  10. Multi-Label Failure Attribution & Regression-Aware Prompt Optimisation (dev-only feedback, safety veto, version lineage, rollback, separate tuning-cost ledger)
- **Full Comparison Counts:** 4 orchestration · 4 memory (+ 2 model configs) · 4 investigation (both `R01` & `R02`) · 3 workflow (fault + real PID restart) · 3 prompt (+ rollback + held-out final cases) · 4 evaluators (shared frozen traces) · 36 post-freeze common runs · 3 single-component ablations · separate reduced-budget comparison (excluding incompatible 20-call arm on `C11`!).
- **Stack:** Pure Python + Pydantic v2 + SQLite WAL + NumPy exact cosine + `BAAI/bge-m3` + `rank-bm25` + FastAPI/vanilla HTML/JS/SVG + `pytest` + Git.
- **Diagrams:** [docs/architecture_diagrams.md](docs/architecture_diagrams.md) (D1, D2, D3 in inspectable Mermaid + ASCII overview).
- **Manifest:** [docs/experiment_manifest.md](docs/experiment_manifest.md) & [docs/experiment_manifest.json](docs/experiment_manifest.json).
- **Human labeling templates:** `labels/templates/` (ready for user to fill & freeze before viewing corresponding outputs).

---

## 3. Decisions & Rationale Log

| Date | Decision | Rationale | Status |
|---|---|---|---|
| 2026-12-23 | Three-zone eval isolation; ban `common/check.py` during dev | `check.py` reads `expected.json`, making pass/fail answer-derived; use `scripts/validate_cli_contract.py` until freeze | Active |
| 2026-12-23 | Reclassify `X01`/`X02` as `dev_stress_01`/`dev_stress_02`; require separate isolated `final_heldout_01`/`02` | Previously discussed scenarios cannot be claimed unseen; disclose isolation limits honestly | Active |
| 2026-12-23 | Generic typed Evidence Dependency Graph (zero hardcoded fact names/doc IDs) | Works on unseen cases, handles cycles, separates historical sources from stale derived nodes | Active |
| 2026-12-23 | Disable LLM response caching on independent measured trials & repeats | Prevents fake latency/call metrics; immutable resource/query-embedding caching allowed | Active |
| 2026-12-23 | Separate `BEGIN IMMEDIATE` write txn from all LLM/embedding/network I/O | Eliminates TOCTOU race (`E08`/`C09`) without stalling concurrent readers or workers | Active |
| 2026-12-23 | Keep immutable corpus + `bge-m3` encoder in resource server/supervisor outside restarted worker | Fast realistic restarts without reloading 2.3 GB weights; mutable state rebuilt solely from SQLite WAL | Active |
| 2026-12-23 | Hard cap `C11` budget comparison within `C11`'s 3-call limit (or use cases permitting both arms) | Respects official `max_model_calls=3` contract | Active |

---

## 4. Milestones & Status

- [x] Exploration, dataset validation (`verify_data.py`), empirical annotation audit, approved architecture.
- [x] **M0 (partial — waiting ONLY on LLM key):** Python 3.13.3 + PyTorch 2.11.0+cpu + transformers 5.17.0 + sentence-transformers 6.1.0 + numpy 2.2.5 + pydantic 2.11.7 + sqlite3 3.49.1 + fastapi 0.116.1 + pytest 9.2.0 verified; `git init`; `.gitignore`; `.env.example`; `requirements.txt`; `docs/architecture_diagrams.md` (D1/D2/D3); `docs/experiment_manifest.{json,md}`; `labels/templates/*.csv`; `BGE-M3` download running in background (`task-108` -> `D:\hf_cache`).
- [x] **M1 (non-LLM trusted core complete & tested!):** `config.py`, `schemas.py`, `acl.py`, `dep_graph.py`, `store.py` (WAL + `BEGIN IMMEDIATE` + idempotency + tombstones), `llm.py` (meter + router + cache toggle), `resources.py` (Capability Registry + 8 units + 2 RAG + BM25), `verifier.py` (2-layer), `worker.py` (real PID subprocess), `scripts/validate_cli_contract.py`. **10/10 pytest tests passing (1.71s).**
- [x] Core modules for M2–M5 scaffolded & unit-tested: `compressor.py`, `memory.py` (4 strategies + lesson gate + single-component toggle), `orchestrator.py` (4 modes + real `ThreadPoolExecutor` parallel DAG), `investigator.py` (4 modes + `cited_case` hop + `Precedent not relied on` lead), `workflows.py` (3 modes + materiality/blast-radius scorer), `prompts.py` (lineage + safety veto), `evaluators.py` (4 modes + multi-label attribution), `optimizer.py` (dev-only + safety-veto rollback).
- [ ] **Next:** Finish `BGE-M3` cosine verification (`task-108`), wire **CLI adapters** (`adapters/baseline_adapter.py`, `adapters/proposed_adapter.py`) + **FastAPI 6-tab inline-SVG Observability UI**, verify **LLM `.env` API ping & quota**, run dev vertical slice & experiments, freeze at **26 Dec 23:00 IST**.

---

## 5. Experiment Results Log

_No experiments executed yet._ (Pre-freeze runs will be marked `dev_run`; post-freeze official runs marked `frozen_eval`; any post-fix rerun marked `post_fix_rerun`.)

---

## 6. Active Blockers

1. **LLM provider / API key missing:** `.env` does not exist yet. Provide provider + model name(s) + API key in `.env` (never paste keys in chat if avoidable; just say which env var name is populated!) so we can verify actual RPM/TPM/daily limits, run the measured API ping, and lock final model-tier routing + quota budget.

---

## 7. Next Step

Finish `task-70` Python/PyTorch compatibility check, initialize Git, write M0–M1 trusted core modules and unit tests, verify `BGE-M3` loading/encoding latency, and test the non-LLM vertical slice + real subprocess restart.
