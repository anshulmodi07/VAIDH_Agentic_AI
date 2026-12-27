# Final Launch Instructions & 3–5 Minute Demo Guide (`docs/FINAL_DEMO_AND_LAUNCH.md`)

**UI Integration Commit (`main`):** `6f3cdb7` (merges `ui/polish-portal` `17b0fa4` — modifies only `vaidh_app/web/index.html` and `docs/UI_BACKEND_REQUIREMENTS.md`).  
**Frozen Core / Experimental Tags Preserved:**
- `v1.0-final-freeze` = `b9940a6` (untouched original `COMMON_36` results & scores)
- `v1.1-post-audit-freeze` = `de1c63e` (Codex-cleared core; `t4_wf`, `t1_orch`, `t2_mem`, `ablation`, `t2_models`)
- `v1.1.1-budget-guards` = `18210e0` (`t2_lesson`, `budget`, `t3_inv`)
- `v1.1.2-t5opt-mode-fix` = `ef04934` (`t5_opt` `fixed_sequential` + `verify_cap=24` fix)

---

## 1. Launch Commands (Windows PowerShell)

### Reviewer / Full Demo Mode (with Research & Evaluation Trace Inspector)
```powershell
$env:VAIDH_ENABLE_DEV_INSPECTOR="true"
python -m uvicorn vaidh_app.web.app:app --host 127.0.0.1 --port 8001
```
Open: `http://127.0.0.1:8001`

### Ordinary User Mode (privileged `/api/dev/*` trace endpoints disabled → `404`)
```powershell
$env:VAIDH_ENABLE_DEV_INSPECTOR="false"
python -m uvicorn vaidh_app.web.app:app --host 127.0.0.1 --port 8001
```

> **Note:** Never commit or display `.env` API keys during screen recording. For offline/UI-only walkthroughs, you can browse existing sessions, custom matters, citations, approvals, and Lab charts with zero API calls.

---

## 2. Recommended 3–5 Minute Recorded Demonstration Sequence

1. **Legal Workspace (≈45s) — Generalized Portal & Grounded Citations**
   - Show the clean three-panel workspace (`Legal Workspace` tab).
   - Briefly show **+ New Matter** and **Upload** modal (custom matter, custom participants, visibility selector — proving generalization beyond Matters A & B).
   - Show the active brief with readable facts table, **stale warning banner** (when a later document supersedes an earlier version), and **click a citation chip** to open the Source Excerpt drawer. Expand **Advanced details** briefly to show recorded step IDs, token usage, and worker PID.
2. **Assignment Demo (≈90–120s) — All 5 Core Agentic Behaviors**
   - Switch to **`Assignment Demo`** tab; point out the 5 guided scenario cards and toggle **Walkthrough guide**.
   - **Scenario 1 — Legal Brief (`As Nisha`):** Run or show a brief covering both parties' accounts using adaptive DAG planning.
   - **Scenario 2 — No-Dues Investigation (`As Kavya`):** Open the right-hand **Evidence** tab to show opposing authority, speaker attribution, and qualifications across the 230 Supreme Court judgments.
   - **Scenario 3 — Conflicting Update (`As Arjun`):** Show how introducing `Response v2` updates **Memory**, invalidates affected nodes, and marks the earlier brief **Outdated**.
   - **Scenario 4 — Access Boundary (`As Meera`):** Switch the top-right actor selector to `Meera` (`External Client Rep`, `Shared with client` only) and show that `Team internal` / `Private counsel` notes and Matter B files disappear immediately (code-enforced ACL).
   - **Scenario 5 — Stale Approval Recovery:** Show the right-hand **Actions** panel (`All / Pending / Approved / Executed / Stale`), demonstrating distinct states, **Details & receipt**, **Approve → Execute → Reconcile** idempotency, and stale-approval blocking.
3. **Research & Evaluation Lab (≈60s) — Measured Evidence & Honest Limitations**
   - Switch to **`Research & Eval Lab`** tab.
   - Walk through the KPI strip (`8/9` post-audit sections complete, `148/148` offline regression tests, `-50%` workflow triage reduction, `2/2 vs 0/2` qualification retention ablation).
   - Scroll through **Task 1 — Model Calls by Strategy**, **Task 2 — Context Size & Qualification Retention**, **Task 3**, **Task 4**, **Reduced-Budget**, and explicitly point out **Pending** experiments (`t5_opt`, `t5_eval`, post-audit `COMMON_36`, held-out cases) — never overclaiming unrun work.

---

## 3. Post-Experiment Research Lab Snapshot Refresh Checklist

When the remaining live runs complete after the **28 December 2026** Groq quota resets (`docs/POST_AUDIT_COMMON36_PLAN.md`):

1. Refresh the embedded verified snapshots in `vaidh_app/web/index.html` from:
   - `results/postfix_phase4/t5_opt_*.json` (once completed on `qwen/qwen3.8-27b`)
   - `results/postfix_phase4/t5_eval_*.json` (once `labels/templates/task5_trace_labels.csv` is filled and hashed)
   - `results/postfix_results.csv` & `results/postfix_official_scores/` (clearly labeled **`post_audit_rerun`**, NOT untouched blind evaluation)
   - `results/post_freeze_heldout/` (once user-authored `final_heldout_01/02.json` are frozen and run)
2. Update the KPI strip (`8 / 9` → `9 / 9`) and remove completed rows from the **Pending** table — leaving exact git SHAs, model IDs, sample sizes, and negative findings visible.
3. Re-run `python -m pytest tests/ -q` and re-capture Lab screenshot before final submission zip.

*(Optional non-blocking backend follow-up: dynamic nested discovery of `results/postfix_phase4/*.json` in `/api/lab/datasets` is tracked in `docs/UI_BACKEND_REQUIREMENTS.md`.)*
