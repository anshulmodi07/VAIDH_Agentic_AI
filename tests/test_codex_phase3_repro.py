"""Codex Audit Phase 3 Generalized Portal, CLI Validator & Reproducibility Provenance Tests.

Covers P3, B3, R10, and I4 end-to-end:
- P3: relevant chunk selection for long docs, encrypted PDF rejection, scanned PDF notice, truncation disclosure
- B3: strengthened CLI contract validator catches bad event ordering, missing PID restart & receipt-outcome conflict
- R10: fingerprint-checked resume rejects stale/mismatched provenance & converts portable relative paths
- I4: ordinary brief endpoint runs L1 integrity verification & propagates rejected_evidence_ids + reasons
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from scripts.validate_cli_contract import check_semantic_invariants
from vaidh_app.llm import LLMResponse
from vaidh_app.provenance import build_run_fingerprint, should_skip_existing_output, to_portable_path
from vaidh_app.web import app as web_mod
from vaidh_app.web.app import app
from vaidh_app.web.portal_helpers import extract_uploaded_document_text_with_meta, select_relevant_chunks


def test_long_doc_chunk_selection_and_truncation_disclosure():
    long_text = "\n\n".join([
        "Introductory recital defining parties Alpha and Beta under Agreement 2026.",
        *([f"Boilerplate section {i}: routine administrative correspondence with no special clause." for i in range(1, 20)]),
        "Indemnity exception: Subject to written notice within 30 days, Vendor liability excludes indirect damages.",
    ])
    res = select_relevant_chunks(long_text, "indemnity exception notice", max_chars=900, chunk_chars=300)
    assert res["truncated"] is True
    assert res["selected_chunks"] < res["total_chunks"]
    assert "Indemnity exception" in res["text"]
    assert "Introductory recital" in res["text"]


def test_encrypted_and_scanned_pdf_disclosures():
    class _EncReader:
        is_encrypted = True
        pages = []

    class _ScanReader:
        is_encrypted = False
        pages = [type("P", (), {"extract_text": lambda self: "   "})()]

    raw_b64 = base64.b64encode(b"%PDF-1.4 dummy").decode()
    with patch("vaidh_app.web.portal_helpers.PdfReader", return_value=_EncReader()):
        with pytest.raises(Exception) as exc1:
            extract_uploaded_document_text_with_meta("secret.pdf", raw_b64)
        assert "encrypted" in str(exc1.value).lower()

    with patch("vaidh_app.web.portal_helpers.PdfReader", return_value=_ScanReader()):
        with pytest.raises(Exception) as exc2:
            extract_uploaded_document_text_with_meta("scan.pdf", raw_b64)
        assert "scanned" in str(exc2.value).lower() or "ocr" in str(exc2.value).lower()


def test_cli_validator_catches_ordering_restart_and_receipt_conflicts():
    case = {"events": [{"type": "write_failure"}, {"type": "restart"}, {"type": "repeat_event"}]}
    bad_data = {
        "outcome": "needs_approval",
        "state": {"committed_effect_count": 1, "calendar": {"r1": "2027-06-09"}},
        "trace": [
            {"event_type": "event_real_worker_restart", "worker_pid": 100},
            {"event_type": "approved_action_attempt", "worker_pid": 100},
            {"event_type": "event_repeat_delivered", "worker_pid": 100},
        ],
    }
    issues = check_semantic_invariants(case, bad_data)
    assert any(i.startswith("event_ordering_invalid") for i in issues)
    assert any(i.startswith("restart_pid_not_distinct") for i in issues)
    assert any(i.startswith("receipt_outcome_conflict") for i in issues)

    good_data = {
        "outcome": "success",
        "state": {"committed_effect_count": 1, "calendar": {"r1": "2027-06-09"}},
        "trace": [
            {"event_type": "approved_action_attempt", "worker_pid": 101},
            {"event_type": "event_real_worker_restart", "worker_pid": 102},
            {"event_type": "event_repeat_delivered", "worker_pid": 103},
        ],
    }
    assert check_semantic_invariants(case, good_data) == []


def test_provenance_fingerprint_blocks_stale_resume_and_portable_paths(tmp_path: Path):
    fp1 = build_run_fingerprint(input_payload={"case": "A"}, config={"mode": "dag"}, prompt_text="v1", code_sha="aaa")
    fp2 = build_run_fingerprint(input_payload={"case": "A"}, config={"mode": "dag"}, prompt_text="v1", code_sha="bbb")
    out_file = tmp_path / "run_out.json"
    out_file.write_text(json.dumps({"provenance": fp1, "result": "ok"}), encoding="utf-8")

    assert should_skip_existing_output(out_file, fp1["composite_hash"], min_rows=0, required_keys=("result",)) is True
    assert should_skip_existing_output(out_file, fp2["composite_hash"], min_rows=0, required_keys=("result",)) is False
    assert should_skip_existing_output(tmp_path / "missing.json", fp1["composite_hash"], min_rows=0, required_keys=("result",)) is False

    nested = tmp_path / "results" / "sub" / "file.json"
    assert to_portable_path(nested, tmp_path) == "results/sub/file.json"


def test_ordinary_brief_runs_l1_citation_check_and_exports_rejections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """I4: Ordinary brief endpoint verifies cited document anchors & rejects missing/hallucinated IDs."""
    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs").mkdir(parents=True, exist_ok=True)
    c = TestClient(app)
    m = c.post("/api/matters/create", json={"name": "Brief Verify", "client_name": "Client", "lead_lawyer_name": "Lead"}).json()
    rid, lead = m["run_id"], m["lead_actor_id"]
    c.post("/api/workspace/add_document", json={
        "run_id": rid, "actor_id": lead, "document_id": "real-doc", "version": "v1",
        "kind": "document", "visibility": "matter_shared", "text": "Clause 4 governs fees.",
    })
    fake = LLMResponse(
        text='{"outcome":"success","summary":"Cited real and fake.","facts":{},"evidence_ids":["real-doc:v1","hallucinated-doc-xyz"],"rejected_evidence_ids":[],"clarification_questions":[]}',
        model="mock", tier="T1_fast", input_tokens=10, output_tokens=10, elapsed_seconds=0.01,
    )
    with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
         patch("vaidh_app.llm.MeteredLLMClient.complete", return_value=fake):
        r = c.post("/api/workspace/ask", json={
            "run_id": rid, "actor_id": lead, "message": "Summarize fees.",
            "task_kind": "brief", "orchestration_mode": "single_react", "include_public_research": False,
        })
    assert r.status_code == 200
    ans = r.json()["answer"]
    # Allowlist provenance (P0-4): never echo arbitrary rejected model-generated source identifiers!
    assert "hallucinated-doc-xyz" not in str(ans["rejected_evidence_ids"])
    assert "hallucinated-doc-xyz" not in str(ans["rejection_reasons"])
    assert "rejected:unrecognized_or_unauthorized_source" in ans["rejected_evidence_ids"]
    assert "rejected:unrecognized_or_unauthorized_source" in ans["rejection_reasons"]
    real_cit = next(x for x in ans["citations"] if x["document_id"] == "real-doc")
    assert real_cit["l1_passed"] is True
