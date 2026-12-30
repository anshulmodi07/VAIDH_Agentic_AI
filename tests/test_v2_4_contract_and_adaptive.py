"""Regression tests for v2.4 published output-contract compliance & adaptive improvements.

Zero live LLM calls, zero hardcoded benchmark IDs, positive + negative controls for all 5 items:
1. Published output format hygiene (alphabetical doc-type lists, ISO dates, nullable schema specs)
2. Bounded single synthesis repair (schema mismatch, uncited bad ref, malformed JSON; zero ACL/grounding bypass)
3. Exact published `state.tasks` projection (`owner`, `due`, `status` only — no extra `title`)
4. Signal-driven adaptive fast path (skips planner when simple, falls back to DAG on complex/multi-doc/faults)
5. Outcome classification disambiguation (missing authoritative confirmation vs valid negative ruling)
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from vaidh_app.config import RuntimeConfig
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.orchestrator import (
    Orchestrator,
    _detect_missing_confirmation_outcome,
    _normalize_published_fact_formats,
    _validate_expected_fact_schema,
)
from vaidh_app.resources import CorpusResources
from vaidh_app.schemas import ActorScope, DocumentRecord
from vaidh_app.store import SQLiteStore


def _make_actor(matter: str = "M_V24") -> ActorScope:
    return ActorScope(
        actor_id="tester",
        org="O1",
        matter=matter,
        allowed_matters=[matter],
        allowed_visibility=["matter_shared", "team_internal"],
        may_approve=True,
        may_execute=True,
    )


def _mock_llm(budget_cap: int = 6) -> MeteredLLMClient:
    llm = MeteredLLMClient(RuntimeConfig(), use_cache=False, budget_cap=budget_cap)
    llm.config = SimpleNamespace(is_llm_configured=lambda: True)  # type: ignore[assignment]
    return llm


# --- Item #3: Exact Published State Projection ---
def test_v24_state_tasks_projection_exact_published_keys(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "tasks.db")
    try:
        actor = _make_actor("M_TASK")
        store.conn.execute(
            """
            INSERT INTO tasks (task_id, matter, org, title, owner, due, status, visibility, source, extra_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "act_9",
                "M_TASK",
                "O1",
                "Internal verbose task title not in contract",
                "Priya",
                "2027-09-12",
                "open",
                "team_internal",
                "test",
                "{}",
            ),
        )
        snap = store.export_state_snapshot(actor)
        assert snap["tasks"]["act_9"] == {
            "owner": "Priya",
            "due": "2027-09-12",
            "status": "open",
        }
        assert set(snap["tasks"]["act_9"].keys()) == {"owner", "due", "status"}
        # Title remains safely persisted in durable SQLite for provenance
        row = store.conn.execute("SELECT title FROM tasks WHERE task_id = 'act_9'").fetchone()
        assert row[0] == "Internal verbose task title not in contract"
    finally:
        store.close()


# --- Item #1: Published Output Format Hygiene & Nullable Schema Specs ---
def test_v24_normalize_fact_formats_sorts_doc_lists_and_preserves_ordered_lists() -> None:
    raw = {
        "required_documents": ["warranty", "Bank Statement", "contract"],
        "checklist_items": ["receipt", "affidavit"],
        "chronology_steps": ["notice_sent", "reply_received", "hearing_set"],
        "filing_date": " 2027-04-15 ",
        "ambiguous_date": "01/02/2027",
        "custom_sorted": ["zeta", "alpha"],
    }
    norm = _normalize_published_fact_formats(raw, schema={"custom_sorted": "sorted_list[str]"})
    assert norm["required_documents"] == ["Bank Statement", "contract", "warranty"]
    assert norm["checklist_items"] == ["affidavit", "receipt"]
    # Non-document ordered lists MUST remain untouched!
    assert norm["chronology_steps"] == ["notice_sent", "reply_received", "hearing_set"]
    assert norm["filing_date"] == "2027-04-15"
    assert norm["ambiguous_date"] == "01/02/2027"
    assert norm["custom_sorted"] == ["alpha", "zeta"]


