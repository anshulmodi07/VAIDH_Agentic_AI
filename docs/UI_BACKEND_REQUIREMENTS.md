# Optional Backend Enhancements Identified During UI Redesign (`docs/UI_BACKEND_REQUIREMENTS.md`)

Because the UI redesign (`ui/polish-portal`) strictly preserved ALL frozen backend code, ACL enforcement, and API contracts (`vaidh_app/web/app.py`, `vaidh_app/web/portal_helpers.py`, core `vaidh_app/*.py`), the following **non-blocking backend enhancements** are documented here rather than modifying frozen backend files:

1. **Nested `results/postfix_phase4/*.json` discovery in `/api/lab/datasets`:**
   - Currently `portal_helpers.list_lab_datasets()` iterates only top-level `results/*` (`p.iterdir()`).
   - *Enhancement:* Allow allowlisted subdirectories (`postfix_phase4/`, `dev_traces/`) with safe relative-path validation so the Research & Eval Lab charts load post-audit cohorts dynamically instead of using verified read-only snapshots.
2. **Actor `role` field in `/api/state`:**
   - `ActorScope` omits `role` in `GET /api/state` responses (though `/api/actors` includes it).
   - *Enhancement:* Include `role` (non-sensitive display string) in `get_actor_state()`'s `actor` payload so the Active Actor Scope card displays role labels without an extra join.
3. **Distinct `rejected` status in `PROPOSAL_TRANSITIONS`:**
   - `POST /api/workspace/proposal/decide` supports `approve`, `execute`, and `cancel` (`cancelled`), with no separate human `rejected` terminal state.
   - *Enhancement:* Add an optional `reject` transition (`pending → rejected`) distinct from `cancelled` for cleaner audit semantics.
4. **Static file serving (`GET /static/*`):**
   - `app.py` currently serves only `GET /` → `index.html`. Mounting `/static` would allow splitting CSS/JS into standalone cacheable assets (`styles.css`, `app.js`).
5. **Full `t5_opt` live completion & `t5_eval` labeled results:**
   - Once `28 Dec` quota resets finish and human labels (`task5_trace_labels.csv`) are supplied, update the Lab's pending cards to reflect measured live numbers.
