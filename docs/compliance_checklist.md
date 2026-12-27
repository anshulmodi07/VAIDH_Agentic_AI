# Audited Pre-Freeze Assignment-Compliance Checklist

**Project:** IIT Kanpur Exploration Lab — VAIDH Agentic AI Developer Assignment
**Code / Prompt / Threshold Freeze:** `26 Dec 2026, 23:00 IST`
**Experiments Stop:** `27 Dec 2026, 12:00 IST`
**Final Submission Deadline:** `28 Dec 2026, 11:00 AM IST`
**Audit Date:** `2026-12-26 18:27 IST`

> **Code-Freeze Readiness Verdict:** **READY TO FREEZE** on the engineering core (**`29/29` pytest passing in `21.50s`**, critical stale-context UI bug fixed & live-reproduced, Interactive Legal Workspace UI v0.2.0 + 6 observability tabs, verified `BGE-M3` cosine `1.0`, free-tier Groq quotas verified, full `E01–E16` replay with `5` distinct PIDs, generic RRF, `H_plus/H_minus` fix, retained `STATIC_V1` default, server-side disabled dev routes, zero eval-file leakage). Remaining actions before/after freeze are strictly human/post-freeze: manual re-test confirmation on port `8001`, blind labels, isolated `final_heldout_01/02`, Dec 27 AM `COMMON_36`, handwritten PDF, and 3–5 min video.

---

## 1. Core System, Data, Security & Reproducibility Audit

| Requirement | Status | Code / Artifact | Verification / Controls | Gap / Disclosure |
|---|:---:|---|---|---|
| One integrated app (UI, CLI, story, research share core) | ✅ | `vaidh_app/` | `tests/` (**29/29** in `21.50s`) + live repro `dev_bugfix_stale_context_report.json` | None |
| Real LLM, free-tier APIs only, metered (calls, tokens, latency, cost) | ✅ | `vaidh_app/llm.py` (`groq`: `gpt-oss-20b`/`120b`; `qwen3.8-27b` reserve) | Live pings + CSV logs; `cost=null` honestly documented | Free tier only (zero spend) |
| 8 NLP units independently callable, fault-isolated, with provenance | ✅ | `vaidh_app/resources.py` | `test_eight_units_fault_isolation_and_l1_verifier`, `test_empty_citations_and_metadata_rag_norm_normalization` | None |
| Both RAG profiles + pinned `BAAI/bge-m3` rev `5617a9f6...` | ✅ | `vaidh_app/resources.py`, `scripts/download_bge_m3.py` | Cosine **`1.0`** on 4/4 examples (`0.143s/query` CPU); no silent BM25 fallback | None |
| Version/offset integrity; reject `context_text` prefix | ✅ | `vaidh_app/verifier.py` | L1 cross-version SHA mismatch, OOB offset, `DOCUMENT CONTEXT` tests | None |
| Hard Python ACL (`matter` AND `visibility`, pre-retrieval, taint) | ✅ | `vaidh_app/acl.py`, `dep_graph.py`, `store.py` | 6-actor matrix + multi-hop taint + `INV-2026-017` A/B collision tests | None |
| `BEGIN IMMEDIATE` TOCTOU approval check + idempotency + faults | ✅ | `vaidh_app/store.py` | Missing/tampered/superseded approval, conflict payload, `commit_then_timeout_once` | No LLM/IO inside SQLite lock |
| Real subprocess worker restart (PID change, tombstones, no heavy ML) | ✅ | `vaidh_app/worker.py`, `story_replay.py` | `5` distinct PIDs; subprocess test excludes `torch`/`transformers`/`sentence_transformers`/`numpy`/`rank_bm25` | Single-host SQLite WAL |
| Working UI (Interactive Tab 0 + 6 actor-scoped observability views; dev routes disabled server-side) | ✅ | `vaidh_app/web/app.py` v0.2.0, `index.html` | `tests/test_interactive_ui.py` (**5/5**) + `404` on `/api/dev/trace` + live stale-context repro | Local demo actor switcher (not cryptographic auth); `600ms` polled progress metadata; manual re-test pending on port `8001`; record UI screen demo |
| CLI adapter contract (`common/check.py` compatible) | ✅ | `adapters/*.py`, `scripts/validate_cli_contract.py` | Dev validated without `expected.json` | Official `common/check.py` **post-freeze only** |
| Read-only dataset + secret hygiene + Git | ✅ | `.gitignore`, `.env.example`, `vaidh_app/config.py` | `verify_data.py` passed (58/58); 0 secrets logged; dataset gitignored | Double-check ZIP before upload |
| Evaluation isolation (no scoring files in dev/opt) | ✅ | Static AST guard + `FORBIDDEN_EVAL_FILES` | `test_runtime_code_never_references_eval_only_files` | Keep offline post-freeze scorer separate |
| Reproducibility & raw trace preservation | ✅ | `runs/`, `results/*.csv`, `results/*.json`, `scripts/run_*.py` | Raw failures preserved (`R02` Batch B2 vs RRF `post_fix_rerun`; Slice 01 vs 02) | Compile master `results.csv` post-freeze |

---

