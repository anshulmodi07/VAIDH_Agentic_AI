# Pre-Freeze Assignment-Compliance Checklist

**Project:** IIT Kanpur Exploration Lab — VAIDH Agentic AI Developer Assignment
**Code / Prompt / Threshold Freeze:** `26 Dec 2026, 23:00 IST`
**Experiments Stop:** `27 Dec 2026, 12:00 IST`
**Final Submission Deadline:** `28 Dec 2026, 11:00 AM IST`

> **Legend:** `✅ Done & Verified` · `🟡 Dev-Run / Partial` · `⏳ Post-Freeze / User Action Required`

---

## A. Core System & Engineering Requirements

| Requirement | Status | Implemented Code | Test / Verification | Remaining Gap |
|---|:---:|---|---|---|
| One integrated application (shared core across UI, CLI, story, research) | ✅ | `vaidh_app/` | `tests/test_core.py`, `test_security_and_failure_modes.py` (23/23 passing) | None |
| Real LLM for planning & reasoning, metered (calls, tokens, latency, cost) | ✅ | `vaidh_app/llm.py` (`groq`: `gpt-oss-20b` + `gpt-oss-120b`; `qwen3.8-27b` reserve) | Live pings + `runs/vertical_slice_live_01/02` + Day-2 CSVs | Document `cost=null` (free tier) transparently |
| All 8 NLP units independently callable & fault-isolated with provenance | ✅ | `vaidh_app/resources.py` (`CapabilityRegistry`) | `test_eight_units_fault_isolation_and_l1_verifier`, `test_empty_citations_and_metadata_rag_norm_normalization` | None |
| Both RAG profiles (`plain` & `metadata`) with compatible `BAAI/bge-m3` rev `5617a9f6...` | ✅ | `vaidh_app/resources.py`, `scripts/download_bge_m3.py` | Verified cosine **`1.0`** on 4/4 examples (`0.143s/query` CPU); no silent BM25 fallback | None |
| Source-version & offset integrity; never cite `context_text` prefix | ✅ | `vaidh_app/verifier.py` | `test_eight_units_fault_isolation_and_l1_verifier`, `test_verifier_out_of_bounds_offset_rejected` | None |
| Hard Python ACL (`matter` AND `visibility`, pre-retrieval, taint inheritance) | ✅ | `vaidh_app/acl.py`, `dep_graph.py`, `store.py` | `test_full_six_actor_acl_matrix`, `test_multihop_visibility_taint_propagation` | None |
| Exact approvals, `BEGIN IMMEDIATE` TOCTOU guard, idempotency ledger, fault injection | ✅ | `vaidh_app/store.py` | `test_transactional_stale_approval_and_toctou`, `test_approval_hash_mismatch_and_no_lingering_txn`, `E08`/`E10`/`E13` | None |
| Real subprocess worker restart (PID change, cursor/receipts/tombstones, no heavy ML in worker) | ✅ | `vaidh_app/worker.py`, `story_replay.py` | `test_commit_then_timeout_and_real_subprocess_restart`, `test_worker_subprocess_excludes_heavy_immutable_encoder_and_resources` | None |
| Working UI (6 actor-scoped views; dev routes disabled by default server-side) | ✅ | `vaidh_app/web/app.py`, `index.html` | `test_dev_endpoints_disabled_by_default_even_with_header`, `test_ordinary_ui_endpoints_enforce_actor_acl` | Record live UI screen demo |
| CLI adapters (`common/check.py` compatible) | ✅ | `adapters/baseline_adapter.py`, `adapters/proposed_adapter.py`, `scripts/validate_cli_contract.py` | Zone B CLI contract validator ready | **Official `common/check.py` strictly POST-FREEZE** |
| Read-only original dataset & secret hygiene (`.env`, `.env.example`, Git) | ✅ | `.gitignore`, `.env.example`, `vaidh_app/config.py` | `verify_data.py` passed (58/58); dataset gitignored; 0 secrets logged | Verify clean zip before upload |
| Evaluation isolation (no `expected.json`, `reference_evidence.json`, or `check.py` in dev) | ✅ | Static AST guard + `FORBIDDEN_EVAL_FILES` | `test_runtime_code_never_references_eval_only_files` | Keep isolated post-freeze scorer only |

