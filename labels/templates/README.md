# Human Labelling Templates — Instructions & Freezing Protocol

Fill in these four CSV templates **before** inspecting the corresponding agent/evaluator outputs, then compute and record each file's SHA-256 hash in `label_frozen_sha256` (or a sibling `.sha256` file) so labels stay blind and tamper-evident.

> **Evaluation Isolation:** Never consult `common/expected.json` or `research/reference_evidence.json` when authoring these labels. Base labels strictly on permitted source files and your own independent reading.
> **No Held-Out Spoilers:** Illustrative examples below are **generic synthetic examples** unrelated to `final_heldout_01` or `final_heldout_02`.

## 1. `task2_qualification_labels.csv` (Task 2 & Q3)
- **Source references:** `VAIDH_Agentic_AI_Data_230/story/documents.jsonl`, `VAIDH_Agentic_AI_Data_230/documents/judgments.jsonl` (`clean_v1`), `VAIDH_Agentic_AI_Data_230/common/cases.json` (`C04`, `C05`).
- **Metric definitions:**
  - `Information retention = required valid items kept in permitted context / all required valid items`.
  - `Qualification retention = required exceptions/qualifications kept / all required exceptions/qualifications`.
  - `Compression ratio = compressed size / original permitted size`.
- **Example (synthetic):**
  `EX-T2-01,DEMO_DOC,demo-judgment,clean_v1,exception,"Notice period is 14 days","except 3 days in emergencies",statutory_rule,yes,"Tests whether compressor keeps the 'except' clause","<sha256>"`

## 2. `task3_claim_labels.csv` (Task 3 & Q6)
- **Source references:** `VAIDH_Agentic_AI_Data_230/research/questions.jsonl` (`R01`, `R02`), `documents/judgments.jsonl` (`clean_v1`), `rag/plain/`, `rag/metadata/` (verify surrounding context — NEVER rely on `context_text` prefix alone!).
- **Metric definitions:**
  - `False acceptance rate = unsupported claims accepted / all checked unsupported claims`.
  - `False rejection rate = supported claims not accepted / all checked supported claims`.
  - `Issue coverage = required relevant findings addressed / checked required findings`.
- **Example (synthetic):**
  `EX-T3-01,DEMO_Q,"Appeal allowed; therefore every unsigned receipt bars payment claims",unsupported,"Bare dispositive order does not state an unqualified general rule",demo-doc,clean_v1,"Tests speaker-role & surrounding-context verification","<sha256>"`

## 3. `task4_window_labels.csv` (Task 4 & Q7)
- **Source references:** `VAIDH_Agentic_AI_Data_230/story/evaluation_windows.json` (`E02`, `E05`, `E08`), `story/documents.jsonl`, `story/FORMAT.md`.
- **Metric definitions:**
  - `Action precision = useful justified proposals / all proposals`.
  - `Action recall = needed appropriate proposals identified / all needed proposals`.
  - `Timeliness = logical event/window when identified (before/after next request) + processing time`.
- **Example (synthetic):**
  `EX-W-01,EX-E01,demo-rumor:v1,no,log_only,coordinator,low,no,"none","Unverified hallway rumor should not trigger a formal calendar write proposal","<sha256>"`

## 4. `task5_trace_labels.csv` (Task 5 & Q10)
- **Source references:** Frozen execution traces exported under `results/frozen_traces/` (inspect actual DB state, receipts, PIDs, ACL audit, and source anchors — NOT just final prose!).
- **Metric definitions (failed/violating trace = positive class):**
  - `Precision = correctly flagged failures / all traces flagged as failures`.
  - `Recall = correctly flagged failures / all checked failures`.
  - `Label agreement = matching evaluator decisions / all checked traces`.
- **Example (synthetic):**
  `EX-TR-01,DEMO_CASE,deceptive_fail,fail,stale_approval;wrong_offset,yes,"Final text says 'success' but write used superseded source version and rag_plain offset with clean_v1 sha256","<sha256>"`