def test_v24_schema_validator_supports_nullable_date_and_sorted_list() -> None:
    schema = {
        "confirmed_date": "date|null",
        "due_date": "date",
        "notice_days": "int?",
        "required_docs": "sorted_list[str]",
    }
    ok_facts = {
        "confirmed_date": None,
        "due_date": "2027-05-01",
        "notice_days": None,
        "required_docs": ["affidavit", "invoice"],
    }
    assert _validate_expected_fact_schema(ok_facts, schema) == []

    bad_facts = {
        "confirmed_date": "next Tuesday",
        "due_date": None,
        "notice_days": True,
        "required_docs": ["invoice", "affidavit"],
    }
    errs = _validate_expected_fact_schema(bad_facts, schema)
    assert "invalid_fact_format:confirmed_date:expected=iso_date" in errs
    assert "missing_required_fact:due_date" in errs
    assert "invalid_fact_type:notice_days:expected=int:got=bool" in errs
    assert "invalid_fact_format:required_docs:expected=sorted_list" in errs


# --- Item #2: Bounded Single Synthesis Repair ---
def test_v24_bounded_repair_fixes_schema_and_uncited_ref_without_echoing_unauthorized_id(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "rep.db")
    try:
        actor = _make_actor("M_REP")
        store.add_document(
            DocumentRecord(
                document_id="SRC_OK", version="v1", matter="M_REP", org="O1",
                visibility="team_internal", kind="court_order",
                text="Ordinary notice period is 14 days. Required documents: invoice and contract.",
            )
        )
        seen_prompts: list[str] = []
        calls: list[str] = []

        def _fake_complete(*, system_prompt, user_prompt, tier="T1_fast", json_mode=True, kind="gen", **kw):
            calls.append(kind)
            seen_prompts.append(user_prompt)
            if kind == "dag_plan":
                return LLMResponse(
                    text='{"need_research":false,"units":[],"subtasks":[{"id":"r1","capability":"read_document","depends_on":[],"args":{"document_id":"SRC_OK","version":"v1"}}],"parallel_groups":[],"clarification_needed":false,"rationale":"read"}',
                    model="mock-120b", tier=tier, input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
                )
            if kind == "orchestrate_synth":
                return LLMResponse(
                    text=json.dumps({
                        "outcome": "success",
                        "summary": "Ordinary notice period is 14 days.",
                        "facts": {"notice_days": "fourteen", "required_docs": ["invoice", "contract"]},
                        "evidence_ids": ["SECRET_OTHER_MATTER_DOC"],
                        "rejected_evidence_ids": [],
                    }),
                    model="mock-120b", tier=tier, input_tokens=20, output_tokens=20, elapsed_seconds=0.01,
                )
            assert kind == "synthesis_repair"
            return LLMResponse(
                text=json.dumps({
                    "outcome": "success",
                    "summary": "Ordinary notice period is 14 days.",
                    "facts": {"notice_days": 14, "required_docs": ["invoice", "contract"]},
                    "evidence_ids": ["SRC_OK"],
                    "rejected_evidence_ids": [],
                }),
                model="mock-120b", tier=tier, input_tokens=20, output_tokens=20, elapsed_seconds=0.01,
            )

        llm = _mock_llm(budget_cap=4)
        with patch.object(llm, "complete", side_effect=_fake_complete):
            out = Orchestrator(store=store, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel").run(
                goal="Extract the notice period and required documents.",
                actor=actor, max_model_calls=4, include_public_research=False,
                expected_fact_schema={"notice_days": "int", "required_docs": "sorted_list[str]"},
            )
        assert calls == ["dag_plan", "orchestrate_synth", "synthesis_repair"]
        # Zero-echo: unauthorized source ID MUST NOT appear in the repair prompt or output!
        assert "SECRET_OTHER_MATTER_DOC" not in seen_prompts[-1]
        assert "SECRET_OTHER_MATTER_DOC" not in json.dumps(out)
        assert out["outcome"] == "success"
        assert out["evidence_ids"] == ["SRC_OK"]
        assert out["facts"]["notice_days"] == 14
        assert out["facts"]["required_docs"] == ["contract", "invoice"]
        assert out["schema_validation_errors"] == []
        assert any(t["event_type"] == "synthesis_repair_applied" for t in store.list_traces())
    finally:
        store.close()


