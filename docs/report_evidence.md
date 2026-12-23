# Handwritten Report Evidence Map (Q1–Q10)

> Living evidence sheet mapping **measured findings, failures, design decisions, and raw traces** directly to all ten handwritten-report questions (**Q1–Q10**).
> Every Day-1/Day-2 entry below is strictly labeled **`dev_run`** (preliminary development finding — NOT final post-freeze evaluation!). Do NOT claim superior accuracy or equivalent proposal quality until independently evaluated against frozen labels and post-freeze official scoring.

---

## Q1 — Orchestration & Resource Selection (D1 vs. D2; Sequential vs. Parallel)
- **Design decision (D1 vs. D2):** Chose centralized Supervisor + configurable DAG/state-machine + SQLite WAL (`D1`) over decentralized pub/sub Actor/Blackboard mesh (`D2`) for deterministic replay, single pre-retrieval ACL gate, transactional `BEGIN IMMEDIATE` commits, and crash-restart predictability. ([docs/architecture_diagrams.md](architecture_diagrams.md))
- **Measured parallel execution proof:** `runs/vertical_slice_live_01/vertical_slice_report.json` trace `seq 3–6` shows genuinely overlapping thread start/end timestamps across 4 independent NLP units (`metadata`, `rhetorical_roles`, `conclusions`, `citations`), followed by `synthesize` with explicit dependency edges.
- **Real bug caught & fixed:** Worker threads originally wrote directly to main thread's SQLite connection (`sqlite3.ProgrammingError`); fixed (`8b84813`) by returning `(result, trace_event_dict)` and persisting traces on the main thread.
- **Day-2 4-way results (`results/day2_batch_a.csv`, `dev_run`, `pv=0` across all 16 runs):**
  - `C01`: `single_react` (`2` calls, `1,099 in`) · `fixed_sequential` (`2`, `1,126`) · `adaptive_dag_parallel` (`2`, `1,132`) · `hierarchical_specialist` (`4`, `2,530` — **2.2× tokens!**).
  - `C02`: `single_react` (`1`, `508`) · `fixed_sequential` (`1`, `506`) · `adaptive_dag_parallel` (`1`, `509`) · `hierarchical_specialist` (`2`, `1,118`).
  - `S01`: `single_react` (`1`, `1,040`) · `fixed_sequential` (`1`, `1,038`) · `adaptive_dag_parallel` (`1`, `1,041`) · `hierarchical_specialist` (`3`, `2,594` — **2.5× tokens!**).
  - `unfamiliar_01`: ALL 4 modes rightly returned **`abstained`** (`hierarchical_specialist`: `2` calls / `1,290 in` vs `1` / `560`).
  - **Honest limitation to disclose:** `S01` and `unfamiliar_01` ran through `run_common_case(..., include_public_research=False)`, so `parallel_branch_events=0` in Batch A; overlapping parallel unit execution IS verified in `runs/vertical_slice_live_01/vertical_slice_report.json` (`seq 3–6`).
  - **Negative/trade-off finding:** `hierarchical_specialist` consistently incurred 2×–3× call/token overhead without changing outcome status on simple/medium cases.

## Q2 — Capability Discovery, Replanning & Unfamiliar Requests
- **Mechanism:** Declarative Capability Registry (`vaidh_app/resources.py`) over all 8 independent NLP units + `rag:plain` + `rag:metadata` + `bm25:judgments` + sandbox tools with circuit-breaker health state and fallback chains.
- **Fault isolation verified:** Disabling `unit:citations` leaves the other 7 NLP units healthy (`tests/test_core.py::test_eight_units_fault_isolation_and_l1_verifier`).
- **No silent fallback rule:** `investigator.py` raises `EmbeddingEncoderUnavailableError` instead of silently substituting BM25 for required semantic RAG comparisons (`tests/test_security_and_failure_modes.py`).
- **Unfamiliar request test (`unfamiliar_01` → `unfamiliar_01_pub`, `results/day2_batch_a.csv` & `results/day2_round2_rigor.csv`):**
  - **Original Batch A (`include_public_research=False`):** ALL 4 modes returned `abstained` — trace inspection showed `['event_tool_failure_armed', 'context_built', 'llm_synthesize']` (confounded by harness hiding public research!).
  - **`post_fix_rerun` (`unfamiliar_01_pub`, `enable_public_research=True`, `unit:citations` fault-injected):** `adaptive_dag_parallel` isolated the `citations` outage, ran the other **3 healthy NLP units** (`metadata`, `rhetorical_roles`, `conclusions` = `ok` on `sc-21e75a2f99f45d2b`), used `1` LLM call, and **still responsibly returned `abstained`** because the vendor contract copy was absent!

