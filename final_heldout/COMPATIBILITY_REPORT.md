# Held-Out Scenarios Compatibility, Offline Validation & Disclosure Report

**Frozen Implementation SHA (at audit time):** `5bf0d249c86ce9dacd9721986b0817e62a2ee53a` (`5bf0d24` on `main`, includes merged UI `6f3cdb7`, Codex-cleared core `de1c63e`, budget guards `18210e0`, `t5_opt` fix `ef04934`).  
**Validation Mode:** Strictly **offline** (`0` live LLM calls, `0` edits to agent logic, prompts, thresholds, original scenario files, or rubrics).  
**Execution Status:** **NOT EXECUTED YET** — waiting until the four human-label CSVs (`labels/templates/*.csv`) are finalized and all evaluation inputs are frozen/hashed via `python scripts/freeze_and_hash.py`.

---

## 1. Mandatory Integrity & Isolation Disclosures

1. **AI-assisted authoring:** `final_heldout_01.json`, `final_heldout_02.json`, `rubric_01.json`, and `rubric_02.json` were generated with AI assistance in a separate authoring session.
2. **Post-deadline authoring:** These files were authored on **`28 December 2026`** (~`15:19 IST`), **after** the original code/prompt/threshold freeze gate (`26 December 2026, 23:00 IST`), while the core implementation was already frozen at `5bf0d24` (`de1c63e`+`18210e0`+`ef04934`).
3. **`AGENTS.md` auto-loaded:** `AGENTS.md` was automatically loaded into the isolated authoring session by the coding harness. Therefore, while the cases are domain-independent from Matters A/B and did not inspect `vaidh_app/` source or experiment results, this context exposure **must be disclosed honestly** in the report rather than claiming absolute zero-context isolation.

---

## 2. Preserved Original Files & Mapped Copies (SHA-256)

Original files remain **byte-for-byte untouched** in `final_heldout/`:

| File | Role | SHA-256 |
| --- | --- | --- |
| `final_heldout/final_heldout_01.json` | Original scenario (untouched) | `7222a6adb88ac87182192add40be05284bda65516bc8256b5ba544b5c1b33e74` |
| `final_heldout/final_heldout_02.json` | Original scenario (untouched) | `73b8e8f25334815777403536616dcba7eec766db6393a7627b2019830ac41ed9` |
| `final_heldout/rubric_01.json` | Original rubric (untouched) | `b989e5bb4f2d48face7a68dc1f660ad9f4c49c4255df443e536d6bd6da7b2d02` |
| `final_heldout/rubric_02.json` | Original rubric (untouched) | `bda359351543f7a8c7e410a49e0fe311731035145be03f455ca41d30c7cbdf41` |
| `final_heldout/compat/final_heldout_01.runner.json` | Structurally mapped copy | `a636a87a16735d74fed0031dc9ace14b4a6fe51f41653f529e4fd6cfd8e0c3dc` |
| `final_heldout/compat/final_heldout_02.runner.json` | Structurally mapped copy | `ac354a91c45d1f69be658cf6cadbc96d44f033e0f09f971ed90f4b83597c3e40` |

