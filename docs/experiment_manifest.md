# Experiment Execution Manifest

> **Final Executed Results (`31 December 2026`):** All pre-freeze estimates below have been superseded by preserved measured runs across `v1.0` (`b9940a6`) through **`v2.4-final-freeze` (`e9174ae`)** — see [V2_4_FINAL_RESULTS.md](V2_4_FINAL_RESULTS.md), [V2_2_FINAL_EVAL_RESULTS.md](V2_2_FINAL_EVAL_RESULTS.md), [PHASE4_LIVE_RESULTS.md](PHASE4_LIVE_RESULTS.md), and `results/post_eval_v6_v24_120b/`.

> Machine-readable source of truth: [experiment_manifest.json](experiment_manifest.json).
> **Preliminary call counts** are planning estimates ONLY — final budgets will be locked after a live measured LLM ping verifies actual RPM/TPM/daily quotas.

## Execution & Freeze Order
1. **Dev phase (until 26 Dec 23:00 IST):** Use `scripts/validate_cli_contract.py` (NO `expected.json`), independent dev rubrics, and `dev_stress_01`/`dev_stress_02`. Never invoke `common/check.py` during development. Label runs `dev_run`.
2. **Prompt optimization (M5):** Inspect dev split (`C01`, `C04`, `C06`, `R01`) traces only; track tuning cost separately; verify safety-veto rollback.
3. **Hard Freeze (`26 Dec 2026, 23:00 IST`):** Freeze code, prompts, thresholds, and human-filled label CSVs. Record Git commit SHA + SHA-256 hashes of `final_heldout_01`/`final_heldout_02` and rubrics.
4. **Post-freeze official evaluation (`27 Dec AM`, stop `12:00 IST`):** Run 36 official `common/check.py` runs, held-out final stress cases, and any remaining locked comparison runs with **LLM response caching disabled**. Label any subsequent bugfix rerun `post_fix_rerun`.

## Matrix Summary (All Counts Retained)

| Group | # Approaches | Cases | Controls / Notes | Est. Calls (pre-ping) |
|---|---:|---|---|---:|
| `T1_ORCH` | **4** | `S01`, `C01`, `C02`, `unfamiliar_01` | Same tools, registry, verifier, routing policy, ACL, budget | ~96 |
| `T2_MEM` | **4** | `C03`, `C04`, `C05`, `R03`, `S09/S10`, `transfer_pair_01` | Fixed model; lesson-on vs lesson-off changes *only* lessons; includes persistent delete + PID restart | ~96 |
| `T2_MODELS` | **2** | `C04`, `C05`, `R03` | Fixed memory (`graph_repair_experiential`); reuses matching default run | ~24 |
| `T3_INV` | **4** | **`R01`, `R02`** (both mandatory!) (+ `R03`, `C06` demo) | Both RAG profiles covered; verification inside all 4; comparable budgets | ~72 |
| `T4_WF` | **3** | Story windows (`E02`/`E05`/`E08`/`E10–E13`) + `C09`/`C10` | Proactive decides (not unconditional spam); injected fault + real PID restart on ALL 3 | ~72 |
| `T5_EVAL` | **4** | ~15 frozen traces (pass, fail, deceptive) | 0 LLM calls for `outcome_only` & `rule_state` | ~30 |
| `T5_PROMPT` | **3** | Dev: `C01`/`C04`/`C06`/`R01` → Final: `C05`/`C09`/`final_heldout_01`/`02` | Separate tuning cost ledger; safety veto rollback | ~100 |
| `COMMON_36` | **36 runs** | `C01–C12` × 2 + `C10`/`C12` × 3 × 2 | **POST-FREEZE ONLY** via `common/check.py`, cache OFF | ~180 |
| `ABLATIONS_3` | **3 × 1-var** | (a) DepGraph (`C05`,`R03`), (b) QualComp (`R01`,`R02`), (c) L2-Verifier (`R01`,`C06`) | Exact single-component toggle vs full proposed | ~42 |
| `REDUCED_BUDGET` | **2-way** | `C01`, `C06`, `R01` (standard 12 vs tight 4; excludes invalid 20-call arm on `C11`!) | Identical proposed system, ACL & approvals | ~36 |
| **Total estimate** | | | **Refine once real API quota is checked!** | **~748** |

## Valid Reuse Rules
- Compatible run reuse is allowed **only** when code commit, prompt version, model config, ACL, budget, and input JSON match identically — and the CSV row explicitly flags `reused_from_run_id`.
- `COMMON_36` and `T5_EVAL` frozen runs are executed fresh post-freeze with LLM cache disabled.
- `C05` and `C09` are held out from prompt optimization, **never** labeled unseen by development.

## Deeper Investigations (3 selected across distinct tasks)
- **Q3 (Task 2):** Qualification-preserving compression vs. naive truncation/summary (uses `T2_MEM` + `ablate_qual_compression` + human-frozen `task2_qualification_labels.csv`).
- **Q6 (Task 3):** Stopping criteria, citation-hop leads, and 2-layer verification vs. false acceptance/rejection (uses `T3_INV` + `ablate_semantic_verifier`).
- **Q9 (Task 5):** Multi-label failure attribution, regression-aware optimization, safety-veto rollback, and held-out transfer (uses `T5_PROMPT` + `final_heldout_01`/`02`). *(Cut trigger priority #7 if behind schedule on 25 Dec 23:00 IST.)*