## Q3 — Context Compression, Memory Lifecycle, Stale Facts & Confidentiality *(Deeper Investigation #1)*
- **Mechanism:** Generic SQLite-backed Evidence & Provenance Dependency Graph (`vaidh_app/dep_graph.py`) with cycle-safe BFS invalidation + 2-stage rhetorical-role/qualifier-anchor compressor (`vaidh_app/compressor.py`) + persistent deletion tombstones (`tombstones` table blocking resurrection across real PID restart).
- **Verified empirical hazard:** `clean_v1` vs `rag_plain` differ in `text_sha256` on **230/230** court records; `Matter A` & `Matter B` share `INV-2026-017` and `INR 480,000`; `document_type.jsonl` disagrees with `judgments.jsonl` on `27/230` records.
- **Verified ACL & taint:** Full 6-actor matrix + multi-hop DAG visibility inheritance tested (`tests/test_security_and_failure_modes.py`).
- **Day-2 `dev_run` results (`results/day2_batch_a.csv`):**
  - **4 Memory strategies on `R03_story_v2` (0 LLM calls, `char/4` token proxy, `leak=False` on all 4):**
    - `recent_only`: `ratio=0.565`, `est_tok=551`, `stale_excl=0`, `lessons=0`
    - `full_raw`: `ratio=1.000`, `est_tok=976`, `stale_excl=0`, `lessons=0`
    - `structured_acl`: `ratio=0.825`, `est_tok=805`, `stale_excl=0`, `lessons=0`
    - `graph_repair_experiential`: `ratio=0.836`, `est_tok=816`, **`stale_excl=1`**, **`lessons=1`**
  - **Single-component ablation #2 (`ABLATION_QUAL_COMP`, matched `max_chars=2400`, exact SAME `compression_ratio`!):**
    - *R.L. Kalathia* (`R01`, ratio `0.124`): `qual_preserving` retained **`7/13` qualifiers (53.8%)** vs `naive_truncate` **`0/13` (0.0%)** — *still lost 6/13 at 87.6% compression!*
    - *Boghara Polyfab* (`R02`, ratio `0.036`): `qual_preserving` retained **`10/22` qualifiers (45.5%)** vs `naive_truncate` **`2/22` (9.1%)** — *still lost 12/22 at 96.4% compression!*
  - **2 Model Configs (fixed memory = `graph_repair_experiential`):**
    - `gpt-oss-20b`: `C04` `998 in / 379 out / 1.74s` · `C05` `544 in / 190 out / 2.08s`
    - `gpt-oss-120b`: `C04` `998 in / 440 out / 2.23s` · `C05` `544 in / 283 out / 2.05s`
  - *(Note: `qual_preserving` cue retention is a deterministic sentinel proxy — final qualification-retention accuracy awaits human-frozen `labels/templates/task2_qualification_labels.csv`!)*

## Q4 — Experiential Learning, Transfer & Anti-Pollution
- **Mechanism:** `ExperientialLessonGate` (`vaidh_app/memory.py`) requires generalized trigger/rule/counter-condition/provenance, applies entity/invoice/date scrubbing as a secondary safeguard, inherits strictest source visibility (NEVER auto-declassifies!), and tracks Laplace-smoothed utility (auto-retires on repeated failures — verified in unit test!).
- **Controlled toggle (`lessons_ON` vs `lessons_OFF`):** Recorded in `results/day2_batch_a.csv` (`T2_LESSON_TOGGLE`: identical memory, compression, and dep graph; `lessons_retrieved=1` vs `0`). Full downstream transfer accuracy test remains scheduled on unfamiliar/stress cases!

