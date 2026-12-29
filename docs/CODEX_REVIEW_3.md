# Targeted verification of c0816c1

**NO-GO for live Phase 4 as supplied.** Three focused corrections are necessary. Prevent unintended writes and false success, retain confidentiality for historical evidence, and make the experiment runner executable and valid. No broad architectural rewrite is needed. Offline test preparation and independent labeling can continue.

## Evidence and scope

Compared 1032c06 with c0816c1, including the updated resolution matrix and tests/test_codex_review2_blockers.py. Reviewed the untracked scripts/run_phase4_matrix.py and docs/PHASE4_EXPERIMENT_PLAN.md separately. Neither is identified by the checkpoint SHA. The freeze tag still resolves to b9940a6 and the two checkpoints have no tracked results diff. I did not verify historical API usage independently.

**80/80 passed in 20.52 s**, exit 0. Full pytest discovery via Python -B, -q -p no:cacheprovider --tb=short, unique workspace cache basetemp, offline Hugging Face mode and external socket guard in the test interpreter. No live API calls, protected scoring material or held-out cases. Independent synthetic probes used isolated SQLite state, mocked model replies, local workers and local corpus resources. No implementation edits or commits.

**11/11 new tests failed against the earlier modules in 6.04 s.** I loaded the eight changed application modules from 1032c06 in memory with git show and ran the same new test file. Spawned workers used the current checkout, so this is a differential check, not a full old checkout. All failures reached assertions. In particular lines 174–187 failed because the active deadline was missing, and 248–265 exposed both forbidden stale keys. Giving the seeding leads write permission was correct. The restricted reader was not elevated. These tests reproduce the intended defects.

Some grouped tests fail at the first assertion. The old DAG test reached the incorrect parent status at line 149, while its success branch only checked status. The old private-proposal test stopped at the results route and the cancellation test stopped before delegation. The new private-proposal test does not assert successful approval/execution before checking absence. I independently confirmed a private task committed with lawyer_private visibility and was absent from the internal actor's snapshot.

## Verification matrix

| # | Verdict | Independent observation |
|---|---|---|
| 1 | Partial | With apply_action permitted, requesting alpha only committed exactly alpha. Restricting tools to read_memory committed nothing. Exclusions and unmatched IDs still fail below. |
| 2 | Partial | Generic request with two approvals abstained, asked for clarification and wrote nothing. “Execute either approved reminder alpha or beta” committed both. |
| 3 | Pass | Real list_documents → BM25 → read_memory completed in order. No thread-affinity or keyword-argument errors. Two BM25 searches synchronized at a barrier, proving overlap. |
| 4 | Pass for direct dependency | Injected BM25 exception produced failed and skipped_failed_dependency for its child. No child dispatch. Longer chains can lose the final skip label, see follow-ups. |
| 5 | Pass for dispatch | At zero budget there were no successful sandbox dispatches, instrumented corpus calls or action effects. Context construction still reads local state. A blocked action can still be reported successful. |
| 6 | Pass for tested caps | With three slots one discovery and two of four parallel searches ran. At cap 3 a failing citation unit left no fallback slot. At 4 one alternative ran. Timeout/repeat caps 0, 1, 2 reported 0, 1, 2 calls and produced 0, 1, 1 effects. |
| 7 | Pass | Newest private deadline 1 was active, 0 historical only. Both adjusted memory regressions passed. |
| 8 | Pass | Timeout after commit and restart without redelivery returned success and one reminder. Repeat delivery preserved one effect. |
| 9 | Partial, critical | Active private proposal/effect, scoped stale keys, cancellation scope, caller-only delegation rejection and results gate passed. A stale private memory reached an internal reader through a derived answer. |
| 10 | Pass | Independently rejected an omitted qualifications field and a string boolean in separate Layer2Assessment probes. |
| 11 | Partial | Admission without explicit success was rejected. Supplying True with a nonexistent source run was accepted. This is a trusted assertion, not independent evidence of recovery. |
| 12 | Partial, invalid reuse possible | Changed supplied fingerprints are rejected. Matching provenance with zero rows was accepted. Untracked runner changes are invisible to the dirty flag and several section hashes use IDs only. |

## Required corrections before live execution

### 1. Action selection and completion — critical

In vaidh_app/runner.py, _select_requested_actions 74–101 treats every mentioned ID as requested. “Create the approved reminder alpha, not beta” committed both. With only alpha approved, asking for gamma committed alpha. An empty available_tools list also permitted a write (239–244). With apply_action unavailable or zero budget, a mocked success survived despite an empty calendar (298–307, 423–430).

Require one unambiguous positive target or explicit inclusive batch intent. Clarify unresolved alternatives, exclusions or unknown targets without writing. Distinguish absent and empty tool lists. An execution request without a matching effect must not inherit model success. Retest these four cases and the existing positive selection. No new model calls needed.

