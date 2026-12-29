# Independent Wave 3 review of `4836e01` (docs checkpoint `5f5a687`)

## Verification

Full offline suite: **299 passed in 60.31 seconds**. Raw-byte frozen manifest check: **40/40 matched, zero mismatches**. No live calls or protected-answer content inspection were performed.

## Component clearance

| Component | Verdict | Evidence |
|---|---|---|
| P2-1 quote-level classification | NO-GO | Deterministic role guards add no LLM calls and cover quoted arguments, caveats and counter-evidence. A genuine holding that quotes and then expressly adopts counsel?s argument can still be demoted because the quoted-argument regex takes precedence anywhere in the quote. The required genuine holding positive is not covered strongly enough. |
| P2-2 scenario harness | GO | Fresh scenario tests cover calendar/tasks, multi-source provenance, memory visibility and stale state, user request, approval attempts, ACL denial, real worker restart, durable receipt/idempotency and exactly-once effect. |
| Development expectations manifest | NO-GO | All 20 trace IDs are present, but the two lesson-transfer entries declare `requires_external_actions=false` and only require `llm_synthesize`. Recovery/lesson transfer is not a user-requested external write, so false is reasonable there. However, required subtasks are implementation-specific and don?t express the independent lesson-transfer/recovery criteria. Other research rows also use empty subtask lists. |

## P2-1 probe

Reviewed `classify_legal_quote_category` and Guard 1 in `vaidh_app/verifier.py`. It classifies the exact quote, gives explicit party/quoted-submission patterns precedence over court-holding cues, preserves inline qualification cues, and keeps counter-evidence status. The guard is deterministic and uses zero additional model calls.

Positive controls cover a clean `We hold that ...` holding and a clean judicial reasoning quote. A quoted counsel submission inside general court context is also correctly kept as a party argument. But the classifier returns a party role if a quote contains a party-argument marker anywhere, even when a later sentence states that the court expressly adopts that argument and holds it to be the rule. This is a plausible composite quote-level passage and is not resolved by the current patterns. The P2-1 tests do not establish that genuine holdings containing quoted arguments remain holdings when adoption is explicit. Since the guard can demote ratio status, classify this as a correctness blocker for P2-1. Add paired tests for quoted-but-rejected arguments and expressly adopted arguments, and preserve holding status only when the holding applies to the claim?s proposition.

Qualification and counter-evidence handling are tested, including omitted inline caveats and contradiction status. A residual limitation is that deterministic cues cannot fully resolve all legal discourse without context. That is acceptable if ambiguous cases remain qualified and live accuracy is measured.

## P2-2 probe

The Wave 3 test initializes multiple calendar and task rows, a memory item with provenance/visibility/stale status, and multi-source facts. It drives user request and approval execution attempts through the harness, checks ACL blocks, performs a real subprocess worker restart with changed PID and memory restoration, and verifies timeout then duplicate delivery against one receipt, one idempotency record and one committed effect. The corrected supersession assertion expects `hearing_date` to become stale after a newer source supersedes it. That matches the intended invalidation semantics and doesn?t mask a defect. No weakened correctness assertion was found in the relevant P2-2 test changes. P2-2 is GO.

## Manifest findings

There are exactly 20 IDs and each matches the corresponding Zone B dev-trace ID. The manifest?s `requires_external_actions=false` for the positive and negative lesson-transfer traces is justified because lesson admission/injection itself has no external action. It still needs explicit expected behavior for recovery evidence, successful transfer/injection and the negative control. `required_subtasks=["llm_synthesize"]` names an implementation operation instead of an independent task requirement. Empty subtask lists on investigation and budget rows also mean the evaluator can?t assess those mandatory task-specific steps from this manifest. The CLI command accepts the manifest path, so input plumbing is present, but a complete authorized manifest needs generic semantic requirements rather than observed agent behavior or tool names. Manifest readiness is NO-GO until these expectations are stated and validated.

## Final decision

P2-1 NO-GO, P2-2 GO, manifest readiness NO-GO. The blockers are quote-level demotion of adopted holdings and incomplete independent task expectations. Harness semantic generalization and live model behavior are measurement limitations, not requests for perfect offline semantic accuracy. No implementation changes were made.
