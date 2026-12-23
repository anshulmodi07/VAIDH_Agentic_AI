# PROJECT_CONTEXT.md — Living Project State

**Project:** IIT Kanpur Exploration Lab — VAIDH Agentic AI Developer Assignment
**Status:** Trusted core implemented & unit-tested (**21/21 tests passing**). **Tasks 1–5 are NOT complete yet** (modules are scaffolded/unit-tested locally, awaiting live LLM + `BGE-M3` + end-to-end experiments).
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
| Capability Registry + 8 units + 2 RAG + BM25 (`resources.py`) | ✅ | ✅ | ✅ | ⏳ | ⏳ | `BGE-M3` 4-stream download in progress (rev `5617a9f6...`) |
| Metered LLM client & router (`llm.py`) | ✅ | ✅ | ⚠️ | ❌ | ❌ | **Blocked:** `.env` API key not configured yet |
| Two-layer Verifier (`verifier.py`) | ✅ | L1 ✅ / L2 ✅ | L1 ✅ / L2 ❌ | ❌ | ❌ | L2 semantic check needs live LLM |
| **Task 1** Orchestration — 4 modes (`orchestrator.py`) | ✅ | ✅ | ❌ | ❌ | ❌ | Needs live end-to-end vertical slice + 4-way runs |
| **Task 2** Compressor & 4 Memory modes (`compressor.py`, `memory.py`) | ✅ | ✅ | ✅ (det.) | ❌ | ❌ | Needs human-frozen `task2_qualification_labels.csv` + live runs |
| **Task 3** Investigation — 4 modes (`investigator.py`) | ✅ | ✅ | Guard only | ❌ | ❌ | No silent BM25 fallback; **blocked on `BGE-M3` + live LLM** |
| **Task 4** Workflows — 3 modes (`workflows.py`) | ✅ | ✅ | ✅ (det.) | ❌ | ❌ | Needs story replay E01–E16 + fault/restart on all 3 |
| **Task 5** Evaluators & Prompt Opt (`evaluators.py`, `optimizer.py`) | ✅ | ✅ | ✅ (det.) | ❌ | ❌ | Needs frozen traces + dev-only opt + isolated `final_heldout_01/02` |
| Observability Web UI (`vaidh_app/web/`) | ✅ | ✅ | ✅ | ⏳ | N/A | Dev routes **DISABLED by default** via server config (`404`) |
| CLI adapters (`adapters/*.py`) & `validate_cli_contract.py` | ✅ | ✅ | ⏳ | ❌ | ❌ | Needs live run; `common/check.py` strictly post-freeze |

*Legend: ✅ verified · ⚠️ partial · ❌ not yet done · ⏳ pending upstream step*

---

## 2. Environment, Network & Isolation State

- **OS:** Windows (PowerShell 5.1) | **Git:** 2.49.0 | **Python:** 3.13.3
- **Stack:** `torch 2.11.0+cpu`, `transformers 5.17.0`, `sentence-transformers 6.1.0`, `numpy 2.2.5`, `pydantic 2.11.7`, `sqlite3 3.49.1`, `fastapi 0.116.1`, `pytest 9.2.0`
- **Dataset (`VAIDH_Agentic_AI_Data_230/`):** `verify_data.py` **passed** (58/58 files, read-only, gitignored).
- **`BGE-M3` diagnosis:** Default `huggingface_hub` stalled at `0 bytes` (`hf_xet` Windows hang). DNS (`52.84.206.123`), HF API (`200`), and Range requests (`206` from `us.aws.cdn.hf.co`, `2,165.9 MB`, `1.45 MB/s` single-stream) all work! Switched to resumable 4-stream downloader `scripts/download_bge_m3.py` → `D:/hf_cache/local_bge_m3` (52.27 GB free on `D:`).
- **Evaluation isolation:** `common/expected.json` and `research/reference_evidence.json` remain **completely unread**. `common/check.py` has **never been run**. Static test checks runtime modules do not reference them.
- **Secrets:** `.env` does **NOT** exist yet; `HF_TOKEN` not set. No credentials printed or logged.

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
1. **LLM API config (`.env`):** Waiting for user to populate `.env` (`LLM_PROVIDER`, key, `LLM_MODEL_FAST`, `LLM_MODEL_DEEP`).
2. **`BGE-M3` download:** Active in background via `scripts/download_bge_m3.py` (will verify cosine ≥ `0.9999` vs `rag/query_embeddings.npy` upon completion).

---

## 7. Exact Next Step
1. Verify all 21 unit/security/failure-mode tests pass and commit updates.
2. When `BGE-M3` download completes, record exact load time, per-query CPU latency, and cosine check.
3. Once user populates `.env`, execute measured LLM API ping → refine 748-call budget → run **one complete live end-to-end vertical slice** printing the full execution trace (plan, discovery, retrieval, model calls, verification, persisted state, final response) → execute Task 1–5 dev experiments!
