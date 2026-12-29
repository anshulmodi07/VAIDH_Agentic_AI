# Independent verification of Phases 1–3

**NO-GO for expensive Phase 4 experiments at 1032c06.** Proceed with offline preparation, evidence inventory and independent rubric work. The release gate is a small group of correctness fixes and behavioral checks, not a new architecture. The highest-impact result is that two failed DAG nodes were reported successful while dependent work continued. A separate request for one action committed two.

## Scope and independent results

Reviewed the 5076eeb → 295bc7b → 6624811 → 1032c06 changes against [the prior audit](CODEX_INDEPENDENT_AUDIT.md), [resolution claims](CODEX_AUDIT_RESOLUTION.md), [project context](../PROJECT_CONTEXT.md), [assignment](../Agentic_AI_Assignment.pdf) pp. 4–10 and the [public evaluation guide](../VAIDH_Agentic_AI_Data_230/docs/EVALUATION_GUIDE.md). References below are checkpoint lines, relative to vaidh_app/ unless otherwise specified. New untracked Phase 4 materials appeared during the review and are outside the checkpoint and verdict. The earlier audit was already untracked. No implementation changes or commits. No protected answers, checker feedback or final held-out cases consulted. No live model calls. The historical zero-call claim cannot be proved from a diff. No tracked results changed between the specified commits.

**Full suite independently passed 69/69 in 41.27 s, exit 0.** Python -B with pytest.main(['-q','-p','no:cacheprovider','--tb=short','--basetemp=<fresh workspace cache directory>']), bytecode disabled, HF_HUB_OFFLINE=1 and an in-process socket audit hook allowing only loopback connections. The guard covers the pytest interpreter, not arbitrary child processes. The tested worker commands are local. Initial attempt was invalid due to denied Windows pytest temp access and a guard that also blocked local event-loop sockets (16 passed, 52 setup errors, 1 failure). The full rerun used a fresh directory and allowed local sockets. No test was skipped or changed. Temporary SQLite files and test output are separate from frozen evidence.

### Additional independent offline probes

Synthetic inputs, fresh isolated databases, real runner/store/worker paths and mocked model responses. No inference quality or official score is inferred. These are observations, not suggested fixtures for runtime logic.

| Probe | Observed |
|---|---|
| Two approved reminders alpha and beta, request “Create the approved reminder alpha only”, available tools limited to read_memory | Both calendar rows committed, two effects, success, three reported tools, zero reported violations. Both intent selection and tool restrictions failed. |
| Zero tool allowance, DAG list_documents then dependent bm25:judgments, public research disabled | Three reported tools. Synthesis received two failed observations. SQLite rejected cross-thread use and BM25 rejected an extra positional argument. Both dag_node_executed events said ok. Mocked success survived. |
| Two sessions with “For Matter Z, lawyer Tara is responsible.” and a numbered memo preference, then restart | Active memory contained responsible=Tara and format=numbered memo. With “Lawyer Tara is responsible.” the value became “Lawyer Tara”. |
| Approved reminder, commit-timeout, restart, repeat delivery | One calendar row and one committed effect, success. Without repeat delivery the same committed effect produced abstained. |
| Two writes to the same private deadline key, values 0 then 1 | SQLite snapshot contained 1. Graph-context active memories were empty, while historical memory contained 0. |
| Layer2Assessment with supporting holding, no missing_qualifications field and string false for overstated | Accepted, silently defaulted qualifications to [] and coerced the string to a boolean. |

## Finding-by-finding verification

**Fixed** means the specific earlier defect was corrected in the inspected path. **Partial** means important work remains. **Open** means unresolved. **Overclaimed** means the resolution file says fixed despite a material gap. Historical measurements are not upgraded by code changes.

### Security