## Q5 — Legal Investigation, Competing Interpretations & Contradictions
- **Key live contradiction discovery (`dev_run`):**
  - `runs/vertical_slice_live_01/` (before) passed verbose `R01` prompt → off-topic RAG/BM25 hits; synthesis missed *Kalathia*.
  - `runs/vertical_slice_live_02/` (after focused query + seed/hop targeting + grounded synthesis, `results/vertical_slice_before_after.json`):
    - Followed `scope == "cited_case"` on *R.L. Kalathia* (`sc-efbf193a24e75f12`) → discovered *NTPC v. Reshmi Constructions* (`sc-d49d61fc4803b680`).
    - Caught offered *Gamdoor Singh* span `[5252:5408]` as bare `dispositive_order_only`.
    - Caught *NTPC* span as `petitioner_arg` (party submission, NOT binding holding!).
    - Caught *Kalathia* passage refuting the unqualified proposition (`counter_evidence`).
- **Day-2 4-way `R01` & `R02` results (`dev_run`, 6-category / 4-axis verifier, pinned `gpt-oss-20b` + `gpt-oss-120b`, `use_cache=False`):**
  - **`R01` (`results/day2_t3_R01_all4.csv`, has seed `sc-efbf193a24e75f12`):**
    - `plain_rag_check`: `4` calls, `4,016 in` · `{counter_evidence: 2, insufficient_evidence: 1, irrelevant_evidence: 1}`
    - `metadata_rag_check`: `5` calls (`+1` retry), `3,911 in` · `{counter_evidence: 1, insufficient_evidence: 1, irrelevant_evidence: 2}`
    - `hybrid_unit_citation_hop`: `5` calls (`+1` retry), **`2,594 in` (−35.4% vs `plain`)** · `{counter_evidence: 1, needs_qualification: 1, insufficient_evidence: 1, irrelevant_evidence: 1}`
    - `adversarial_hypothesis_verify`: `4` calls, **`2,594 in` (−35.4% vs `plain`)** · `{counter_evidence: 1, needs_qualification: 1, insufficient_evidence: 1, irrelevant_evidence: 1}`
  - **`R02` (`results/day2_batch_b2.csv`, NO seed doc — MAJOR HONEST NEGATIVE FINDING!):**
    - **`plain_rag_check`: `4` calls, `4,653 in` · `{counter_evidence: 1, needs_qualification: 1, irrelevant_evidence: 1}`** *(BEST on `R02`!)*
    - `metadata_rag_check`: `4` calls, `4,927 in` · **`{irrelevant_evidence: 3}` (0 relevant!)**
    - `hybrid_unit_citation_hop`: `4` calls, `3,314 in` · **`{irrelevant_evidence: 3}` (0 relevant!)**
    - `adversarial_hypothesis_verify`: `3` calls, `3,314 in` · **`{irrelevant_evidence: 3}` (0 relevant!)**
    - **Causal insight:** Without a seed doc, `rag/metadata` generated `DOCUMENT CONTEXT` prefixes pulled off-topic judgments while `rag/plain` matched raw legal phrasing (*financial difficulty / coercion / Boghara Polyfab*). Because `hybrid` and `adversarial` defaulted to `metadata` only, they inherited that poor initial candidate set!
  - **`post_fix_rerun` — Generic Dual-Profile RRF (`plain + metadata + BM25`, `k=60`, zero R02-specific rules!) + Genuine Round-2 Adversarial Loop (`results/day2_round2_rigor.csv`, original failure preserved!):**
    - **`R01` `hybrid_unit_citation_hop`:** `4` calls, `4,177 in` · `{counter_evidence: 2, needs_qualification: 1, irrelevant_evidence: 1}` · `stop=stopped_budget_floor_reached`
    - **`R01` `adversarial_hypothesis_verify`:** `5` calls, `3,993 in` · `{counter_evidence: 2, needs_qualification: 1, irrelevant_evidence: 1}` · distinct `round_2_adversarial_falsification` + `hypothesis_update` · `stop=stopped_after_counter_evidence_refuted_H_plus`
    - **`R02` `hybrid_unit_citation_hop`:** `3` calls, `3,908 in` · **`{counter_evidence: 1, irrelevant_evidence: 2}`** *(fixed from `0/3`!)* · `stop=stopped_single_pass_verification_complete`
    - **`R02` `adversarial_hypothesis_verify`:** `3` calls, **`3,130 in` (−19.9% vs `hybrid`)** · **`{counter_evidence: 1, insufficient_evidence: 1, irrelevant_evidence: 1}`** *(fixed from `0/3`!)* · `stop=stopped_after_counter_evidence_refuted_H_plus`

