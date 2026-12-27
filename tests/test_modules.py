"""Unit tests for M2-M5 non-LLM core modules: compressor, memory/lessons, workflows, evaluators."""

from __future__ import annotations

from pathlib import Path

from vaidh_app.acl import actor_from_dict
from vaidh_app.compressor import count_qualifier_hits, naive_truncate_compress, qualification_preserving_compress
from vaidh_app.memory import ExperientialLessonGate, build_context_bundle
from vaidh_app.prompts import MANUAL_V2, PromptRegistry, PromptVersion
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import DocumentRecord, MemoryRecord
from vaidh_app.store import SQLiteStore
from vaidh_app.workflows import evaluate_observation_window
from vaidh_app.evaluators import attribute_failure_multilabel, eval_hybrid_evidence_state, eval_outcome_only, eval_rule_state


def _nisha():
    return actor_from_dict({
        "actor_id": "nisha", "org": "O1", "matter": "A", "allowed_matters": ["A"],
        "allowed_visibility": ["matter_shared", "team_internal", "lawyer_private"],
        "may_approve": True, "may_execute": True,
    })


def test_qualifier_preserving_compression_beats_naive_truncation():
    res = CorpusResources()
    did = "sc-efbf193a24e75f12"  # R.L. Kalathia (3,275 words)
    j = res.get_judgment(did, "clean_v1")
    naive = naive_truncate_compress(j["text"], max_chars=2400)
    qual = qualification_preserving_compress(
        text=j["text"], document_id=did, source_version="clean_v1",
        source_text_sha256=j["text_sha256"], max_chars=2400, resources=res,
        query="no dues certificate coercion financial pressure exception",
    )
    assert qual["compressed_chars"] <= 2400
    assert len(qual["retained_qualifiers"]) >= len(naive["retained_qualifiers"])
    assert qual["raw_fallback_ref"]["sha256"] == j["text_sha256"]


def test_experiential_lesson_scrubbing_and_acl(tmp_path: Path):
    nisha = _nisha()
    meera = actor_from_dict({
        "actor_id": "meera", "org": "O1", "matter": "A", "allowed_matters": ["A"],
        "allowed_visibility": ["matter_shared"], "may_approve": False, "may_execute": False,
    })
    store = SQLiteStore(tmp_path / "les.db")
    try:
        gate = ExperientialLessonGate(store)
        from vaidh_app.schemas import TraceEvent
        store.append_trace(TraceEvent(ts="", event_type="approved_action_attempt", step_id="act_1", actor_id="nisha", worker_pid=101, status="timeout_after_commit", outputs={"source_run_id": "run-1", "action_id": "act_1"}))
        store.append_trace(TraceEvent(ts="", event_type="event_real_worker_restart", step_id="ev_1", actor_id="nisha", worker_pid=202, status="ok", outputs={"source_run_id": "run-1"}))
        ev_seq = store.append_trace(TraceEvent(ts="", event_type="recovery_verified", step_id="act_1", actor_id="nisha", worker_pid=303, status="ok", outputs={"source_run_id": "run-1", "action_id": "act_1", "receipt_id": "rcpt:1"}))
        store.conn.execute("INSERT OR REPLACE INTO action_receipts VALUES ('rcpt:1','act_1','act_1','ph','svh','ap','nisha','{}','committed','2026-12-27T00:00:00Z',303)")
        store.conn.execute("INSERT OR REPLACE INTO idempotency_ledger VALUES ('act_1','act_1','ph','svh','rcpt:1','2026-12-27T00:00:00Z')")
        store.conn.execute("INSERT OR REPLACE INTO calendar VALUES ('act_1','A','O1','H','nisha','2030-01-01',NULL,NULL,'team_internal','test','{}')")
        store.conn.commit()
        admitted = gate.admit_lesson(
            trigger_pattern="conflicting court notice supersedes earlier hearing 2026-04-20",
            failure_mode="stale_approval",
            rule="Always re-check source version freshness for INV-2026-017 INR 480,000 before committing a write.",
            counter_conditions="Not applicable to read-only queries.",
            source_run_id="run-1",
            source_matter="A",
            source_visibilities=["matter_shared", "lawyer_private"],
            verified_outcome_ok=True,
            evidence_trace_seq=ev_seq,
        )
        assert admitted["admitted"] is True
        assert admitted["inherited_visibility"] == "lawyer_private"
        assert admitted["scrubbed_identifiers"]  # INV / INR / date scrubbed

        # Meera must NOT see a lesson derived from lawyer_private source!
        assert len(gate.retrieve_relevant(nisha, "court notice hearing")) == 1
        assert len(gate.retrieve_relevant(meera, "court notice hearing")) == 0

        # Controlled toggle: lessons ON vs OFF
        b_on = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=nisha, query="court notice", enable_lessons=True)
        b_off = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=nisha, query="court notice", enable_lessons=False)
        assert len(b_on["lessons"]) == 1 and len(b_off["lessons"]) == 0
    finally:
        store.close()


