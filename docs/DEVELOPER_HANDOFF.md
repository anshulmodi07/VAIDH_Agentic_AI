# Developer Handoff — Codex Targeted Verification (`docs/DEVELOPER_HANDOFF.md`)

Persistent handoff record between **Antigravity** (sole implementation agent on `main`) and **Codex** (independent reviewer).

- **Prior Checkpoints:** `b9940a6` (`v1.0-final-freeze`, **untouched**) · `5076eeb` (original `COMMON_36` results, **untouched**) · `295bc7b` · `6624811` · `1032c06` · `c0816c1` · `edd8b95` · `4e638c2`
- **Current Checkpoint for Review:** See `git rev-parse HEAD` immediately after this handoff commit (Review 5 fixes addressing ALL 5 remaining items from `docs/REVIEW_HANDOFF.md` @ `4e638c2`).
- **Live LLM Calls Spent in This Pass:** **`0`**
- **Dataset / Protected Scoring Material Read or Modified:** **None**

---

## 0A. Review 5 Targeted Fixes (`docs/REVIEW_HANDOFF.md` @ `4e638c2`)

| # | Finding | Status | Exact Fix & File | Before (`4e638c2`) | After (`HEAD`) |
| --- | --- | --- | --- | --- | --- |
| **1** | Prohibitions `"Don't create..."` / `"Never create..."` still wrote `alpha` (`t1_orch` blocker) | `fixed` | Separated explicit prohibition pre-gate (`prohibited`: `don't`, `dont`, `do not`, `never`, `must not`, `should not`, `cannot`, `refuse to`, `refrain from`, `avoid executing`, `avoid creating`) BEFORE approval lookup or ID selection in `vaidh_app/runner.py` (0 writes, abstains with explicit note, cannot inherit mocked `success`!) | Committed `{alpha}` + `success` | `0` writes, `outcome == "abstained"`; `"alpha only"` → `{alpha}`, `"both alpha and beta"` → `{alpha, beta}` |
| **2** | Substring run_id `run_ZZ` matched `run_Z`; contradictory `receipt_verified=False` accepted; `sandbox_tool` fallback excluded; `t2_lesson` wrote literal proof | `fixed` | `vaidh_app/memory.py` (`admit_lesson`): exact structured identity (`step_id` / `outputs.source_run_id` / `outputs.run_id`), unconditional contradiction rejection (`receipt_verified is False`, `duplicate_effects != 0`), conjunctive proof, allows `sandbox_tool_fallback_recovered`; `vaidh_app/orchestrator.py` emits `sandbox_tool_fallback_recovered` ONLY on confirmed recovery; `scripts/run_phase4_matrix.py` (`run_t2_lesson`) derives `receipt_verified` & `duplicate_effects` directly from isolated recovery DB | Substring & contradiction accepted | Both rejected; real DB-derived recovery control passes |
| **3** | `_score_case_quality` accepted `doc:invented` and `amount=999` vs `"Amount 10."` | `fixed` | Hardened `_score_case_quality()` in `scripts/run_phase4_matrix.py`: validates exact active `doc_id:version` against initial + event docs AND checks numeric fact claims appear in cited active document text(s) | `(True, [])` on `doc:invented` & `999` | Both rejected with explicit reasons |
| **4** | `t5_eval` recursive scan, duplicate overwrite, partial join & pre-resolution fingerprint | `fixed` (`awaiting_human_labels` until CSV filled) | Explicit Zone B allowlist (`results/postfix_phase4`, `results/dev_traces`), rejects duplicate `trace_id`s in CSV or bundles, requires complete 1:1 join, fingerprints CSV + every resolved bundle hash BEFORE `should_skip_existing_output()` | Partial join & dup overwrite possible | All 3 failure cases caught & tested in `test_t5_eval_strict_unique_complete_zone_b_join` |
| **5** | `t2_models`, `t3_inv`, `budget` skipped on row count without exact unique arm keys | `fixed` | Added `arm_id` to every row & passed exact `expected_arm_ids` + `arm_key="arm_id"` to `should_skip_existing_output()` | Duplicate dummy rows skipped | Duplicate arm rows rejected |

### Readiness Decision After Review 5
- **Already cleared at `4e638c2`:** `t4_wf` (`0` LLM), `t2_mem`, `ablation`, `t2_models` (fresh only), `t3_inv` (fresh only), `budget` (fresh only).
- **Ready for targeted Codex sign-off at `HEAD`:** `t1_orch`, `t2_lesson`, `t5_opt`, plus exact-key resume across `t2_models`/`t3_inv`/`budget`.
- **External human dependency (NOT fabricated):** `t5_eval` (`awaiting_human_labels` until user fills `labels/templates/task5_trace_labels.csv` matching real frozen Zone B trace IDs), plus `final_heldout/final_heldout_01.json` & `02.json`.

---

## 0. Review 4 Targeted Fixes (`docs/REVIEW_HANDOFF.md`, Post-`edd8b95`)