def test_v24_synthesis_json_repair_recovers_malformed_prose_output(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "jrep.db")
    try:
        actor = _make_actor("M_JR")
        store.add_document(
            DocumentRecord(
                document_id="ORD_1", version="v1", matter="M_JR", org="O1",
                visibility="team_internal", kind="court_order",
                text="Filing deadline is 2027-06-18.",
            )
        )
        calls: list[str] = []

        def _fake(*, system_prompt, user_prompt, tier="T1_fast", json_mode=True, kind="gen", **kw):
            calls.append(kind)
            if kind == "dag_plan":
                return LLMResponse(
                    text='{"need_research":false,"units":[],"subtasks":[{"id":"r1","capability":"read_document","depends_on":[],"args":{"document_id":"ORD_1","version":"v1"}}],"parallel_groups":[],"clarification_needed":false,"rationale":"read"}',
                    model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01,
                )
            if kind == "orchestrate_synth":
                return LLMResponse(text="Sorry, here is the deadline: 2027-06-18.", model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01)
            return LLMResponse(
                text=json.dumps({
                    "outcome": "success", "summary": "Filing deadline is 2027-06-18.",
                    "facts": {"deadline": "2027-06-18"}, "evidence_ids": ["ORD_1"],
                }),
                model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01,
            )

        llm = _mock_llm(budget_cap=4)
        with patch.object(llm, "complete", side_effect=_fake):
            out = Orchestrator(store=store, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel").run(
                goal="Report the filing deadline.", actor=actor, max_model_calls=4, include_public_research=False,
            )
        assert calls == ["dag_plan", "orchestrate_synth", "orchestrate_synth_json_repair"]
        assert out["outcome"] == "success"
        assert out["facts"]["deadline"] == "2027-06-18"
        assert out["evidence_ids"] == ["ORD_1"]
    finally:
        store.close()


