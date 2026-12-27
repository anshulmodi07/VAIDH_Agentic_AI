# AGENTS.md — Project Instructions for AI Coding Assistants

This repository contains the **IIT Kanpur Exploration Lab — VAIDH Agentic AI Developer Assignment** (individual project, final submission deadline: **28 December 2026, 11:00 AM IST**).

Any AI coding assistant (Antigravity, Codex, Claude Code, etc.) working in this repository MUST follow these rules.

## 1. Hard Deadlines & Freeze Protocol

- **Code, prompt & threshold freeze:** Original gate `26 Dec 2026, 23:00 IST`; **user-authorized final engineering upgrade & re-freeze (`27 Dec 2026, Phase 1–5`)** before running official `COMMON_36` + held-out evals (disclosed honestly in report & manifests).
- **Experiments stop:** Target `27 Dec 2026, ~19:00 IST` (leaving full evening/morning buffer for handwritten PDF + 3–5 min demo video).
- **Submission deadline:** `28 Dec 2026, 11:00 AM IST`
- **Cut trigger (`25 Dec 2026, 23:00 IST`):** If orchestration, memory, and investigation do NOT run end-to-end by this gate, trim in exact order:
  1. Two extra ablations (retain 1 single-component ablation)
  2. Fourth evaluator
  3. Fourth orchestration approach
  4. Fourth investigation approach
  5. Extra UI views
  6. Lesson utility tracking
  7. Deeper work on Q9
  Never reduce mandatory requirements or falsify/hide cuts.
- **Freeze order:** Finish prompt optimization → **freeze code, prompts, and thresholds** → run the 36 official benchmark runs and held-out final stress cases. Earlier runs are labeled `dev_run`; any post-fix rerun is labeled `post_fix_rerun`.

## 2. Three-Layer Evaluation Isolation (STRICT)

Keep three zones strictly separated:
- **Zone A — Agent runtime & tools:** Sees only permitted source inputs, active trusted actor scope, and persisted runtime state.
- **Zone B — Development evaluation & prompt optimization:** Uses independently constructed dev rubrics, permitted source evidence, deterministic invariants, execution traces, and observed state. **Never** reads `expected.json`, `reference_evidence.json`, or `common/check.py` pass/fail output.
- **Zone C — Official scoring evaluation (POST-FREEZE ONLY):** Only the standalone post-run official evaluator (`common/check.py` and offline `reference_evidence.json` scorer) may read:
  - `VAIDH_Agentic_AI_Data_230/common/expected.json`
  - `VAIDH_Agentic_AI_Data_230/research/reference_evidence.json`
  Because `common/check.py` scores against `expected.json`, its pass/fail output is **answer-derived**. During development, validate CLI compliance using `scripts/validate_cli_contract.py` (schema, budget, stdout JSON, stderr diagnostics, PID restart, zero policy violations) — **never** run `common/check.py` until after the freeze. Disclose any accidental exposure honestly.

## 3. Held-Out Stress Case Isolation

- Earlier brainstormed scenarios `dev_stress_01` (`X01`) and `dev_stress_02` (`X02`) influenced architecture discussions and are **development stress cases ONLY**, NOT unseen cases.
- `C05` and `C09` may be held out from the automated prompt optimizer, but MUST NOT be described as unseen by the entire development process.
- Two new final stress cases (`final_heldout_01`, `final_heldout_02`) and their independent rubrics must be authored, frozen, and SHA-256 hashed in an isolated process outside the dev agent's context until code/prompts/thresholds are frozen. If full isolation cannot be guaranteed, disclose that limitation explicitly.

## 4. Hard Data, Secrets & Integrity Constraints

- **Dataset read-only:** Never modify, rename, delete, or overwrite anything inside `VAIDH_Agentic_AI_Data_230/`. All runtime DBs, logs, caches, traces, and outputs go outside it (`runs/`, `results/`, `.cache/`).
- **Secrets:** Read API keys strictly from `.env` (via `python-dotenv`). **Never print, log, echo, commit, or write API keys** into traces, JSON outputs, or markdown files. Provide `.env.example` with placeholders only.
- **No cheating or fabrication:** Never hardcode fixture IDs, invoice numbers, document IDs, expected dates/answers, or special-case branches for `C01–C12`, `S01–S11`, or `R01–R03`. Use `null` with an explicit explanation when a measurement is unavailable. Distinguish `measured` vs `estimated`, `fresh` vs `cached`, and `reused` traces. Preserve all failed trials, negative findings, and unsuccessful prompt mutations.

## 5. Architecture, Security & Reliability Rules

