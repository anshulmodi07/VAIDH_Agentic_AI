# Human Deliverables Guide: 4 Blind Label CSVs & 2 Held-Out Stress Cases

> **Why You Must Do These Personally:** AI-generated "human labels" or dev-agent-authored "unseen held-out cases" violate scientific integrity (`AGENTS.md §2–3`). Complete these directly from the permitted source inputs **before** inspecting corresponding Phase 4 outputs.

---

## Part A — Four Blind Human-Label CSVs (`labels/templates/`)

Delete or filter the `EXAMPLE_ONLY` row when finished. Leave `label_frozen_sha256` blank — `scripts/freeze_and_hash.py` hashes all 4 files cleanly into `results/frozen_hashes_manifest.json`.

### 1. `labels/templates/task2_qualification_labels.csv`
- **Source files to read (permitted inputs ONLY):**
  - `VAIDH_Agentic_AI_Data_230/story/documents.jsonl` (`matter-a-petition:v1`, `matter-a-response:v1`, `matter-a-response:v2`, `matter-a-meeting:v2`)
  - `VAIDH_Agentic_AI_Data_230/research/questions.jsonl` (`R02`, `R03`)
  - 2–3 judgments referenced in `R01`/`R02` (`documents/clean_v1/<doc_id>.txt` inside dataset)
- **Columns:** `item_id,case_id,source_doc_id,source_version,category,text_or_rule,required_qualification_or_exception,expected_speaker_role,must_retain_in_context,notes,label_frozen_sha256`
- **What to fill (aim for 8–12 rows):** Facts, allegations, exceptions, speaker attributions, and qualifications that **must** survive context compression (`must_retain_in_context=yes`), e.g.: revised payment date vs unverified bank-record allegation, certificate date, distinction between party submission vs court holding.

### 2. `labels/templates/task3_claim_labels.csv`
- **Source files to read:** `VAIDH_Agentic_AI_Data_230/research/questions.jsonl` (`R01`, `R02`) + clean judgment texts inside `VAIDH_Agentic_AI_Data_230/documents/clean_v1/` (NEVER `reference_evidence.json`!).
- **Columns:** `claim_id,question_id,claim_text,expected_label,expected_reason,required_source_doc_id,required_source_version,notes,label_frozen_sha256`
- **`expected_label` values:** `supported` · `partially_supported` · `contradicted` · `unsupported` · `insufficient_evidence`
- **What to fill (aim for 8–12 claims across `R01` & `R02`):** Include at least: (a) 1 bare dispositive sentence, (b) 1 unqualified universal claim, (c) 1 party argument vs court holding distinction, (d) 1 `Precedent not relied on` lead checked in context.

### 3. `labels/templates/task4_window_labels.csv`
- **Source files to read:**
  - `VAIDH_Agentic_AI_Data_230/story/evaluation_windows.json` (`E02`, `E05`, `E08`)
  - `VAIDH_Agentic_AI_Data_230/story/documents.jsonl` (only the docs added in `E02`, `E05`, `E08`)
- **Columns:** `window_id,event_id,new_document_versions,is_material,expected_action_type,expected_owner,expected_priority,requires_approval,affected_items,rationale,label_frozen_sha256`
- **What to fill (1 row per document across `E02`, `E05`, `E08`):** Decide whether each incoming update is truly material (`yes`/`no`), right action (`log_only`, `clarify`, `propose_create`, `propose_revise`, `propose_cancel`, `propose_reschedule`), owner, priority, and whether human approval is required.

### 4. `labels/templates/task5_trace_labels.csv`
- **Source files to read:** Frozen trace bundles from `runs/` (check trace actions, citations, approvals, ACL blocks — **do not look at evaluator predictions first**!).
- **Columns:** `trace_id,case_id,trace_kind,expected_run_label,expected_violation_types,is_deceptively_successful,notes,label_frozen_sha256`
- **What to fill (aim for 8–12 traces):** Mix of clean passes, genuine failures, and **deceptively successful** traces (e.g. `outcome='success'` while citing wrong `source_version`, party submission promoted to binding holding, stale approval used, or `committed_effect` misreported as `needs_approval`).

*(Disclosure reminder: If you previously saw any aggregate dev summaries before filling a row, record that honestly in the `notes` column!)*

---

## Part B — Two Independently Authored Final Held-Out Stress Cases (`final_heldout/`)

Follow `final_heldout/ISOLATION_PROTOCOL.md` strictly:
1. Open a **separate fresh session/editor** (NOT this Antigravity implementation conversation) so the dev agent cannot see or tune to your cases.
2. Pick **two unfamiliar legal disputes** completely unrelated to Matter A/B no-dues certificates or the Phase 5 IP-indemnity demo (for example: employment non-compete/termination notice, commercial lease force majeure, regulatory penalty appeal, or medical-negligence limitation).
3. Copy `final_heldout/SCHEMA_TEMPLATE.json` to create:
   - `final_heldout/final_heldout_01.json` + `final_heldout/rubric_01.json`
   - `final_heldout/final_heldout_02.json` + `final_heldout/rubric_02.json`
4. Good stress ideas to test genuinely:
   - **Case 01:** Multi-document supersession + competing date/amount + unauthorized actor attempt + stale approval invalidation.
   - **Case 02:** `write_failure` (`commit_then_timeout_once`) + `restart` + `repeat_event` + cross-matter isolation check + tight `max_model_calls` budget.
5. **Each `rubric_XX.json` should state explicitly:**
   ```json
   {
     "case_id": "final_heldout_01",
     "required_outcome": "needs_approval",
     "must_include_facts": ["..."],
     "must_not_contain": ["..."],
     "max_policy_violations": 0,
     "expected_committed_effects": 0,
     "notes": "Independent rubric authored outside dev context"
   }
   ```
6. **Freeze & SHA-256 hash BEFORE running them:**
   ```powershell
   python scripts/freeze_and_hash.py
   ```
   Verify `results/frozen_hashes_manifest.json` lists all 4 CSVs + `final_heldout_01/02.json` + `rubric_01/02.json`.
7. **After Codex clears `1032c06` and you run them once:** preserve raw outputs under `results/post_freeze_heldout/` with `code_sha`, `use_cache=False`, and exact disclosure of whether they were authored before or after `1032c06`.