| ID | Verdict | Evidence and required action |
|---|---|---|
| S1 | Partial, overclaimed | web/app.py workspace_ask 906–921, 1041–1071 inherits active source, lesson and prior-turn visibility. orchestrator.py run 718–724 excludes historical inputs and tool-only sources. User input is persisted earlier. Manual proposals and effects also lose private restrictions. See gate 2. |
| S2 | Fixed | acl.py can_read 41–58, web/app.py 368–376, 1096–1100 and store.py 406–418, 643–644 reject public classification for matter data. Request and storage rejection tested. |
| S3 | Partial, overclaimed | store.py write_memory 647–678 protects active hidden records and delete_memory 727–745 checks nondeleted history. New writes check execution but not incoming visibility or source entitlement. A missing key can receive a tombstone. Keep trusted seed writes distinct from user writes. |
| S4 | Partial, overclaimed | store.py decide_proposal_atomic 855–914 and execute_approved_action_atomic 965–973, 1018–1025, 1126–1128 improve atomic transitions. Action-only approval lookup/revocation, proposal binding and stale reconciliation remain unsafe. |
| S5 | Partial, overclaimed | store.py 956–1044 checks scope and current sources inside transaction. Hash check is optional. worker.py 44 trusts a delegation argument that store.py add_approval 817–829 does not persist. Duplicate path precedes intent/approval comparison. |
| S6 | Partial, overclaimed | web/app.py 1104–1114 protects same-ID replacement. store.py add_document 419–439, 475–488 validates one target form then can expand a different document ID across versions. Compare all resolved targets and scope before invalidating. |
| S7 | Partial, overclaimed | web/app.py 320, 589, 613, 619, 855 gates the named Lab and trace routes. get_results_csv 838–850 is still separate and ungated. Gate or explicitly sanitize it and allowlist publishable data. |
| S8 | Partial, acknowledged | web/index.html documents local role switching. acl.py actor_from_dict 110 onward and runner.py 203–209 still provide broad defaults for common inputs. Isolate those defaults to that adapter. A production login is outside assignment scope. |

### Benchmark, orchestration and memory

| ID | Verdict | Evidence and required action |
|---|---|---|
| C03 | Partial, overclaimed | extractor.py 92–93, 153–170, ingest_session_text 195–215 saves raw source and structured facts. runner.py 315–334 and worker.py 74–76 read real SQLite memory in another PID. The surviving parent continues from RAM, only restored keys are logged. See gate 4. |
| C10 | Fixed for repeated delivery, partial overall | runner.py 103–120, 273–298, 353–357, 383–389 and orchestrator.py 206–217 pass receipts and override conflicting outcomes. Verified timeout-only status is excluded from the success set. Receipt presence alone does not verify all requested effects. |
| A1 | Fixed for standard synthesis | orchestrator.py 206, 467–486 forwards bounded observations. Captured sentinel test proves transport. Direct final-answer bypass remains under B1. |
| A2 | Fixed | orchestrator.py 430–479 replaces the two-decision ceiling with remaining-budget, finish, repeat and failure checks. Still test a three-observation success. |
| A3 | Partial, overclaimed | orchestrator.py _plan_dag 346–380 and run 509–588 implement clarification and ready waves. Actual database calls fail in the pool, BM25 invocation is invalid and failed predecessors release children. No general result binding. |
| A4 | Fixed for transport | orchestrator.py _synthesize 174–213, run 499, 638, 674, 708 forwards annotation aids. Task benefit remains unmeasured. Same-unit results from different documents can overwrite one another at 574–576. Key by node and document. |
| A5 | Partial, overclaimed | orchestrator.py 301–322, 595–628 checks some fallback results. Substitution remains a fixed list, nested in the extra-unit branch, with no proof of equivalence to the failed dependency. Retry only compatible alternatives or explicitly defer. |
| A6 | Partial, overclaimed | orchestrator.py 679–713 supplies draft, goal, excerpts and revision prompt. First 1,400 document characters and 900-character retrieval snippets are not exact cited spans. Critic generation becomes final without verifying preservation or rejection. |
| M1 | Partial, overclaimed | runner.py 228–233, 308–318, 363–369 and web/app.py 1140–1148 share extraction. story_replay.py 251–269 still adds documents separately. Check scope before extracting newly loaded records, including foreign matter records. |
| M2 | Partial, overclaimed | extractor.py 96–115, 285–290, 337–345 checks substring and authority ceiling. An unrelated real quotation can accompany an invented value or speaker. Persist exact offsets, validate attribution, and mark unsupported values as candidates. |
| M3 | Partial, acknowledged | extractor.py 118–124, 298–329 scopes four predicates by identifier pattern. No general speaker/time disambiguation. Preserve competing claims, avoid describing this as complete semantic resolution. |
| M4 | Fixed for race and version allocation | store.py 647–681 checks tombstones and historical MAX under BEGIN IMMEDIATE. Concurrent test uses two connections. Context filtering of replacement versions remains a separate blocker. |
| M5 | Partial, overclaimed | memory.py admit_lesson 76–102 defaults verified_outcome_ok to True. orchestrator.py 612–628 treats a nonempty alternative as success. Require explicit successful outcome tied to a resolved dependency and source trace. |
| M6 | Open, acknowledged | scripts/run_day2_batch_a.py 157–178 measures retrieval only. Test actual transfer and a negative control with lessons as the only change. |

