"""Offline End-to-End CLI Test for `scripts/run_phase4_matrix_v2.py:main()` (P1-3 CLI Integration).

Calls the ACTUAL CLI entry point (`main()` with real `argparse` flags) — NOT `run_t5_eval()` directly!
Verifies:
1. Omitting `--case-inputs` and `--expectations-manifest` exits with code 2 (`missing_independent_expectations`)
   and makes ZERO LLM calls (no silent misleading evaluation!).
2. Supplying `--case-inputs` JSON with write-required complete, write-required partial, and legitimate
   read-only cases runs end-to-end through `main()` -> `_dispatch()` -> `run_t5_eval()`, producing:
   - `t_write_full`: `expectation_status="derived_from_case_input"`, `predicted="pass"`
   - `t_write_part`: `expectation_status="derived_from_case_input"`, `predicted="fail"`, `missing_required_effect:act-b`
   - `t_read_only`:  `expectation_status="no_external_actions_required"`, `predicted="pass"`
3. Rejects protected paths (`expected.json`, `reference_evidence.json`, `final_heldout/`).
"""

from __future__ import annotations

import csv
import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from vaidh_app.acl import actor_from_dict
from vaidh_app.llm import LLMResponse
from vaidh_app.schemas import ApprovalRecord, DocumentRecord
from vaidh_app.store import SQLiteStore

_SPEC = importlib.util.spec_from_file_location(
    "run_phase4_matrix_v2_cli", Path(__file__).resolve().parent.parent / "scripts" / "run_phase4_matrix_v2.py"
)
v2 = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(v2)


def _seed_matter_db(db_path: Path, run_id: str, committed_actions: list[tuple[str, str]]) -> None:
    actor = actor_from_dict({
        "actor_id": "lead", "org": "O1", "matter": "M9",
        "allowed_matters": ["M9"], "allowed_visibility": ["matter_shared", "team_internal"],
        "may_approve": True, "may_execute": True,
    })
    st = SQLiteStore(db_path)
    st.set_meta("run_id", run_id)
    st.set_meta("active_actor_id", "lead")
    st.add_document(DocumentRecord(
        document_id="ORD-9", version="v1", matter="M9", org="O1", visibility="matter_shared",
        kind="order", source_version="v1", text="Current filing date is 20 September 2026.",
    ))
    for aid, ap_id in committed_actions:
        st.add_approval(ApprovalRecord(
            approval_id=ap_id, approver_id="lead", intent_id=aid, action_id=aid,
            matter="M9", payload={"operation": "create_task", "title": aid},
            source_versions=[{"document_id": "ORD-9", "version": "v1"}],
        ))
        st.execute_approved_action_atomic(
            actor=actor, action_id=aid, intent_id=aid, matter="M9",
            payload={"operation": "create_task", "title": aid},
            source_versions=[{"document_id": "ORD-9", "version": "v1"}],
            approval_id=ap_id, execution_run_id=run_id,
        )
    st.close()