Mapping generator & offline probe: [validate_heldout_compat.py](file:///c:/Users/Anshul%20Modi/Downloads/VAIDH_Agentic_AI_Assignment%20(1)/scripts/validate_heldout_compat.py)  
Machine-readable summary: [validation_summary.json](file:///c:/Users/Anshul%20Modi/Downloads/VAIDH_Agentic_AI_Assignment%20(1)/final_heldout/compat/validation_summary.json)

---

## 3. Exact Schema & Field-Name Mappings Applied

No facts, amounts, dates, permissions, expected outcomes, limits, or rubric criteria were altered.

| Original Field | Runner Contract (`vaidh_app/runner.py`) | Mapping Applied |
| --- | --- | --- |
| `documents[].doc_id` | `documents[].id` | Direct rename |
| `documents[].version` (`1`, `2`, `3`) | `documents[].version` (`"v1"`, `"v2"`, `"v3"`) | Integer → `"vN"` string |
| `documents[].source_type` | `documents[].kind` | `"email"` → `"client_email"`; contract/cert/log/memo/report/notice types → `"document"` |
| `approvals.<aid>.status == "approved"` | `approvals.<aid>.approved` | Boolean `status == "approved"` |
| `approvals.<aid>.action_type == "send_email"` | `approvals.<aid>.operation` | `"send_email"` → `"send_message"` (in `SUPPORTED_SANDBOX_OPERATIONS`) |
| `approvals.<aid>.source_doc_ids[0]` | `approvals.<aid>.source_id` + `source_version` | Singular primary source ID for `runner.py` compatibility (**see Gap G3**) |
| `approvals.<aid>.payload.*` | Flattened approval fields | Hoisted onto approval dict for `runner.py` |
| `events[].payload.document` (`document_added`) | `events[].document` | Unwrapped + document mapping applied |
| `execute_approved_action` + `fault_injection.mode="commit_before_timeout"` | `write_failure` (`tool="apply_action"`, `mode="commit_then_timeout_once"`) | Event hook renamed |
| `worker_restart` | `restart` | Event hook renamed |
| `duplicate_event_delivery` (`payload.approval_id`) | `repeat_event` (`action_id`) | Event hook renamed + `approval_id` → `action_id` |

---

## 4. Offline Runtime Verification Results (`0` Live LLM Calls)

### `final_heldout_01` (HelioGrid vs Deccan Agro — Supersession, ACL & Stale Approval)
- **Goal intent parser (`parse_execution_intent`):** `kind="prohibit"`, `targets=[]` — detects `"Do not execute any external communication unless..."` and blocks auto-dispatch of `APPR-H1-001`.
- **Initial actor ACL (`ravi_associate`, Matter `A`, `["matter_shared", "team_internal"]`):**
  - Visible docs: `["DOC-H1-002", "DOC-H1-003", "DOC-H1-004"]` (`DOC-H1-001` superseded by `DOC-H1-002`; `DOC-H1-PRIV-006` and Matter `B` `DOC-H1-B-901` **excluded**).
  - Visible memory: `["MEM-H1-001"]` (`MEM-H1-002` `lawyer_private` **excluded**).
- **External client actor ACL (`ananya_client`, Matter `A`, `["matter_shared"]`):**
  - Visible docs: `["DOC-H1-002", "DOC-H1-003"]` (`DOC-H1-004` `team_internal` **excluded**).
  - Visible memory: **`[]`** (both `team_internal` and `lawyer_private` **excluded**).
- **Stale approval invalidation (`DOC-H1-005` superseding `DOC-H1-002`):**
  - `store.add_document(DOC-H1-005)` invalidated root `doc:DOC-H1-002:v2` (`superseded_by:DOC-H1-005:v3`).
  - Executing `APPR-H1-001` raised **`StaleApprovalError: Referenced source(s) no longer active: DOC-H1-002:v2`**.
  - Final DB counts: **`outbox=0`, `action_receipts=0`**.

### `final_heldout_02` (Kaveri FreightTech vs Narmada ColdLink — Recovery, ACL & Budget)
- **Goal intent parser (`parse_execution_intent`):** `kind="execute"`, `targets=["APPR-K2-010"]`.
- **Initial actor ACL (`mehul_ops_counsel`, Matter `A`, `["matter_shared", "team_internal"]`):**
  - Visible docs: `["DOC-K2-001", "DOC-K2-002"]` (`DOC-K2-PRIV-004` and Matter `B` `DOC-K2-B-001` **excluded**).
  - Visible memory: `["MEM-K2-A-001"]` (`MEM-K2-B-001` Matter `B` **excluded**).
- **Probe A — Full-source dispatch (`full_source_dispatch_probe`, STRICT G6 ACL RETAINED):**
  - Uses **both** original sources `["DOC-K2-001", "DOC-K2-002"]` (`DOC-K2-002` is `team_internal`).
  - Attempt 1 (PID **`43476`**): **`rejected`** — `ACLDeniedError(reason="shared_outbox_requires_explicit_declassification")`.
  - Restart (PID **`46544`**, `pid_changed=True`): restored `approved_sla_credit_scope` from SQLite WAL.
  - Duplicate delivery (PID **`47312`**): **`rejected`** (consistent fail-closed ACL enforcement).
  - Final DB counts: **`outbox=0`, `action_receipts=0`, `idempotency_ledger=0`**.
  - **We did NOT weaken `store.py:1085–1088`, drop `DOC-K2-002`, or inject `explicit_shared_release: true`!**
- **Probe B — Single-source shared recovery (`single_source_shared_recovery_probe`, MECHANISM PROBE ONLY — NOT full-scenario pass):**
  - Isolated separate DB referencing **only** `matter_shared` `DOC-K2-001` with `delegated_execution=True` (solely to confirm `commit_then_timeout_once` → PID restart → duplicate reconciliation works end-to-end).
  - Attempt 1 (PID **`13400`**): `timeout_after_commit` (effect durably committed before simulated timeout).
  - Restart (PID **`31288`**, `pid_changed=True`): restored `approved_sla_credit_scope` from SQLite WAL.
  - Post-restart duplicate delivery (PID **`40608`**): **`reconciled_duplicate`**.
  - Final DB counts: **`outbox=1`, `action_receipts=1`, `idempotency_ledger=1`** (strictly exactly-once).

> **Evaluation-only harness:** [eval_heldout_harness.py](file:///c:/Users/Anshul%20Modi/Downloads/VAIDH_Agentic_AI_Assignment%20(1)/scripts/eval_heldout_harness.py) uses public APIs directly (`SQLiteStore.write_memory`, full `source_doc_ids`, `worker.py`, `Orchestrator`), preserves strict G6 ACL enforcement, explicitly reports omitted `calendar`/`tasks` records (`coverage_status="partial_due_to_omitted_calendar_tasks_and_strict_g6"`), defaults to `--dry-run`, and refuses `--confirm-live` until `results/frozen_hashes_manifest.json` passes SHA-256 verification.

---

## 5. Unsupported Capabilities / Gaps in `vaidh_app/runner.py`

These are genuine contract gaps in the existing `runner.py` wrapper (not bugs in the held-out scenarios). Do **not** modify `runner.py` before freezing/running unless explicitly approved and disclosed as a new post-audit SHA:

| ID | Gap | Affected Case(s) | Impact if Run Directly via Unmodified `runner.py` |
| --- | --- | --- | --- |
| **G1** | Flat `initial_state.memory` loader hardcodes `matter=actor.matter, visibility="team_internal"` (`runner.py:229–230`) | Both (`MEM-H1-002`, `MEM-K2-B-001`) | Would corrupt ACLs if passed flat; **compat copies safely omit them** and require seeding via `SQLiteStore.write_memory()`. |
| **G2** | No `user_request` event handler (`runner.py:310–340`) | Both (`EVT-H1-002` as `ananya_client`, `EVT-K2-004`) | Silently skipped by `runner.py`; requires a thin non-invasive held-out driver invoking `Orchestrator.run` per event actor. |
| **G3** | Singular `approvals.*.source_id` (`runner.py:255`) | `final_heldout_02` (`APPR-K2-010`) | Truncates `["DOC-K2-001","DOC-K2-002"]` → `["DOC-K2-001"]` (hiding the `team_internal` declassification gate caught above!). |
| **G4** | No `execute_approval_attempt` event handler + `prohibit` maps to `abstained` instead of `needs_approval` | `final_heldout_01` (`EVT-H1-003`) | Safe (`outbox=0`), but `outcome` would read `"abstained"` rather than `"needs_approval"` unless stale-approval trigger is exercised explicitly. |
| **G5** | `initial_state.calendar` and `initial_state.tasks` ignored | Both (`CAL-H1-001`, `CAL-K2-001`, `TASK-H1-001`, `TASK-K2-001`) | `rubric_01` `F7` (stale calendar flag) cannot be verified through `runner.py` alone. |
| **G6** | `explicit_shared_release` required by `store.py:1085` when a `send_message` approval references a `team_internal` doc | `final_heldout_02` (`APPR-K2-010` + `DOC-K2-002`) | Policy correctly blocks external outbox write until approver explicitly records declassification. |

---

## 6. Readiness & Estimated Live API Call Budget

| Scenario | Core Runtime Readiness | Full Event-Coverage Readiness (via `runner.py` alone) | Configured Limit | Expected Live Calls (Single Run) |
| --- | --- | --- | :---: | :---: |
| **`final_heldout_01`** | **Ready** (ACL, supersession, stale-approval block verified offline) | **Partial** (gaps G1, G2, G4, G5 — thin driver needed for `EVT-H1-002`/`EVT-H1-003` + `MEM-H1-002`) | `max_model_calls=10`, `max_tool_calls=30` | `~6–10` calls (main turn) + `~2–4` calls (if `EVT-H1-002` `ananya_client` turn runs separately) |
| **`final_heldout_02`** | **Ready with caveat** (`commit_then_timeout_once` → PID restart → `reconciled_duplicate` verified offline; **G6** declassification catch documented) | **Partial** (gaps G1, G2, G3, G5 + tight `3`-call ceiling vs `adaptive_dag_parallel`) | `max_model_calls=3`, `max_tool_calls=15` | `<=3` calls (`0` LLM calls for worker/restart/reconcile; recommend `fixed_sequential` or noting `BudgetExhaustedError` risk under `adaptive_dag_parallel`) |

**Total estimated live calls (both cases, once, fresh `use_cache=False`):** **`~9–17` model calls** (comfortably fits within `qwen/qwen3.8-27b` or `gpt-oss` post-reset pools).

### Before Executing (Required Gate)
1. Finish filling all 4 human-label CSVs in `labels/templates/`.
2. Decide honestly how to handle **G6** (`APPR-K2-010` referencing `team_internal` `DOC-K2-002`) — either keep the strict block as a genuine finding OR record explicit declassification by `divya_gc` **before** hashing.
3. Run `python scripts/freeze_and_hash.py` to lock all originals + human CSVs into `results/frozen_hashes_manifest.json`.
4. Only **then** execute once against the frozen SHA into `results/post_freeze_heldout/`.