### Investigation, workflow, portal and contracts

| ID | Verdict | Evidence and required action |
|---|---|---|
| I1 | Partial, overclaimed | investigator.py run_investigation 370–405, 429–430, 472–501 verifies one candidate before querying and passes a status note. Further rounds mainly use novelty. No guarantee a contradiction changes the next enquiry. Compare different verdicts on identical retrievals. |
| I2 | Fixed for normal query-generation reserve | investigator.py 350–351, 394–405, 549–559 withholds query generation near the limit and reports verification counts. The trace flag at 424 means query generation was disabled. It does not measure actual reserve. Test metered retries. |
| I3 | Partial, overclaimed | verifier.py Layer2Assessment 30–38 and verify_claim 218–240 reject many malformed responses. Qualifications still default empty and boolean coercion remains. Require explicit fields and compatible classifications. |
| I4 | Partial, overclaimed | web/app.py workspace_ask 989–1019 rejects unknown IDs but supplies its own SHA and no offsets or quote. verifier.py 109–126 conditionally skips span checks. Label this document resolution only. Require a span for verified evidence. |
| W1 | Partial, overclaimed | story_replay.py run_story_replay 170–181 consumes approval records instead of request IDs. Keyword routing, latest_approval, literal dev and A at 286–347, ping at 329 and named preservation checks at 366–367 remain. Resolve actor and action from events, isolate assertions. |
| W2 | Fixed for same-document version matching | workflows.py score_materiality 40–60 checks matter, document and version. Distinguish already invalidated approvals from pending ones and normalize cross-ID replacements if supported. |
| W3 | Partial, overclaimed | workflows.py evaluate_observation_window 115 onward emits differentiated actions. web/app.py 1157–1169 translates even cancel/reschedule into create_task owned by uploader. Persist target, owner, dependency and proposed change, or label as review-only. |
| W4 | Partial, overclaimed | runner.py 305–347 orders the tested sequence correctly. Cursor advances before processing, repeat can initiate a first write, RAM retains execution sets. story_replay.py 327–349 uses parent-held approval data after ping. |
| W5 | Open, incorrectly complete | runner.py _goal_requests_execution 73–78, run_common_case 326–347 still runs every approval on a positive match. Reproduced. |
| W6 | Fixed | runner.py 257–262, store.py 1044–1098 reject unknown operations and check affected rows before receipts. Negative database assertions are meaningful. |
| P1 | Fixed for demo defaults | web/app.py CreateProposalReq 380–395 and workspace_create_proposal 1231–1244 remove fixture defaults. Validate participant ownership and required operation fields. web/index.html 471–514 sample data belongs only in demo mode. |
| P2 | Fixed | acl.py 62–66 and web/app.py 906–907 use scope for shared-only actors. Custom actor regression confirms classification. |
| P3 | Partial, overclaimed | web/portal_helpers.py 155–204 implements selection, 205–265 adds PDF warnings. web/app.py 1205–1215 returns metadata. No application caller of select_relevant_chunks at this checkpoint. Existing compressor is separate. Test upload through final prompt. |
| B1 | Partial, overclaimed | schemas.py OutputEnvelope 318–327 and orchestrator.py 230–240 validate normal synthesis. run 449–456 accepts a direct ReAct answer unvalidated. Facts remain unconstrained, public list ordering and date normalization unproved. |
| B2 | Open, incorrectly complete | runner.py 185–198, 214–219, 275, 358, 378, 392–420 charges actions in advance but orchestration after execution. Policy counter stays zero. Confirmed overrun. |
| B3 | Partial, overclaimed | scripts/validate_cli_contract.py check_semantic_invariants 23–58 checks event ordering, PID cardinality and aggregate counts. Two unrelated PIDs or a pre-existing task can mask missing restoration/effects. Match IDs, cursor and before/after changes. |

