# Isolated Final Held-Out Stress Cases Protocol

> **Strict Integrity Rule:** This development agent (`Antigravity` session that wrote `vaidh_app/`) **MUST NOT** author `final_heldout_01` or `final_heldout_02` inside the development context and label them "unseen".

## How to Author & Freeze Genuinely Held-Out Cases
1. Open a **separate, fresh process/session** (either yourself manually, or a fresh isolated agent session that has NOT read `vaidh_app/`, `AGENTS.md` dev notes, or experiment logs).
2. Create two new scenario files + two independent scoring rubrics following [SCHEMA_TEMPLATE.json](SCHEMA_TEMPLATE.json):
   - `final_heldout/final_heldout_01.json` + `final_heldout/rubric_01.json`
   - `final_heldout/final_heldout_02.json` + `final_heldout/rubric_02.json`
3. **Do NOT commit or share their contents with the dev agent** until **after** the code/prompt/threshold freeze (`26 Dec 2026, 23:00 IST`).
4. Run our hashing helper to lock tamper-evident SHA-256 fingerprints BEFORE final evaluation:
   ```powershell
   python scripts/freeze_and_hash.py
   ```
5. Execute them **once** post-freeze against the frozen commit SHA (`git rev-parse HEAD`) with `use_cache=False`, saving raw outputs to `results/post_freeze_heldout/`. If any bug triggers a rerun, preserve the original failure and label the rerun **`post_fix_rerun`**.

## Disclosure Fallback
If authoring outside the dev agent's context is not feasible before `26 Dec 23:00 IST`, **explicitly disclose that limitation** in the handwritten report and README rather than claiming unseen-case generalization.