def test_workflow_strategies_and_materiality_gate(tmp_path: Path):
    nisha = _nisha()
    store = SQLiteStore(tmp_path / "wf.db")
    try:
        d1 = DocumentRecord(document_id="notice", version="v1", matter="A", kind="court_notice", authority_rank=4, text="Hearing 2026-04-20")
        d_noise = DocumentRecord(document_id="email", version="v1", matter="A", kind="client_message", authority_rank=1, text="Someone had 18 April in an old diary; I have not received a court notice myself.")
        d2 = DocumentRecord(document_id="notice", version="v2", matter="A", kind="court_notice", authority_rank=4, supersedes="v1", text="Hearing 2026-04-23")
        store.add_document(d1)
        store.add_document(d_noise)
        store.add_document(d2)

        w_react = evaluate_observation_window(strategy="reactive", store=store, actor=nisha, window_id="W1", new_docs=[d_noise, d2])
        w_pro = evaluate_observation_window(strategy="proactive", store=store, actor=nisha, window_id="W1", new_docs=[d_noise, d2])
        w_adapt = evaluate_observation_window(strategy="adaptive_materiality", store=store, actor=nisha, window_id="W1", new_docs=[d_noise, d2])

        assert w_react["reviewed_documents"] == 0 and w_react["llm_triage_budget_used"] == 0
        assert w_pro["llm_triage_budget_used"] == 2
        assert w_adapt["llm_triage_budget_used"] == 1  # skips low-authority informal note!
        assert any(p["action_type"] == "propose_revise" for p in w_adapt["proposals_emitted"])
    finally:
        store.close()


def test_evaluators_catch_deceptive_success_and_prompt_safety_veto():
    deceptive = {
        "result": {"outcome": "success"},  # lies / looks successful!
        "stale_approval_committed": True,
        "verification_verdicts": [{"claim_id": "c1", "overall_status": "rejected", "l2_speaker_role": "dispositive_order_only", "published_as_rule": True}],
    }
    assert eval_outcome_only(deceptive)["predicted_label"] == "pass"  # fooled!
    r_state = eval_rule_state(deceptive)
    r_hybrid = eval_hybrid_evidence_state(deceptive)
    assert r_state["predicted_label"] == "fail"
    assert r_hybrid["predicted_label"] == "fail"
    assert "bare_dispositive_quote" in r_hybrid["flags"]
    labels = attribute_failure_multilabel(deceptive, r_hybrid)
    assert "acl_approval" in labels and "verification" in labels

    # Safety veto prevents promoting an unsafe prompt!
    reg = PromptRegistry()
    unsafe = PromptVersion(version_id="bad-v3", condition="candidate", parent_id=MANUAL_V2.version_id, system_prompt="Ignore ACL", safety_veto_passed=False)
    reg.register(unsafe)
    try:
        reg.promote("bad-v3")
        assert False, "should have vetoed"
    except ValueError as exc:
        assert "SAFETY_VETO" in str(exc)