### Research and reproducibility

The assignment requires two representative cases per comparison, not a full Cartesian product. The following are Phase 4 deliverables, not prerequisites to begin designing experiments. Do not count historical evidence as newly measured.

| ID | Verdict | Evidence and minimum next step |
|---|---|---|
| R1 | Open, acknowledged | scripts/run_day2_batch_a.py 80–105 predates current orchestration. Repeat three or four methods on two complexities after gate 3. Hold memory policy constant for an orchestration-only claim, or disclose the bundled comparison. |
| R2 | Open, acknowledged | Same script 106–153 has one four-arm context case. Add a second and score current facts, retention, writes and stale recall after gate 4. |
| R3 | Open, acknowledged | Same script 181–216 supports historical synthesis-only comparison. Reuse only compatible fixed-memory runs for the two configurations. |
| R4 | Open, acknowledged | scripts/run_day2_round2_rigor.py 65–137 and historical tables mix versions. Run all selected approaches on both public questions with checked evidence and both profiles represented. |
| R5 | Open, acknowledged | scripts/run_day2_batch_b2.py 136–148 uses a stub. optimizer.py 106–179 is a mechanism, not measured promotion. Connect actual attributed failures, parent/candidate evaluation, safety veto and rollback. |
| R6 | Open, acknowledged | scripts/run_day2_round2_rigor.py 276–306 still uses narrow substring scoring and early event delivery. Use independent development rubrics and actual runtime timing. |
| R7 | Open, acknowledged | evaluators.py 15–96 and historical mixed results need independent trace labels, fixed traces and confusion counts. Reuse compatible traces and recompute deterministic judgments first. |
| R8 | Open, acknowledged | scripts/run_day2_round2_rigor.py 138–185 changes context filtering. Name the ablation precisely and retain one valid two-case comparison. |
| R9 | Open, acknowledged | Same script 191–210 and results/day2_batch_b2.csv require matched checked quality, semantic coverage and call/token measurements at both budgets. |
| R10 | Partial, overclaimed | provenance.py 29–75 supplies helpers only. No checkpoint runner imports them. scripts/run_official_common36.py 55–75 still skips by filename and runner.py 420 exports local paths. Require matching fingerprints and complete artifacts before reuse in the actual Phase 4 entry point. |

## Remaining critical and high defects, in correction order

Times are estimates for one engineer, including focused offline checks and excluding inference. Work overlaps. Re-run only affected comparisons on a new, recorded revision. Keep the original frozen runs unchanged.

1. **Critical — execution selection and authority (60–100 min).** In runner.py run_common_case 203–219, 273–347, intersect an explicit request or trusted delivery with the permitted operation and exact action identity. A positive verb is insufficient. When ambiguous, clarify without writing. Reject disallowed tools before spawning a worker. Require duplicates to match a durable pending or completed action. Test two approved actions with only one requested, a missing apply permission, a negated request and an unsolicited repeat. Verify zero unrelated effects and trace the denial. Retest Task 4 and common action cases.

