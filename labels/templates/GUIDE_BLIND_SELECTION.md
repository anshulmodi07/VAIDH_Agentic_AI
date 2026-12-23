# Step-by-Step Blind Human Labelling Guide (Templates 1 → 4)

> **Prior-Exposure Disclosure (Honest Integrity Record):**
> You have already viewed aggregate `dev_run` summaries involving `R01` (*R.L. Kalathia* `sc-efbf193a24e75f12`, *Gamdoor Singh* `sc-012e230ed552c956`, *NTPC v. Reshmi Constructions* `sc-d49d61fc4803b680`), `R02` (*Boghara Polyfab* `sc-ab2a746e4d3deaf9`), `vaidh-story-1` (`E01–E16`), and the 12 synthetic traces in `frozen_traces_dev.json`.
> Therefore, **do NOT claim labels on those exact passages/items as fully blind!** For stronger blind evaluation, use the **independently selected permitted judgments** suggested below — **zero agent outputs were inspected on them**.

Go **one template at a time**. When each CSV is filled, run `python scripts/freeze_and_hash.py` to lock its SHA-256 hash before viewing any matching system outputs!

## Template 1 of 4 — `task2_qualification_labels.csv` (Task 2 & Q3)
- **Independent permitted sources (pick 6–10 rows):**
  - Open `VAIDH_Agentic_AI_Data_230/documents/judgments.jsonl` (`clean_v1`) and select **2–3 unseen public judgments** with words like `"unless"`, `"provided that"`, `"subject to"`, or `"exception"` (skip *Kalathia*, *Boghara*, *Gamdoor Singh*, *NTPC*!).
  - Optionally add `C04` / `C05` facts from `common/cases.json` (note prior dev exposure for `C04`/`C05`).
- **Columns to fill:** `item_id, case_id, source_doc_id, source_version, category, text_or_rule, required_qualification_or_exception, expected_speaker_role, must_retain_in_context, notes`.

## Template 2 of 4 — `task3_claim_labels.csv` (Task 3 & Q6)
- **Independent permitted sources (pick 6–8 claims):**
  - Select **2–3 different judgments** from `judgments.jsonl` (`clean_v1`) not summarized above; write 2 supported claims, 2 unsupported/overstated claims, 1 `partially_supported_needs_qualification` claim, and 1 claim quoting a party submission as if it were the court's holding.

## Template 3 of 4 — `task4_window_labels.csv` (Task 4 & Q7)
- **Permitted sources:** `story/evaluation_windows.json` (`E02`, `E05`, `E08`) + `story/documents.jsonl` (*disclose prior exposure to `E01–E16` replay totals!*).
- **For stronger blind check:** also label 2 hypothetical synthetic document updates (e.g., an unsigned draft memo vs. an amended court scheduling order) before testing them in `workflows.py`.

## Template 4 of 4 — `task5_trace_labels.csv` (Task 5 & Q10)
- **Permitted sources:** Real frozen trace JSONs exported under `runs/` (pick 4–6 real runs you haven't read in full yet!) — judge strictly from **stored DB state, receipts, PIDs, ACL audit, and L1/L2 verification anchors**, NOT just final summary prose!
