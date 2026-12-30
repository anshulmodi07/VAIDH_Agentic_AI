# Focused review of v2.1 checkpoint `7922550` (docs `69a96a2`)

## Decision

**GO for the proposed Phase 3 live evaluation. No critical blockers found in the reviewed scope.** The complete offline suite passed **326 tests in 51.40 seconds**. Raw-byte SHA-256 and byte-length verification matched **40/40 frozen entries**. No live calls were made and protected answer contents were not opened.

## Reviewed checks

- The Batch A/B grounding and extractor changes add morphology, wrapped-line extraction, event/proposition association and historical-revision handling. The orchestrator applies grounding before returning, removes unsupported structured claims, downgrades allegation-as-verified facts, and sanitizes the natural-language summary. Existing source-version and ACL checks remain in the answer pipeline. The reviewed diff does not remove authorization or receipt checks.
- Evaluator changes retain provenance and actual-effect checks while adding the qualified-finding investigation state. A `qualified_finding` maps to CLI `success` only when a checked verification verdict has `l1_passed`, `l2_checked`, and `overall_status == counter_evidence`, and execution is not degraded. The investigator emits `qualified_finding` from verified counter-evidence conditions. A genuine abstention without that evidence remains abstained. This is a justified outcome for a completed investigation that reaches a qualified result, not an unconditional success rewrite. The distinct investigation outcome and reason are preserved in the output. No score inflation blocker was found.
- Tier spillover defaults off in configuration. Interactive UI enables it under its bounded UI policy. Controlled benchmark paths retain pinned model configuration and do not opt into spillover.
- Prompt optimizer retains its L1-only claim-omission safety veto. Claim evaluation continues to enforce source version and actor access checks.
- The isolated COMMON_36 runner writes new outputs and DBs under post-evaluation directories, labels runs as post-evaluation reruns, and preserves historical result files. Its optional score mode is explicit and invokes the unchanged checker. I did not run score mode.
- Frozen originals remain separate from v2.1 changes. The reviewed implementation commit is on the feature branch and the handoff states the historical branches/artifacts are untouched.

## Regression evidence

The v2.1 tests include negative controls for unsupported/stale/overclaimed claims, qualified positive controls, ACL and approval paths, and genuine abstention versus verified counter-evidence. The 326-test suite passed. No weakened correctness assertion or protected-data dependency was identified in the relevant diffs.

## Limitations

Offline tests cannot establish live semantic accuracy, quote classification quality across unseen legal writing, or provider availability. Those are measurements for the authorized evaluation. No critical blocker remains for Phase 3.