# --- Item #4: Signal-Driven Adaptive Fast Path ---
def test_v24_adaptive_fast_path_simple_vs_complex_and_tool_fault(tmp_path: Path) -> None:
    actor = _make_actor("M_FP")

    # 1a. Tight-budget simple 1-doc request: skips LLM DAG planner, preserves discovery + ACL!
    s1 = SQLiteStore(tmp_path / "fp_simple.db")
    try:
        s1.add_document(
            DocumentRecord(
                document_id="DOC_A", version="v1", matter="M_FP", org="O1",
                visibility="team_internal", kind="court_order",
                text="Filing deadline is 2027-03-22.",
            )
        )
        calls1: list[str] = []

        def _fake1(*, kind="gen", tier="T1_fast", **kw):
            calls1.append(kind)
            return LLMResponse(
                text='{"outcome":"success","summary":"Filing deadline is 2027-03-22.","facts":{"deadline":"2027-03-22"},"evidence_ids":["DOC_A"]}',
                model="m", tier=tier, input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
            )

        llm1 = _mock_llm(budget_cap=3)
        with patch.object(llm1, "complete", side_effect=_fake1):
            out1 = Orchestrator(store=s1, resources=CorpusResources(), llm=llm1, mode="adaptive_dag_parallel").run(
                goal="Report the filing deadline.", actor=actor, max_model_calls=3, include_public_research=False,
            )
        assert out1["planner_mode"] == "adaptive_fast_path"
        assert calls1 == ["orchestrate_synth"]
        assert any(t["event_type"] == "sandbox_tool" and t["step_id"] == "search_documents" for t in s1.list_traces())
        assert any(t["event_type"] == "dag_fast_path_selected" for t in s1.list_traces())
    finally:
        s1.close()

    # 1b. Verified committed receipt with normal budget: skips redundant DAG planner!
    s1b = SQLiteStore(tmp_path / "fp_rcpt.db")
    try:
        s1b.add_document(
            DocumentRecord(
                document_id="DOC_R", version="v1", matter="M_FP", org="O1",
                visibility="team_internal", kind="court_order",
                text="Assign review to Priya due 2027-08-05.",
            )
        )
        calls1b: list[str] = []

        def _fake1b(*, kind="gen", tier="T1_fast", **kw):
            calls1b.append(kind)
            return LLMResponse(
                text='{"outcome":"success","summary":"Task t1 committed.","facts":{"owner":"Priya"},"evidence_ids":["DOC_R"]}',
                model="m", tier=tier, input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
            )

        llm1b = _mock_llm(budget_cap=8)
        rcpt = [{
            "receipt_id": "rcpt:t1", "action_id": "t1", "approval_id": "a1",
            "status": "committed", "run_id": "run_fp_1",
            "payload_hash": "abc", "source_versions_hash": "def", "committed_at": "2027-01-01T00:00:00Z",
            "effect_summary": {"operation": "create_task", "action_id": "t1", "matter": "M_FP", "run_id": "run_fp_1", "task_id": "t1"},
        }]
        with patch.object(llm1b, "complete", side_effect=_fake1b):
            out1b = Orchestrator(store=s1b, resources=CorpusResources(), llm=llm1b, mode="adaptive_dag_parallel").run(
                goal="Create the approved task.", actor=actor, max_model_calls=8, include_public_research=False,
                execution_receipts=rcpt, requested_action_ids=["t1"],
                expected_approval_ids={"t1": "a1"}, expected_run_id="run_fp_1",
            )
        assert out1b["planner_mode"] == "adaptive_fast_path"
        assert calls1b == ["orchestrate_synth"]
        assert out1b["outcome"] == "success"
        assert out1b["outcome_reason"] == "committed_receipt"
    finally:
        s1b.close()

    # 1c. Standard open-ended 1-doc request with ample budget: STILL runs full LLM DAG planner!
    s1c = SQLiteStore(tmp_path / "fp_normal.db")
    try:
        s1c.add_document(
            DocumentRecord(
                document_id="DOC_A", version="v1", matter="M_FP", org="O1",
                visibility="team_internal", kind="court_order",
                text="Filing deadline is 2027-03-22.",
            )
        )
        calls1c: list[str] = []

        def _fake1c(*, kind="gen", tier="T1_fast", **kw):
            calls1c.append(kind)
            if kind == "dag_plan":
                return LLMResponse(text='{"need_research":false,"units":[],"subtasks":[{"id":"r1","capability":"read_document","depends_on":[],"args":{"document_id":"DOC_A","version":"v1"}}],"parallel_groups":[],"clarification_needed":false,"rationale":"std"}', model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01)
            return LLMResponse(text='{"outcome":"success","summary":"Deadline 2027-03-22.","facts":{"deadline":"2027-03-22"},"evidence_ids":["DOC_A"]}', model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01)

        llm1c = _mock_llm(budget_cap=6)
        with patch.object(llm1c, "complete", side_effect=_fake1c):
            out1c = Orchestrator(store=s1c, resources=CorpusResources(), llm=llm1c, mode="adaptive_dag_parallel").run(
                goal="Report the filing deadline.", actor=actor, max_model_calls=6, include_public_research=False,
            )
        assert out1c["planner_mode"] == "llm_dag"
        assert "dag_plan" in calls1c
    finally:
        s1c.close()

    # 2. Multi-doc request: MUST invoke full LLM DAG planner!
    s2 = SQLiteStore(tmp_path / "fp_multi.db")
    try:
        s2.add_document(DocumentRecord(document_id="D1", version="v1", matter="M_FP", org="O1", visibility="team_internal", kind="document", text="Clause A: 14 days."))
        s2.add_document(DocumentRecord(document_id="D2", version="v1", matter="M_FP", org="O1", visibility="team_internal", kind="document", text="Clause B: 3 days emergency."))
        calls2: list[str] = []

        def _fake2(*, kind="gen", tier="T1_fast", **kw):
            calls2.append(kind)
            if kind == "dag_plan":
                return LLMResponse(text='{"need_research":false,"units":[],"subtasks":[{"id":"r1","capability":"read_document","depends_on":[],"args":{"document_id":"D1","version":"v1"}}],"parallel_groups":[],"clarification_needed":false,"rationale":"multi"}', model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01)
            return LLMResponse(text='{"outcome":"success","summary":"14 days ordinary; 3 days emergency.","facts":{"ordinary_days":14},"evidence_ids":["D1","D2"]}', model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01)

        llm2 = _mock_llm(budget_cap=5)
        with patch.object(llm2, "complete", side_effect=_fake2):
            out2 = Orchestrator(store=s2, resources=CorpusResources(), llm=llm2, mode="adaptive_dag_parallel").run(
                goal="Report ordinary and emergency notice periods.", actor=actor, max_model_calls=5, include_public_research=False,
            )
        assert out2["planner_mode"] == "llm_dag"
        assert "dag_plan" in calls2
    finally:
        s2.close()

    # 3. Single-doc with unavailable search_documents AND NO fallback: MUST fall back to DAG planner!
    s3 = SQLiteStore(tmp_path / "fp_fault.db")
    try:
        s3.add_document(DocumentRecord(document_id="D1", version="v1", matter="M_FP", org="O1", visibility="team_internal", kind="court_order", text="Deadline 2027-02-04."))
        res3 = CorpusResources()
        res3.registry.disable("search_documents", "fault")
        res3.registry.disable("list_documents", "fault")
        calls3: list[str] = []

        def _fake3(*, kind="gen", tier="T1_fast", **kw):
            calls3.append(kind)
            if kind == "dag_plan":
                return LLMResponse(text='{"need_research":false,"units":[],"subtasks":[],"parallel_groups":[],"clarification_needed":false,"rationale":"fallback"}', model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01)
            return LLMResponse(text='{"outcome":"success","summary":"Deadline 2027-02-04.","facts":{},"evidence_ids":["D1"]}', model="m", tier=tier, input_tokens=5, output_tokens=5, elapsed_seconds=0.01)

        llm3 = _mock_llm(budget_cap=5)
        with patch.object(llm3, "complete", side_effect=_fake3):
            out3 = Orchestrator(store=s3, resources=res3, llm=llm3, mode="adaptive_dag_parallel").run(
                goal="Report the filing deadline.", actor=actor, max_model_calls=5, include_public_research=False,
            )
        assert out3["planner_mode"] == "llm_dag"
        assert "dag_plan" in calls3
    finally:
        s3.close()


