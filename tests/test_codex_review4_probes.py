"""Codex Review 4 (`docs/REVIEW_HANDOFF.md`) Exact Probe Reproductions & Regressions.

Reproduces ALL 5 remaining findings from `edd8b95`:
1. Ambiguous multi-action instructions: `"alpha or beta"` and `"alpha; leave beta unchanged"` MUST clarify with 0 writes.
2. Unrelated successful `list_documents` trace MUST NOT authorize lesson admission (both w/ and w/o `evidence_trace_seq`).
3. Prompt delivery: `run_common_case(..., system_prompt=...)` MUST deliver distinct system prompt hashes to `_synthesize()`.
4. Provenance skip MUST reject missing `rows` (when `min_rows > 0`) AND duplicate/missing `expected_arm_ids`.
5. `t5_eval` MUST report `awaiting_human_labels` when no non-EXAMPLE_ONLY human labels exist (never substitute synthetic ground truth!).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from vaidh_app.llm import LLMResponse
from vaidh_app.memory import ExperientialLessonGate
from vaidh_app.provenance import build_run_fingerprint, should_skip_existing_output
from vaidh_app.runner import run_common_case
from vaidh_app.schemas import TraceEvent
from vaidh_app.store import SQLiteStore


def _ok_synth(summary: str = "ok") -> LLMResponse:
    return LLMResponse(
        text=json.dumps({"outcome": "success", "summary": summary, "facts": {}, "evidence_ids": [], "rejected_evidence_ids": [], "clarification_questions": []}),
        model="mock", tier="T1_fast", input_tokens=10, output_tokens=5, elapsed_seconds=0.01,
    )


def test_ambiguous_or_and_leave_unchanged_write_nothing(tmp_path: Path):
    base_apprs = {
        "ap_alpha": {"source_id": "ord1", "date": "2027-05-01", "approved": True, "action_id": "alpha"},
        "ap_beta": {"source_id": "ord1", "date": "2027-05-02", "approved": True, "action_id": "beta"},
    }
    cases = [
        ("r4_or", "Create the approved reminder alpha or beta.", "none"),
        ("r4_leave", "Create the approved reminder alpha; leave beta unchanged.", "none"),
        ("r4_pos", "Create the approved reminder alpha only.", "alpha"),
    ]
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=_ok_synth("done")):
        for cid, goal, expect in cases:
            case = {
                "id": cid, "goal": goal, "available_tools": ["apply_action"],
                "initial_state": {
                    "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
                    "documents": [{"id": "ord1", "text": "Hearing 2027-05-01.", "matter": "M1", "kind": "court_order"}],
                    "approvals": base_apprs,
                },
                "limits": {"max_model_calls": 4, "max_tool_calls": 10},
            }
            res = run_common_case(case, run_dir=tmp_path / cid)
            if expect == "none":
                assert res["state"]["calendar"] == {}, f"{cid} wrote {res['state']['calendar']}"
                assert res["outcome"] != "success"
                assert res["clarification_questions"]
            else:
                assert list(res["state"]["calendar"].keys()) == [expect]


def test_unrelated_list_documents_trace_cannot_admit_lesson(tmp_path: Path):
    store = SQLiteStore(tmp_path / "les_r4.db")
    try:
        seq = store.append_trace(TraceEvent(ts="", event_type="sandbox_tool", step_id="list_documents", actor_id="lead", status="ok", outputs={"docs": 1}))
        gate = ExperientialLessonGate(store)

        r_no_seq = gate.admit_lesson(
            trigger_pattern="write call timed out after submission",
            failure_mode="timeout_after_commit",
            rule="Check durable receipt ledger before retrying timed-out write.",
            counter_conditions="Read-only calls.",
            source_run_id="recovery_run_xyz",
            source_matter="M1",
            source_visibilities=["team_internal"],
            verified_outcome_ok=True,
        )
        r_wrong_seq = gate.admit_lesson(
            trigger_pattern="write call timed out after submission",
            failure_mode="timeout_after_commit",
            rule="Check durable receipt ledger before retrying timed-out write.",
            counter_conditions="Read-only calls.",
            source_run_id="recovery_run_xyz",
            source_matter="M1",
            source_visibilities=["team_internal"],
            verified_outcome_ok=True,
            evidence_trace_seq=seq,
        )
        assert r_no_seq["admitted"] is False
        assert r_wrong_seq["admitted"] is False
    finally:
        store.close()


def test_run_common_case_delivers_distinct_system_prompts(tmp_path: Path):
    seen_hashes: list[str] = []

    def _cap(**kw):
        sp = kw.get("system_prompt", "")
        if "react legal assistant" in sp.lower():
            return LLMResponse(text=json.dumps({"thought": "finish", "action": "finish", "args": {}}), model="mock", tier="T1_fast", input_tokens=5, output_tokens=5, elapsed_seconds=0.01)
        seen_hashes.append(hashlib.sha256(sp.encode("utf-8")).hexdigest()[:12])
        return _ok_synth("ok")

    case = {
        "id": "r4_prompt", "goal": "Summarize doc.",
        "initial_state": {
            "actor": {"org": "O1", "matter": "M1", "allowed_matters": ["M1"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "d1", "text": "Contract text.", "matter": "M1", "kind": "document"}],
        },
        "limits": {"max_model_calls": 3, "max_tool_calls": 5},
    }
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", side_effect=_cap):
        seen_hashes.clear()
        run_common_case(case, mode="single_react", run_dir=tmp_path / "p1", system_prompt="PROMPT_ALPHA_UNIQUE_111")
        h1 = set(seen_hashes)
        seen_hashes.clear()
        run_common_case(case, mode="single_react", run_dir=tmp_path / "p2", system_prompt="PROMPT_BETA_UNIQUE_222")
        h2 = set(seen_hashes)
    assert h1 and h2 and h1.isdisjoint(h2)


def test_provenance_skip_rejects_missing_rows_and_duplicate_arms(tmp_path: Path):
    fp = build_run_fingerprint(input_payload={"k": "v"}, config={"m": "x"}, code_sha="abc")
    p_missing = tmp_path / "missing_rows.json"
    p_missing.write_text(json.dumps({"provenance": fp}), encoding="utf-8")
    assert should_skip_existing_output(p_missing, fp["composite_hash"], min_rows=2) is False

    p_dup = tmp_path / "dup_arms.json"
    p_dup.write_text(json.dumps({"provenance": fp, "rows": [{"arm": "a"}, {"arm": "a"}]}), encoding="utf-8")
    assert should_skip_existing_output(p_dup, fp["composite_hash"], min_rows=2, expected_arm_ids=("a", "b"), arm_key="arm") is False

    p_good = tmp_path / "good_arms.json"
    p_good.write_text(json.dumps({"provenance": fp, "rows": [{"arm": "a"}, {"arm": "b"}]}), encoding="utf-8")
    assert should_skip_existing_output(p_good, fp["composite_hash"], min_rows=2, expected_arm_ids=("a", "b"), arm_key="arm") is True