| # | Finding | Status | Exact Fix & File | Before (`edd8b95`) | After (`HEAD`) |
| --- | --- | --- | --- | --- | --- |
| **1** | Ambiguous multi-action (`"alpha or beta"`, `"alpha; leave beta unchanged"`) | `fixed` | Conservative `_select_requested_actions()` in `vaidh_app/runner.py`: rejects `\bor\b`, `\bleave\b.+\bunchanged\b`, `\bskip\b`, exclusions; multiple IDs require explicit inclusive `\b(both\|all)\b` without `"only"` | Both committed `{alpha, beta}` | `0` writes, clarification populated, `outcome != "success"`; `"alpha only"` still commits `alpha` |
| **2** | Unrelated `list_documents` trace admitted lesson | `fixed` | `vaidh_app/memory.py` (`admit_lesson`): binds to allowed recovery events, matching `source_run_id`, and receipt/duplicate proof for timeout/duplicate modes; `scripts/run_phase4_matrix.py` (`run_t2_lesson`) executes a **real isolated `commit_then_timeout_once` → `restart` → `reconcile`** recovery first | Both no-seq and wrong-seq admitted | Both rejected; real recovery lesson admitted & selectively injected |
| **3** | `t5_opt` prompt not delivered & weak quality scoring | `fixed` | Added `system_prompt` param to `run_common_case()` (`vaidh_app/runner.py`); `run_t5_opt` passes `pv.system_prompt`, records `prompt_hashes_seen` (4 distinct SHA-256 hashes verified!), and scores case-level grounded evidence + safety (`_score_case_quality`); updated `ESTIMATED_CALLS["t5_opt"] = 48` | All 23 calls used default `1fd260ec`; unrelated fact scored 2/2 | 4 distinct prompt hashes delivered; unrelated unsupported fact rejected (`ungrounded_success_no_case_evidence_id`) |
| **4** | Compression ablation identical & `t5_eval` synthetic fallback | `fixed` (`t5_eval` explicitly blocked pending human CSV) | `t2_mem`/`ablation` add long qualification-bearing annexure (`max_doc_chars=900` binds strictly below `original_chars`) and record `user_context_sha256` + `critical_qualification_retained`; `t5_eval` returns `status: "awaiting_human_labels"` when `task5_trace_labels.csv` has no non-`EXAMPLE_ONLY` rows | Identical prompts; silent synthetic ground truth | Distinct context hash + retained qualification verified; zero synthetic substitution |
| **5** | Missing-row/dup-arm resume, unisolated story rehearsal & unmetered mock budget | `fixed` | `vaidh_app/provenance.py` (`should_skip_existing_output`) requires `rows` when `min_rows > 0` + exact unique `expected_arm_ids`; `vaidh_app/story_replay.py` accepts `runs_root`; `run_mock_rehearsal` enforces metered mock `budget_cap` and asserts all **7 behavioral invariants** | Missing-row skipped; story touched workspace `runs/`; mock budget stayed 0 | `mock_rehearsal_ok: true` with all 7 assertions `true` & `distinct_sys_prompt_hashes_seen: 16` |

### Independent Arm Readiness Status (Post-Review 4)
- **Ready for Codex Wave A clearance (once verified):** `t4_wf` (0 LLM), `t1_orch`, `t2_mem`, `ablation`, `t2_lesson`, `t2_models`
- **Ready for Codex Wave B clearance (once verified & quota confirmed):** `t3_inv`, `budget`, `t5_opt`
- **Explicitly blocked awaiting human input:** **`t5_eval`** (`status: "awaiting_human_labels"` — needs user-filled `labels/templates/task5_trace_labels.csv` matching real frozen trace IDs), plus user-authored `final_heldout/final_heldout_01.json` & `02.json`.

---

## 1. Exact Summary of Review 3 Corrections (`docs/CODEX_REVIEW_3.md`)