---

## B. All Six Required Comparisons & Additional Experiments

| Requirement | Status | Evidence Artifact | Remaining Gap |
|---|:---:|---|---|
| Task 1 · **4** orchestration approaches (incl. single agent + unfamiliar request) | 🟡 | `results/day2_batch_a.csv`, `day2_round2_rigor.csv` (`unfamiliar_01_pub`) | Score against frozen rubric post-freeze |
| Task 2 · **4** memory strategies + controlled lesson ON/OFF + **2** model configs | 🟡 | `results/day2_batch_a.csv` (`T2_MEM_CTX`, `T2_LESSON_TOGGLE`, `T2_MODELS`) | User-frozen `task2_qualification_labels.csv` |
| Task 3 · **4** investigation strategies on **BOTH `R01` & `R02`** | 🟡 | `results/day2_t3_R01_all4.csv`, `day2_batch_b2.csv`, `day2_round2_rigor.csv` (RRF `post_fix_rerun`) | Post-freeze `reference_evidence.json` scoring + user-frozen `task3_claim_labels.csv` |
| Task 4 · **3** workflow strategies (fault + real PID restart on ALL 3) | 🟡 | `results/dev_story_replay_3way.json` (5 distinct PIDs, 0 dupes, 0 violations) | User-frozen `task4_window_labels.csv` |
| Task 5 · **4** evaluator approaches (shared frozen traces, incl. deceptive fails) | 🟡 | `results/dev_t5_evals_det.json`, `dev_t5_evals_mixed_live.json` | User-frozen `task5_trace_labels.csv` |
| Task 5 · **3** prompt conditions + safety-veto rollback + tuning cost separate | 🟡 | `results/dev_prompt_opt_report.json`, `dev_prompt_real_eval.json` | Live eval on **isolated `final_heldout_01/02`** post-freeze |
| **3** controlled single-component ablations (≥2 cases each) | ✅ (`dev_run`) | DepGraph (`C05`, `R03`), QualComp (`R01`, `R02`), L2-Verifier (`R01`, `C06`) | Include final summary table in `results.csv` |
| Separate reduced-budget comparison (≥2 cases, excludes invalid 20-call `C11` arm) | ✅ (`dev_run`) | `R01` (`cap=4` vs `2`), `R02` (`cap=4` vs `2`) | Add post-freeze note |
| **36** official common-case runs (`baseline` + `proposed` × 12 + `C10`/`C12` × 3 × 2) | ⏳ | Planned in `docs/experiment_manifest.json` | **Run strictly POST-FREEZE (Dec 27 AM, fresh quota)** |
| **2** genuinely held-out final stress cases (`final_heldout_01/02`) | ⏳ | Isolation protocol documented in `AGENTS.md` | **Author, freeze & SHA-256 hash outside dev agent context before final eval** |
| **3** deeper investigations (`Q3`, `Q6`, `Q9`) | 🟡 | Mapped in `docs/report_evidence.md` | Finalize after post-freeze runs |

---

## C. Final Submission Deliverables (Due 28 Dec 2026, 11:00 AM IST)

| Deliverable | Status | Remaining Action |
|---|:---:|---|
| Code & results repo/ZIP (`results.csv`, raw traces, configs, `.env.example`, README) | 🟡 | Compile master `results.csv` after Dec 27 AM official runs + verify clean-state README run |
| **Handwritten report PDF** (single scanned PDF: Q1–Q10 + hand-drawn **D1/D2/D3**) | ⏳ | Candidate writes by hand from [report_evidence.md](report_evidence.md) & [architecture_diagrams.md](architecture_diagrams.md), scans into single PDF |
| **Demo video (3–5 min)** (face + own voice + working UI screen recording; NO AI voiceover) | ⏳ | Record live UI (`vaidh_app.web.app`), DAG, DepGraph, `R01`/`R02` findings, `E01–E16` restart, negative finding |
| Accessible submission form links | ⏳ | Upload & verify incognito link access before **10:00 AM IST, 28 Dec** |