## 2. Full Experimental Matrix, Matched Controls & Reuse Disclosures

| Group | Count | Matched Controls | Status & Artifact | Reuse / Stage Disclosure |
|---|:---:|---|---|---|
| **Task 1 · Orchestration** | **4** | Same tools, registry, ACL, budgets, pinned models | ✅ (`dev_run`) `day2_batch_a.csv` + `day2_round2_rigor.csv` (`unfamiliar_01_pub`) | Fresh runs; note Batch A hid public research on `unfamiliar_01` (disclosed & fixed in `unfamiliar_01_pub`) |
| **Task 2 · Memory + 2 Models** | **4 + 2** | Fixed model for 4-way; fixed memory for 2-model; exact 1-var lesson toggle | ✅ (`dev_run`) `day2_batch_a.csv` (`T2_MEM_CTX`, `T2_LESSON_TOGGLE`, `T2_MODELS`) | Awaiting user-frozen `task2_qualification_labels.csv` |
| **Task 3 · Investigation** | **4** (`R01` & `R02`) | Same corpus, actors, `max_model_calls=4`, 6-cat/4-axis verifier | ✅ (`dev_run` + `post_fix_rerun`) `day2_t3_R01_all4.csv`, `day2_batch_b2.csv`, `day2_round2_rigor.csv` | Original `metadata`-only `R02` failure **preserved** beside RRF `post_fix_rerun`; post-freeze `reference_evidence.json` pending |
| **Task 4 · Workflows** | **3** (fault + restart) | Identical `E01–E16` stream, windows, ACL, fault schedule | ✅ (`post_fix_rerun`) `dev_bugfix_stale_context_report.json` (`adaptive` `triage=3`, `proactive` `triage=6`, `5` proposals each!) | Prior `dev_story_replay_3way.json` had `4` proposals (pre-fix `light_triage` gap); quality awaits `task4_window_labels.csv` |
| **Task 5 · Evaluators** | **4** | Shared frozen traces (`fail` = positive); exact TP/FP/FN/P/R/agree/cost | ✅ (`dev_run`) `dev_t5_evals_det.json`, `dev_t5_evals_mixed_live.json` | Synthetic + 3 real dev traces; NO universal hybrid superiority claim |
| **Task 5 · Prompt Conditions** | **3** + rollback | Matched `gpt-oss-120b`, `use_cache=False`, separate tuning cost | ✅ (`dev_run`) `dev_prompt_opt_report.json`, `dev_prompt_real_eval.json` | Genuine negative finding → **`STATIC_V1` retained as default** |
| **Single-Component Ablations** | **3 × 2-case** | Exact 1 component toggled vs. full proposed | ✅ (`dev_run`) DepGraph (`C05`,`R03`), QualComp (`R01`,`R02`), L2-Verifier (`R01`,`C06`) | None |
| **Reduced-Budget Comparison** | **2-case** | Identical system/ACL; excludes invalid 20-call `C11` arm | ✅ (`dev_run`) `R01` & `R02` (`cap=4` vs `cap=2`) | Shows honest unseeded drop (`2→0` counter on `R02`) |
| **Official `COMMON_36`** | **36 runs** | Fresh isolated SQLite per trial, `use_cache=False`, official `check.py` | ✅ **COMPLETE (`v1.0-final-freeze` `b9940a6`)** `results/results.csv`, `results/official_scores/` | `pv=0` (36/36), `C10`/`C12` 8/8 `effects=1`, `proposed` **−40.8% calls / −43.0% latency**; strict `check.py` **`3/12`** due to open-ended `facts` key names + `C10` `outcome` + `C03` extraction (disclosed honestly in `report_evidence.md`!) |
| **Isolated Final Held-Out** | **2 cases** | Outside dev agent context; SHA-256 hashed before eval | ⏳ Kit ready (`final_heldout/`, `scripts/freeze_and_hash.py`) | Author externally before freeze; disclose if limited |

---

## 3. Reused Work & Third-Party Libraries Disclosure
- **Supplied data/resources:** `VAIDH_Agentic_AI_Data_230/` (230 SC judgments, 8 precomputed NLP outputs, `rag/plain` & `rag/metadata` `BAAI/bge-m3` embeddings, story & common fixtures, `common/check.py`).
- **Open-source libraries:** Python `3.13.3`, `numpy`, `pydantic`, `python-dotenv`, `httpx`, `fastapi`, `uvicorn`, `rank-bm25`, `sentence-transformers`, `torch` (CPU), `transformers`, `pypdf`, `pytest`, `BAAI/bge-m3` weights.
- **LLM API:** Groq free tier (`openai/gpt-oss-20b`, `openai/gpt-oss-120b`; `qwen/qwen3.8-27b` reserve).
- **AI coding assistance:** Antigravity assisted with implementation, refactoring, testing, and experiment scripting under user-approved architecture, review gates, and strict evaluation-isolation rules.
- **Candidate's own deliverables remaining:** Human-filled & frozen labels (`labels/templates/*.csv`), isolated `final_heldout_01/02`, **handwritten report PDF (Q1–Q10 + D1/D2/D3)**, and **3–5 min human voice/face demo video**.