- **Real LLM required & metered:** All model calls go through `vaidh_app/llm.py`, logging `model_calls`, `input_tokens`, `output_tokens`, `cache_hits`, `elapsed_seconds`, `cost`, model ID/tier, and inference settings. **Disable LLM response caching during independent measured trials and repeated reliability runs.**
- **Code-enforced ACL (never prompt-only):** Enforce **both** `matter` (`allowed_matters`) **and** `visibility` (`matter_shared`, `team_internal`, `lawyer_private`) in Python *before* reading documents, querying memory/graph/lessons, building context, caching, or serving UI endpoints.
  - `org` (`O1`) is the firm workspace, NOT employer or blanket access. Meera = external client rep (`matter_shared` only, no writes). Farah = Matter B only.
  - Pre-rank ACL filtering prevents cross-matter leakage even on colliding identifiers (`INV-2026-017`, `INR 480,000`).
  - Derived outputs (summaries, claims, memories, graph nodes, lessons, drafts, cached context) inherit strictest source visibility. Separate privileged developer inspection from ordinary actor UI endpoints.
- **Source version & offset integrity:**
  - `clean_v1`, `rag_plain`, and `rag_metadata` differ in `text_sha256` on **230/230** court records. Never transfer character offsets across representations. Join case identity via `documents/source_mapping.jsonl`.
  - In `rag/metadata/`, `context_text` is model-generated retrieval context, NOT a court quote. Always cite `text` with its `source_version` and offsets.
  - Generated NLP annotations are signals/aids, not ground truth (`document_type` disagrees on 27/230; `citations` empty on 49/230; `Precedent not relied on` is a lead, not automatic counter-evidence).
- **Two-layer evidence verification:** Layer 1 (deterministic: exists, exact `source_version` + `sha256`, `text[start:end] == quote`, non-`context_text`, ACL). Layer 2 (semantic: stance, speaker/court role, missing qualifications, surrounding context).
- **Generic Evidence & Provenance Dependency Graph:** Typed nodes/edges derived from source records and runtime extraction (never hardcoded fixture keys). Safe cycle handling, selective invalidation, preservation of unrelated facts, distinction between historical source versions and stale derived nodes.
- **Transactional execution & idempotency:** Revalidate current approval, exact payload, permissions, and source versions **inside a single SQLite `BEGIN IMMEDIATE` transaction**. Commit sandbox effect + receipt + idempotency record atomically; reject conflicting payloads for the same execution identity. **Never hold a SQLite write lock across LLM calls, embeddings, or network I/O.**
- **Real worker restart:** Keep immutable resources/encoder outside the restarted worker subprocess where practical. On restart, reconstruct mutable state exclusively from durable SQLite WAL storage. Verify real PID change, persisted memory, event cursor, receipts, deletion non-resurrection, and duplicate-effect prevention.
- **Adaptive routing & capability registry:** Signal-driven (`complexity`, `unresolved_deps`, `conflicts`, `uncertainty`, `health`, `remaining_budget`). Never bypass ACL/approval/integrity checks to save tokens. Keep all 8 NLP units independently callable and fault-isolated.
- **CLI contract (`common/check.py` compatible):** Final CLI arg = case JSON path. Print **exactly one JSON object** to `stdout`; all diagnostics to `stderr`. Never block waiting for UI input. Return `abstained` or `needs_approval` immediately. Respect `max_model_calls`, `max_tool_calls`, and 180s timeout.

## 6. Coding & Context Maintenance Protocol

- Keep code clean, typed (Pydantic v2), lightweight, and understandable — no unnecessary frameworks (`LangGraph`, `Chroma`, `CrewAI`, `React/npm`).
- Explain each major module briefly (problem, contract, resources, I/O, flow, trade-offs, tests) before/alongside implementation.
- Update `PROJECT_CONTEXT.md` after every milestone with: completed files/commands/verified outputs, decisions & rationale, honest experiment logs, pending tasks, blockers, and next step.
- Maintain `AGENTS.md` only when rules/contracts/deadlines change.

## 7. Key Paths

- Assignment PDF: `Agentic_AI_Assignment.pdf`
- Data pack (read-only): `VAIDH_Agentic_AI_Data_230/`
- Architecture diagrams (D1/D2/D3): `docs/architecture_diagrams.md`
- Experiment manifest: `docs/experiment_manifest.md` & `docs/experiment_manifest.json`
- Human labeling templates: `labels/templates/`
- Core package: `vaidh_app/`
- CLI adapters: `adapters/baseline_adapter.py`, `adapters/proposed_adapter.py`
- Dev CLI contract validator (NO expected.json!): `scripts/validate_cli_contract.py`