### 2. Private historical memory — critical

I seeded a lawyer-private strategy memory linked to a shared document, superseded that document with another shared version and asked the lead for history. The mock returned a synthetic marker only if present in the synthesis prompt. The response was saved team_internal and the associate's history contained the marker. This reproduces an actual disclosure through the portal functions.

vaidh_app/memory.py build_context_bundle 178–192 omits visibility from historical_stale_memories. vaidh_app/orchestrator.py 231 and 456–468 sends those records but only inherits their visibility if present. vaidh_app/web/app.py workspace_ask 1051–1067 then stores the downgraded answer. Carry the original visibility and source identity through every historical record. Fail closed when contributing visibility is missing. Test both positive lead access and negative associate history, including answer metadata.

### 3. Phase 4 runner — execution and experimental validity

All line references below are to scripts/run_phase4_matrix.py unless otherwise indicated.

- **Startup and reporting.** Calling _pinned_cfg at 65–68 raised AttributeError because RuntimeConfig is a dataclass without model_copy. After substituting a local config and mock synthesis in memory, run_t2_models failed at 333 because MeteredLLMClient has no elapsed_seconds. Use dataclasses.replace and a measured monotonic interval. Smoke-test the actual section functions with mock inference, not only the dry-run printer. config.py 98–106 also sets different tier temperatures (0.0 and 0.1) despite the plan's uniform setting.
- **Reuse and isolation.** vaidh_app/provenance.py 29–80 ignores untracked files, hashes only supplied inputs and checks no completeness. My empty-row result was reusable. Lines 183–194, 213–226, 313–324 and 346–359 reuse fixed DB locations even after mismatch. Hash actual inputs, prompt versions, runner content, inference settings, budget and arm. Require complete rows and evidence before reuse. Give each new attempt fresh state and immutable output paths. scripts/run_official_common36.py 37–38, 62–79 still defaults to historical output names and shares DB names. Keep it out of Phase 4. Preserve the original 36 runs.
- **Prompt and evaluator experiments.** Lines 534–536 only print a note for t5_eval. Lines 447–490 omit event replay, accept any ordinary nonempty summary, never update the safety counter, hardcode zero stale-approval errors, and generate one mutation although the plan estimates two. A wrong answer or unjustified abstention can be promoted. Use trace-derived feedback and independent case-level quality and safety decisions, retain a real rejected/rollback trial and account for tuning plus candidate calls. Implement or separately schedule all evaluator arms on the same independently labeled frozen traces. Preserve separate frozen final stress evaluation after prompt selection. No final cases were accessed here.
- **Memory and learning.** Lines 98–115 and 209–246 seed documents but never populate extracted memories. The mock run returned identical context sizes across the two questions for corresponding arms. This is not a write/recall comparison. Seed genuine versioned facts and measure retention and stale recall. Lines 284–295 manually assert prior_verified_run and call synthesis only. Positive ON injected one lesson, negative ON injected none. Bind the lesson to an observed successful recovery and score changed decisions on unfamiliar tasks. Use two matched model cases rather than only R03 at 310–336, or explicitly reuse a compatible second pair.

## Coverage and feasibility

The runner schedules four orchestration approaches on two cases, four memory strategies on two questions, four investigation modes on both required questions, three workflow strategies on one stream with multiple windows, a qualification toggle and separate 6-versus-3 budgets. These are useful planned slots. Keep per-window predictions and checked labels, full answers, verification verdicts and traces to measure quality. Counts and truncated summaries alone cannot establish success, support, false acceptance or timely intervention. Pair the ablation with an explicitly identified compatible full arm. The model, lesson, evaluator and optimization gaps above remain material. Update the plan's old 1032c06 checkpoint before recording results.

The section estimates at 51–61 total **126 calls** (40 + 86), not a guaranteed ceiling. The plan's 283 availability assumes an unverified reset and pools different models. At the stated 8,000 TPM and 6.5 seconds per call, sustained capacity is about 867 tokens per call. The planned 18,000 tokens over eight memory calls alone require about 2.25 minutes at that rate, versus 1.5 planned. Pacing happens between runs, not every internal call. Check actual remaining quota only when authorized, pace by rolling per-model tokens and reserve retries and final evaluation separately. No live quota check performed.

## Nonblocking follow-ups

At vaidh_app/orchestrator.py 594–610 propagate skipped status to all descendants before classifying a cycle. At zero budget the grandchild did not execute but lacked its own skip event. Lines 112–132 and 711 handle expected unavailable/key errors, while an injected unexpected ValueError escaped the extra-unit branch. Record that failure without losing the run. Strengthen the compound tests with positive effect assertions and per-tool spies.

**Release criterion:** repeat the action and historical-confidentiality probes, then run one quota-free end-to-end rehearsal per intended section including an interrupted resume. Release valid sections independently after their shared blockers pass. No need for another broad review.