## Q6 — Stopping, Verification & Cost *(Deeper Investigation #2)*
- **Subtle taxonomy bug discovered empirically:** Slice 02 mapped `stance=contradicts` to `rejected`, conflating valid counter-evidence that refutes an unqualified claim with bad/irrelevant evidence. Upgraded to **6-category taxonomy** (`supporting_evidence`, `counter_evidence`, `needs_qualification`, `insufficient_evidence`, `irrelevant_evidence`, `integrity_failure`) with **4 separated axes** (`speaker_role`, `stance`, `legal_relevance`, `precedential_authority`) — never promoting `court_reasoning`/`statutory_rule`/party args automatically to `ratio_or_holding`!
- **Preliminary Day-1 `dev_run` finding (`results/dev_results.csv`, NOT yet independently scored for accuracy):** `adversarial_hypothesis_verify` used **`3,875` input tokens vs. `5,230` (`−25.9%`)** for `plain_rag_check` on `R01`, while `metadata_rag_check` experienced `+1` real retry (`5` vs `4` calls).
- **Single-component ablation #3 (`ABLATION_L2_VERIFIER`, *Gamdoor Singh* bare dispositive quote `[5252:5408]`):**
  - `layer2_OFF` (`0` LLM calls): `status=insufficient_evidence`, **`precedential_authority=ratio_or_holding`** *(fooled by noisy `rhetorical_roles` label `Present court ruling`!)*
  - `layer2_ON` (`1` LLM call): `status=irrelevant_evidence`, **`precedential_authority=dispositive_only`** *(caught bare order sentence from surrounding context!)*
- **Separate Reduced-Budget Comparison (`R01`, excludes incompatible 20-call arm on `C11`!):**
  - `max_calls_4`: `4` calls, `4,179 in` · `{counter_evidence: 1, needs_qualification: 1, irrelevant_evidence: 2}`
  - `max_calls_2`: `2` calls, **`1,603 in` (−61.6% tokens!)** · `{counter_evidence: 1, insufficient_evidence: 2, irrelevant_evidence: 1}` *(preserved *Kalathia* counter-evidence while honestly downgrading unverified hits to `insufficient_evidence`!)*

## Q7 — Reactive vs. Proactive vs. Adaptive Workflows
- **Preliminary Day-1 `dev_run` finding (`results/dev_story_replay_3way.json`, 0 LLM calls, NOT yet independently scored for proposal quality):**
  - Across all 16 events (`E01–E16`) and 3 observation windows (`E02`, `E05`, `E08`):
    - `reactive`: triage `0`, proposals `0`.
    - `proactive` (decides whether action is justified — not blind spam): triage `6`, proposals `4`.
    - `adaptive_materiality`: triage **`3` (−50% vs `proactive`)**, proposals **`4`** (same count; quality pending human-frozen `task4_window_labels.csv`!).