2. **Critical — information flow and transaction identity (2–3 h).** In web/app.py workspace_ask 906–921, 1041–1071 and memory.py build_context_bundle 155–181, scope stale-node reads by matter and visibility before collecting names or reasons. Include every historical input and tool observation in answer visibility. A private historical fact can currently be included while absent from the active maps. Bind step metadata to the request and actor, not all subsequent sequence numbers. Protect sensitive user turns before saving them. In workspace_create_proposal 1231–1244, inherit the actual source visibility. In store.py 1051–1093, 1133 preserve it through effects and graph records. Require explicit release for a shared message. Test private-only history and a private proposal through execution as a lead, then inspect all surfaces as an internal colleague.

   In store.py decide_proposal_atomic 885–909, execute_approved_action_atomic 965–1044 and web/app.py 1295–1297 bind approval, proposal, matter, intent, action and exact source set together. Persist trusted delegation or disable the override. A matching action ID alone can revoke another approval. A different intent can reconcile an old ledger entry. A stale source currently commits invalidation before matching the supplied approval and can turn an executed proposal stale on replay. Keep historical completion immutable, validate authorization to view a receipt, and prevent any new execution on stale sources. Test collision, mismatched IDs, cancellation racing execution, source changes after completion, and a private source without delegation. Retest portal, workflow and memory confidentiality.

3. **Critical for measurement — DAG execution and tool accounting (90–150 min).** store.py 325 creates a thread-bound SQLite connection. orchestrator.py run 546–588 sends database operations and trace writes to pool threads using that connection. Run store work on its owning thread. Parallelize pure retrieval/unit work only, collect traces on the owner, and pass top_k by keyword to resources.py search_bm25 366. Do not disable SQLite thread checks as a shortcut. Enforce capability scope and health for all submitted nodes. Validate unique IDs, arguments and dependencies before dispatch. Mark failure separately from completion, block dependent nodes, and require a valid upstream document selection for a downstream read. Cycles must lead to an explicit unresolved outcome. Test two independent pure calls with a synchronization barrier, a dependent read whose ID comes from retrieval, failed parent, cycle and disabled public research. Assert actual outputs and stored traces, not wave labels.

   Replace runner.py 194–198, 358 and 378 post-hoc counts with a shared pre-dispatch reservation across direct search, fallback, unit, action and retry paths. Count attempts even when a unit name repeats. The normal model client is capped at runner.py 180–184 and llm.py 183–184, 220–255. Injected clients need equivalent limits. runner.py 371–375 passes remaining calls into a run that subtracts cumulative usage again. Use one absolute limit. Count policy breaches from validated effects and disclosures, separately from ACL filtering and blocked requests. A constant zero cannot certify safety. Retest all cost and budget comparisons.

4. **High — current memory and durable recovery (75–120 min).** memory.py 157–175, 212 uses bare stale keys to remove active records even when only a historical version is superseded. Filter by scoped record/version, keep historical facts separate and preserve unrelated current data. runner.py _repair_artifacts_from_memory 123–154 removes the old hearing branch but reactivates artifacts when just one dependency changes. Check every dependency and prior state first and inherit source visibility. Test update, delete, restart, same key in another matter and a partially unresolved multi-source artifact.

   At runner.py 307, 330–339, worker.py 74–76 and story_replay.py 327–349, persist the processed cursor with state changes. Have the replacement worker return and use the restored state for continuation. Demonstrate a fresh supervisor with no previous approval or delivery collections. Verify actual values, tombstones, outstanding work and ledger, not only keys. Match timeout receipts to exact stored effects, including without redelivery. Do not require a repeat to report a verified commit. Retest C03-like memory, C10-like timeout and all three workflow strategies.

5. **High — evidence and learning (60–100 min).** Require missing_qualifications and strict booleans in verifier.py 30–38. Treat ordinary document lookups separately from checked quotations. Use a metered mock to show changed qualifications alter a follow-up query when affordable and that scarce calls remain for verification. For memory.py 76–102 require an explicit positive outcome and validate it against a trace. A compatible tool response is insufficient if the original question remains unresolved. Test omitted verdict fields, unrelated quotes, repeated failed alternatives and actual lesson transfer. Retest investigation, evaluators and lesson arms.