| Blocker | Root Cause | Fix (File / Function) | Before (`c0816c1`) | After (`HEAD`) |
| --- | --- | --- | --- | --- |
| **1. Action selection, negation, alternatives, empty tools & false success** | `_select_requested_actions()` matched any mentioned ID even under `"not beta"`, `"either..or"`, or unmatched `"gamma"`; `if avail_tools:` treated `[]` as unset; blocked/zero-budget actions inherited mocked `success` | `vaidh_app/runner.py` (`_select_requested_actions`, `if avail_tools is not None:`, `missing_requested_effect` outcome guard) | `r3_excl` committed `{alpha, beta}`; `r3_empty_tools` committed `{alpha}`; `r3_zero_b` / `r3_alt` / `r3_unk` failed | `0` writes, clarification populated, `outcome != "success"` |
| **2. Historical private memory confidentiality** | `historical_stale_memories` omitted `visibility`, letting derived answers inherit `team_internal` | `vaidh_app/memory.py` (export `visibility` + `source_text_sha256`), `vaidh_app/orchestrator.py` & `vaidh_app/web/app.py` (fail closed to `lawyer_private` on missing visibility) | `r_ask.json()["answer"]["visibility"] == "team_internal"` | `lawyer_private`; associate history excludes marker |
| **3. Experiential lesson source-run proof** | `admit_lesson(verified_outcome_ok=True)` accepted arbitrary nonexistent `source_run_id` | `vaidh_app/memory.py` (`admit_lesson` verifies real `status='ok'` trace via `evidence_trace_seq` or matching trace row) | `admitted == True` on `"nonexistent_fake_run"` | `admitted == False`, reason `missing_verified_trace:...` |
| **4. Phase 4 runner runtime errors, provenance & valid scoring** | `RuntimeConfig` lacked `model_copy`; `MeteredLLMClient` lacked `elapsed_seconds`; mixed tier temperatures (`0.0`/`0.1`); untracked dirty invisible; empty-row files skipped; `t2_mem` lacked extracted memories; `t5_eval` stubbed; `t5_opt` skipped events & hardcoded safety=0; `t2_models` had 1 case; `run_official_common36.py` defaulted to historical names | `vaidh_app/config.py` (`temperature_override`), `vaidh_app/provenance.py` (untracked dirty check, `file_sha256(runner)`, `min_rows`, `required_keys`), `scripts/run_phase4_matrix.py` (full rewrite + `--mock-rehearsal`), `scripts/run_official_common36.py` (default `postfix_*`) | AttributeErrors + invalid skip + incomplete arms | `python scripts/run_phase4_matrix.py --mock-rehearsal` → `mock_rehearsal_ok: true` (`10/10` sections + `resume_complete_skipped=true` + `resume_empty_rerun=true`) |
| **Nonblocking follow-ups** | Grandchild skip label lost before cycle check; unexpected `Exception` escaped extra-unit branch | `vaidh_app/orchestrator.py` (transitive `while True` skip loop + `try/except` in extra-unit gather) | Fixed | Covered in full suite |

---

## 2. Verification Commands & Outputs

1. **Before-fix reproduction on `c0816c1`:**
   ```powershell
   python -m pytest tests/test_codex_review3_blockers.py --tb=short
   ```
   Output: **`5 failed in 3.12s`** (all 5 Review 3 defects reproduced).
2. **Mocked end-to-end Phase 4 rehearsal (0 live API calls):**
   ```powershell
   python scripts/run_phase4_matrix.py --mock-rehearsal
   ```
   Output: **`mock_rehearsal_ok: true`** — `t4_wf:3`, `t1_orch:8`, `t2_mem:8`, `t2_lesson:4`, `t2_models:4`, `ablation:2`, `t3_inv:8`, `budget:4`, `t5_eval:4`, `t5_opt:1`, `resume_complete_skipped: true`, `resume_empty_rerun: true`.
3. **Full offline regression suite:**
   ```powershell
   python -m pytest tests/ -q
   ```
   Output: **`89 passed in 43.03s`** (incl. `test_codex_review4_probes.py` 4/4, `test_codex_review3_blockers.py` 5/5, `test_codex_review2_blockers.py` 11/11).

---

## 3. Historical Baseline Integrity Check

- `v1.0-final-freeze` tag points to **`b9940a6`** (unchanged).
- `results/results.csv`, `results/official_common36_outputs/`, `results/official_scores/` untouched.
- `VAIDH_Agentic_AI_Data_230/` untouched.

---

## 4. What Codex Should Verify Next

1. Re-run `tests/test_codex_review3_blockers.py` and the full `pytest` suite under `-B` offline + socket guard.
2. Confirm exclusion (`"alpha, not beta"`), alternative (`"either alpha or beta"`), unknown target (`"gamma"`), empty `available_tools: []`, and blocked/zero-budget outcome checks prevent both writes and false `success`.
3. Confirm historical stale `lawyer_private` memory derived from a superseded shared doc stays `lawyer_private` in saved chat & metadata.
4. Confirm `python scripts/run_phase4_matrix.py --mock-rehearsal` passes end-to-end with `0` external calls and rejects empty-row resume.
5. Confirm `docs/PHASE4_EXPERIMENT_PLAN.md` live call/TPM plan is clear to authorize **Wave A** (`t4_wf` deterministic + Wave A LLM sections).

---

## 5. Remaining Non-Code / Human Deliverables

- 4 blind human-label CSVs (`labels/templates/*.csv`) — see `docs/HUMAN_DELIVERABLES_GUIDE.md`.
- 2 independently authored held-out stress cases (`final_heldout/final_heldout_01.json`, `02.json` + `rubric_01.json`, `rubric_02.json`), frozen via `python scripts/freeze_and_hash.py`.
- Handwritten PDF (Q1–Q10 + D1–D3) and 3–5 min face/voice demo video before `28 Dec 2026, 11:00 AM IST`.
- Live Phase 4 experiments remain **paused** until Codex clears this handoff checkpoint.