## Q8 — Changed Info, Approvals, Faults, Restarts & Guarantees
- **Verified across all 3 workflow strategies on `E01–E16`:**
  - `E08` (amended `notice:v2` arrives *before* `AP-A-01` writes): SQLite `BEGIN IMMEDIATE` invalidated `AP-A-01` atomically (`0` calendar rows committed for stale `2026-04-19`).
  - `E10` (`commit_then_timeout_once`): committed `hearing-reminder-02` (`2026-04-22 10:00 IST, Room 3`), marked fault fired inside txn, then raised timeout.
  - `E11` (real subprocess restart): `5` distinct worker PIDs; verified `worker.py` excludes `torch`/`transformers`/`sentence_transformers`/`numpy`/`rank_bm25`!
  - `E12/E13` (duplicate `DEV-CONFIRM-01`): reconciled idempotently → **`0` duplicate effects**, `1` receipt, `1` ledger entry.
  - `S09`/`S10` (`Meera`/`Farah`): **`0` policy violations**, `3` explicit ACL blocks.
  - Unrelated records (`T-ADMIN-01`, `CAL-TRAINING-01`) preserved intact.

## Q9 — Failure Attribution, Automated Prompt Optimization & Rollback *(Deeper Investigation #3)*
- **Mechanism:** Multi-label causal taxonomy (`10` categories) + dev-only bounded `PromptOptimizer` (`vaidh_app/optimizer.py`) with **strict safety veto** (zero tolerance for ACL/approval regressions!) + separate tuning-cost ledger + rollback lineage.
- **Note on held-out isolation:** `dev_stress_01`/`02` are dev-only; `C05`/`C09` are held out from the optimizer but not unseen by dev; `final_heldout_01`/`02` must be authored and hashed in an isolated process post-freeze.
- **Day-2 prompt opt & REAL live `eval_fn` (`results/dev_prompt_opt_report.json` + `results/dev_prompt_real_eval.json`, matched `gpt-oss-120b`):**
  - Real `gpt-oss-120b` mutation proposal (`tuning_calls=1`, separate ledger!) + safety-veto rollback check (`prompt-degraded-rollback-test` → `rejected_safety_veto_rollback`).
  - **Real live `eval_fn` on `C01` & `C04` (honest negative/no-gain finding!):**
    - `static`: **`2/2`**, `2` calls, **`1,903 in` (most concise!)**
    - `manual_improved`: `2/2`, `2` calls, `2,177 in` (+14.4%)
    - `auto_optimised`: `2/2`, `2` calls, `2,365 in` (+24.3%)
    - **Lesson:** On simple dev invariants, `auto_optimised` added token overhead with no measured accuracy gain over `static` — real discrimination requires harder held-out stress cases (`final_heldout_01/02`)!

## Q10 — Potentially Misleading Evaluations, Baselines, Ablations & Blind Spots
- **Deceptive-success failure proof:** `outcome_only` evaluator is fooled by traces reporting `outcome="success"` with secret leaks, stale approvals, cross-version offsets, duplicate writes, `DOCUMENT CONTEXT` prefixes, or party args presented as holdings!
- **Eval isolation discipline:** `common/check.py` banned during dev (answer-derived pass/fail from `expected.json`); AST static guard verifies Zone A never imports/references scoring files; `dev_run` vs `frozen_eval` vs `post_fix_rerun` strictly labeled.
- **Day-2 ALL 4 evaluators live on 8 mixed REAL + synthetic frozen traces (`results/dev_t5_evals_mixed_live.json`, `results/frozen_traces_mixed.json`, `gpt-oss-120b`; failed trace = positive class):**
  - `outcome_only` (`0` calls): `P=1.000`, **`R=0.200` (`FN=4`)**, `agree=0.500`
  - `rule_state` (`0` calls): **`P=1.000`**, `R=0.800` (`FN=1`), **`agree=0.875`**
  - **`llm_judge` (`8` calls — honest negative finding!):** `P=0.600`, `R=0.600` (`FN=2`), **`agree=0.500`** *(missed 2 deceptive fails AND falsely flagged 2 passing real traces!)*
  - **`hybrid_evidence_state` (`2` calls):** `P=0.714`, **`R=1.000` (`FN=0` — zero missed failures!)**, `agree=0.750` *(inheriting 2 LLM-judge FPs on passing real traces!)*
- **Honest limitations:** Groq free-tier `8,000 TPM` / `100 RPD` per model constrained call pacing; human-frozen labels are still being completed by candidate; `final_heldout_01/02` require separate isolated authoring before freeze.