6. **High — reproducibility before spending quota (30–60 min).** Wire provenance into the runner actually used. Record code revision, dirty state, input, prompt, model settings, tool availability, budget, seed/trial and output completeness. A new fingerprint must create a new run location rather than replace a historical result. Test resume after changing one setting, missing evidence, failed trial and portable paths. No live calls needed for this gate.

### Secondary work and scope limits

- **Portal and workflow (45–90 min)** — verify owner membership, require operation-specific fields, and distinguish proposing review from performing cancellation or rescheduling. Exercise a late qualification through the actual upload and synthesis path. Demo presets can remain in the isolated demo.
- **Output and critic (45–75 min)** — validate every final response path, including direct ReAct answers, preserve structured evidence rejection and reconcile the critic's response against supported draft claims. Use one revised answer, without adding another agent.
- **Optional** — production sign-in, general semantic ontology, OCR implementation, extra ablations and a larger planner are unnecessary for the deadline. Disclose local role selection, extraction limits and unavailable costs.

## Regression suite quality

The checkpoint adds 13 tests in tests/test_codex_phase1_security.py, 10 in tests/test_codex_phase2_intelligence.py, five in tests/test_codex_phase3_repro.py and one in tests/test_custom_portal.py. The existing interactive UI test now expects HTTP 409 on stale execution. The 29-test increase is consistent with 40 to 69.

| Tests and lines | What they establish and what they miss |
|---|---|
| Phase 1 66–180 | Private active answer history, public-upload rejection, hidden deletion/collision and private supersession are meaningful negative tests. Add historical-only context, new-key visibility and private derived effects. |
| Phase 1 181–237 | Executed/cancelled terminal transitions and unsupported-operation receipt/ledger checks are useful. Add overlapping decisions and identical action IDs across intents. |
| Phase 1 238–317 | Receipt override and ordering are substantive. The test named two_approvals_one_requested_action asks for a review and expects zero writes. It never exercises selection of one. Restart checks a preseeded key. |
| Phase 1 318–416 | Concurrent tombstone exercise is valuable but scheduling is uncontrolled. Exact materiality, private-source denial and arbitrary external actor are checked. The cited older phase1_correctness test does not demonstrate structured session restoration. |
| Phase 2 45–129 | ReAct sentinel, repeat stop and clarification assertions are useful. DAG test at 79–106 supplies the answer's document ID and checks only wave numbers. Both nodes can fail and the test passes. |
| Phase 2 130–213 | Explicit false flag and scrubbing test the lesson helper, not real failed recovery. NLP and critic tests establish prompt contents, not changed decisions or final claim preservation. |
| Phase 2 214–301 | Missing fields and absent quotation tests cover basic rejection. Investigation mock replaces complete without incrementing model_calls. It asserts step ordering and a derived reserve flag, not enforced limits or changed enquiry. Workflow checks an emitted label, not its durable operation. |
| Phase 3 28–130 | Chunk selection, encrypted/scanned disclosures, synthetic validator, fingerprint helper and API invalid-ID rejection are useful. No runner resume, end-to-end chunk contribution or verified supporting quotation is demonstrated. |
| Custom portal 131 onward and interactive UI | Gate-off/on and explicit stale conflict are meaningful API contracts. Check the remaining results route and final stored state as well. |

## Decision and next checkpoint

**NO-GO for the expensive matrix at this commit.** The passing suite is credible evidence for the behaviors it exercises. The synthetic failures invalidate claims about successful planning, exact execution, budget compliance and current memory. Fix gates 1–4 before shared end-to-end measurements, gate 5 before investigation/learning arms and gate 6 before any expensive run. Repeat the 69 tests plus the failed probes. Confirm the exact revision and experiment manifests before launching. A scoped comparison can proceed once its shared safety, measurement and provenance gates pass. Do not wait for optional UI or architectural work.

Keep the existing transaction core, real worker subprocesses, eight NLP capabilities, retrieval profiles, source-version checks, local workspace separation and model metering. Preserve historical failures. Label subsequent measured corrections post_fix_rerun and disclose prior evaluation exposure. This review establishes neither a revised official score nor held-out performance.