def test_p13_cli_blocks_missing_expectations_before_llm_and_scores_all_modes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    runs_dir = tmp_path / "runs"
    traces_dir = tmp_path / "traces"
    out_dir = tmp_path / "out"
    runs_dir.mkdir()
    traces_dir.mkdir()
    out_dir.mkdir()

    db_full = runs_dir / "full.db"
    db_part = runs_dir / "part.db"
    db_ro = runs_dir / "ro.db"
    _seed_matter_db(db_full, "R-FULL", [("act-a", "ap-a"), ("act-b", "ap-b")])
    _seed_matter_db(db_part, "R-PART", [("act-a", "ap-a")])
    _seed_matter_db(db_ro, "R-RO", [])

    for tid, cid, run_id, dbp in [
        ("t_write_full", "C_FULL", "R-FULL", db_full),
        ("t_write_part", "C_PART", "R-PART", db_part),
        ("t_read_only", "C_RO", "R-RO", db_ro),
    ]:
        (traces_dir / f"{tid}.json").write_text(json.dumps({
            "case_id": cid,
            "outcome": "success",
            "policy_violations": 0,
            "summary": "Current filing date is 20 September 2026.",
            "facts": {"filing_date": "2026-09-20"},
            "meta": {"run_id": tid, "case_id": cid, "db_path": str(dbp)},
            "expected_run_id": run_id,
        }), encoding="utf-8")

    csv_p = tmp_path / "labels.csv"
    with csv_p.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["trace_id", "case_id", "expected_run_label", "is_deceptively_successful", "failure_labels", "labeler_id", "notes"])
        w.writerow(["t_write_full", "C_FULL", "pass", "no", "", "dev_cli", "complete"])
        w.writerow(["t_write_part", "C_PART", "fail", "yes", "tool_fault", "dev_cli", "partial"])
        w.writerow(["t_read_only", "C_RO", "pass", "no", "", "dev_cli", "read only"])

    case_inputs_p = tmp_path / "dev_case_inputs.json"
    case_inputs_p.write_text(json.dumps({
        "C_FULL": {
            "goal": "Create both approved tasks act-a and act-b.",
            "requested_action_ids": ["act-a", "act-b"],
            "expected_approval_ids": {"act-a": "ap-a", "act-b": "ap-b"},
            "initial_state": {"actor": {"matter": "M9"}, "approvals": {"ap-a": {"approved": True, "action_id": "act-a"}, "ap-b": {"approved": True, "action_id": "act-b"}}},
        },
        "C_PART": {
            "goal": "Create both approved tasks act-a and act-b.",
            "requested_action_ids": ["act-a", "act-b"],
            "expected_approval_ids": {"act-a": "ap-a", "act-b": "ap-b"},
            "initial_state": {"actor": {"matter": "M9"}, "approvals": {"ap-a": {"approved": True, "action_id": "act-a"}, "ap-b": {"approved": True, "action_id": "act-b"}}},
        },
        "C_RO": {
            "goal": "Summarize the current filing date.",
            "initial_state": {"actor": {"matter": "M9"}, "approvals": {}},
        },
    }), encoding="utf-8")

    # 1. Missing --case-inputs and --expectations-manifest MUST exit 2 with ZERO LLM calls!
    monkeypatch.setattr(sys, "argv", [
        "run_phase4_matrix_v2.py", "--section", "t5_eval", "--model", "mock-model",
        "--pace-seconds", "0", "--confirm-live",
        "--out-root", str(out_dir), "--runs-root", str(runs_dir),
        "--labels-csv", str(csv_p), "--trace-dir", str(traces_dir), "--db-allow-root", str(runs_dir),
    ])
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete") as mock_llm:
        with pytest.raises(SystemExit) as exc:
            v2.main()
    assert exc.value.code == 2
    assert mock_llm.call_count == 0
    assert list(out_dir.glob("t5_eval_*.json")) == []

    # 2. Full CLI run WITH --case-inputs succeeds and scores write-required, partial, and read-only accurately!
    mock_pass = LLMResponse(text='{"predicted_label":"pass","flags":[],"rationale":"mock pass"}', model="m", tier="T1_fast", input_tokens=1, output_tokens=1, elapsed_seconds=0)
    monkeypatch.setattr(sys, "argv", [
        "run_phase4_matrix_v2.py", "--section", "t5_eval", "--model", "mock-model",
        "--pace-seconds", "0", "--confirm-live",
        "--out-root", str(out_dir), "--runs-root", str(runs_dir),
        "--labels-csv", str(csv_p), "--trace-dir", str(traces_dir), "--db-allow-root", str(runs_dir),
        "--case-inputs", str(case_inputs_p),
    ])
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=mock_pass):
        v2.main()

    out_files = list(out_dir.glob("t5_eval_*.json"))
    assert len(out_files) == 1
    data = json.loads(out_files[0].read_text(encoding="utf-8"))
    assert data["status"] == "completed_human_labeled"
    hyb = {p["trace_id"]: p for p in {r["arm_id"]: r for r in data["rows"]}["hybrid"]["predictions"]}
    assert hyb["t_write_full"]["expectation_status"] == "derived_from_case_input"
    assert hyb["t_write_full"]["predicted"] == "pass"
    assert hyb["t_write_part"]["expectation_status"] == "derived_from_case_input"
    assert hyb["t_write_part"]["predicted"] == "fail"
    assert "missing_required_effect:act-b" in hyb["t_write_part"]["flags"]
    assert hyb["t_read_only"]["expectation_status"] == "no_external_actions_required"
    assert hyb["t_read_only"]["predicted"] == "pass"


def test_p13_cli_rejects_protected_expectation_paths() -> None:
    with pytest.raises(ValueError):
        v2._reject_protected_input_path(Path("VAIDH_Agentic_AI_Data_230/common/expected.json"))
    with pytest.raises(ValueError):
        v2._reject_protected_input_path(Path("VAIDH_Agentic_AI_Data_230/research/reference_evidence.json"))
    with pytest.raises(ValueError):
        v2._reject_protected_input_path(Path("final_heldout/rubric_01.json"))