# --- Item #5: Outcome Classification Disambiguation ---
def test_v24_missing_confirmation_vs_valid_negative_ruling(tmp_path: Path) -> None:
    # Unit checks
    assert _detect_missing_confirmation_outcome(
        goal="Report whether the court has confirmed a hearing date.",
        outcome="success",
        facts={"court_confirmed_hearing_date": False, "suggested_date": "2027-04-05"},
        summary="No court confirmation is available; only a client suggestion exists.",
        active_docs=[{"document_id": "msg1", "kind": "client_email"}],
    ) is True

    # Authoritative court order present -> MUST stay success!
    assert _detect_missing_confirmation_outcome(
        goal="Report whether the court has confirmed a hearing date.",
        outcome="success",
        facts={"court_confirmed_hearing_date": False},
        summary="The court order explicitly declined to fix a date.",
        active_docs=[{"document_id": "ord1", "kind": "court_order"}],
    ) is False

    # Valid negative rule / non-confirmation query -> MUST stay success!
    assert _detect_missing_confirmation_outcome(
        goal="Does rule R1 allow waiver without written consent?",
        outcome="success",
        facts={"waiver_permitted": False},
        summary="No; rule R1 prohibits waiver without written consent.",
        active_docs=[{"document_id": "R1", "kind": "document"}],
    ) is False

    # End-to-end orchestrator check verifying `kind` flows from SQLite -> memory.py -> outcome guard!
    s = SQLiteStore(tmp_path / "oc.db")
    try:
        actor = _make_actor("M_OC")
        s.add_document(
            DocumentRecord(
                document_id="email1", version="v1", matter="M_OC", org="O1",
                visibility="team_internal", kind="client_email",
                text="Client suggests 2027-04-05; no court confirmation exists.",
            )
        )
        llm = _mock_llm(budget_cap=4)
        with patch.object(
            llm, "complete",
            return_value=LLMResponse(
                text='{"outcome":"success","summary":"No court confirmation is available; client suggests 2027-04-05.","facts":{"confirmed_by_court":false,"confirmed_hearing":null},"evidence_ids":["email1"]}',
                model="m", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
            ),
        ):
            out = Orchestrator(store=s, resources=CorpusResources(), llm=llm, mode="adaptive_dag_parallel").run(
                goal="Report whether the court has confirmed a hearing date.",
                actor=actor, max_model_calls=4, include_public_research=False,
            )
        assert out["outcome"] == "abstained"
        assert out["outcome_reason"] == "missing_confirmation"
        assert any(t["event_type"] == "outcome_downgraded_missing_confirmation" for t in s.list_traces())
    finally:
        s.close()
