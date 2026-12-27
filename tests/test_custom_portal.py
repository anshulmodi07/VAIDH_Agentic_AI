"""Phase 3 tests: Generalized 3-Section Legal Portal (custom matters, uploads, version diff, Lab isolation)."""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vaidh_app.store import SQLiteStore
from vaidh_app.web import app as web_mod
from vaidh_app.web.app import app


def _setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(web_mod, "RUNS_DIR", tmp_path / "runs")
    (tmp_path / "runs").mkdir(parents=True, exist_ok=True)
    res_dir = tmp_path / "results"
    res_dir.mkdir(parents=True, exist_ok=True)
    (res_dir / "dev_sample.csv").write_text("case_id,metric\nC01,1.0\n", encoding="utf-8")
    monkeypatch.setattr(web_mod, "RESULTS_DIR", res_dir)
    return TestClient(app)


def test_custom_matter_participants_isolation_and_no_story_leakage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    c = _setup(tmp_path, monkeypatch)
    # Also create a Demo session and a Lab run to prove /api/matters/list & /api/lab/runs stay strictly separated!
    demo_rid = c.post("/api/workspace/new", json={"seed_demo": True}).json()["run_id"]
    lab_dir = tmp_path / "runs" / "C01-single_react-deadbeef"
    s = SQLiteStore(lab_dir / "state.db")
    s.close()

    r_m = c.post("/api/matters/create", json={
        "name": "Acme Software IP Indemnity",
        "client_name": "Acme Labs",
        "opposing_party": "Beta Cloud Inc.",
        "lead_lawyer_name": "Priya Nair",
        "description": "Indemnity dispute over open-source license notice.",
    })
    assert r_m.status_code == 200
    ws_rid = r_m.json()["run_id"]
    lead_id = r_m.json()["lead_actor_id"]
    assert ws_rid.startswith("ws_")

    # /api/matters/list returns ONLY custom ws_* workspace!
    ws_list = c.get("/api/matters/list").json()["workspaces"]
    assert [w["run_id"] for w in ws_list] == [ws_rid]

    # Add external client rep (matter_shared only, no approve/write)
    r_p = c.post("/api/matters/participants", json={
        "run_id": ws_rid, "requester_actor_id": lead_id,
        "actor_id": "client_sam", "name": "Sam", "role": "Client Rep",
        "allowed_visibility": ["matter_shared"], "may_approve": False, "may_execute": False,
    })
    assert r_p.status_code == 200

    # Zero Matter A/B story docs leaked into the custom matter!
    st_lead = c.get(f"/api/state?actor_id={lead_id}&run_id={ws_rid}").json()
    assert st_lead["documents"] == [] and st_lead["memories"] == []
    assert st_lead["is_custom_workspace"] is True

    # Non-approver cannot add participants
    assert c.post("/api/matters/participants", json={
        "run_id": ws_rid, "requester_actor_id": "client_sam",
        "actor_id": "rogue", "name": "Rogue", "role": "Rogue",
    }).status_code == 403

    # Lab runs browser requires dev inspector (404 by default) & blocks mutation (403)!
    monkeypatch.delenv("VAIDH_ENABLE_DEV_INSPECTOR", raising=False)
    assert c.get("/api/lab/runs").status_code == 404
    monkeypatch.setenv("VAIDH_ENABLE_DEV_INSPECTOR", "true")
    lab_runs = c.get("/api/lab/runs").json()["runs"]
    assert all(not r["run_id"].startswith("ws_") for r in lab_runs)
    assert any(r["run_id"] == lab_dir.name for r in lab_runs)
    assert c.post("/api/workspace/add_document", json={
        "run_id": lab_dir.name, "actor_id": "nisha", "document_id": "tamper", "version": "v1", "text": "no",
    }).status_code == 403
    assert demo_rid.startswith("ui_session_")


def test_upload_auto_extraction_contradiction_and_version_diff(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    c = _setup(tmp_path, monkeypatch)
    m = c.post("/api/matters/create", json={"name": "Lease Dispute", "client_name": "North Co", "lead_lawyer_name": "Maya"}).json()
    ws_rid, lead = m["run_id"], m["lead_actor_id"]

    # Reject unsupported file extension
    bad_b64 = base64.b64encode(b"malicious").decode()
    assert c.post("/api/workspace/upload", json={
        "run_id": ws_rid, "actor_id": lead, "filename": "virus.exe", "content_base64": bad_b64,
        "document_id": "bad", "version": "v1",
    }).status_code == 400

    # Valid TXT upload v1 -> auto extracts facts!
    v1_txt = b"Commercial lease agreement.\nTermination date: 2027-06-01.\nPenalty claimed: USD 12,000 under Clause 9."
    r1 = c.post("/api/workspace/upload", json={
        "run_id": ws_rid, "actor_id": lead, "filename": "lease_v1.txt",
        "content_base64": base64.b64encode(v1_txt).decode(),
        "document_id": "lease-doc", "version": "v1", "kind": "document", "visibility": "matter_shared",
    })
    assert r1.status_code == 200
    assert r1.json()["extraction"]["extracted_count"] >= 2
    assert "termination_date" in r1.json()["extraction"]["written_keys"]

    # Upload conflicting email WITHOUT explicit supersedes -> flags semantic contradiction & emits proposal w/ effect_preview!
    alt_txt = b"Opposing counsel states termination date: 2027-05-15."
    r2 = c.post("/api/workspace/upload", json={
        "run_id": ws_rid, "actor_id": lead, "filename": "opp_email.txt",
        "content_base64": base64.b64encode(alt_txt).decode(),
        "document_id": "opp-email", "version": "v1", "kind": "client_email", "visibility": "team_internal",
    })
    assert r2.status_code == 200
    assert len(r2.json()["extraction"]["contradictions"]) == 1
    assert len(r2.json()["persisted_proposals"]) == 1

    st = c.get(f"/api/state?actor_id={lead}&run_id={ws_rid}").json()
    assert "Creates 1 sandbox task" in st["proposals"][0]["effect_preview"]

    # Upload superseding lease v2 -> check version history & unified diff!
    v2_txt = b"Commercial lease agreement (amended).\nTermination date: 2027-07-01.\nPenalty claimed: USD 12,000 under Clause 9."
    r3 = c.post("/api/workspace/upload", json={
        "run_id": ws_rid, "actor_id": lead, "filename": "lease_v2.txt",
        "content_base64": base64.b64encode(v2_txt).decode(),
        "document_id": "lease-doc", "version": "v2", "supersedes": "v1", "kind": "document", "visibility": "matter_shared",
    })
    assert r3.status_code == 200
    hist = c.get(f"/api/document/history?document_id=lease-doc&actor_id={lead}&run_id={ws_rid}").json()["versions"]
    assert len(hist) == 2
    assert hist[0]["status"] == "superseded" and hist[1]["status"] == "active"
    assert "-Termination date: 2027-06-01." in hist[1]["diff_from_previous"]
    assert "+Termination date: 2027-07-01." in hist[1]["diff_from_previous"]


def test_lab_datasets_path_traversal_blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # S7: When server-side dev inspector is disabled (default), ALL lab & trace routes return 404!
    monkeypatch.delenv("VAIDH_ENABLE_DEV_INSPECTOR", raising=False)
    c = _setup(tmp_path, monkeypatch)
    assert c.get("/api/lab/runs").status_code == 404
    assert c.get("/api/lab/datasets").status_code == 404
    assert c.get("/api/lab/dataset/dev_sample.csv").status_code == 404
    assert c.get("/api/dev/trace").status_code == 404

    # When explicitly enabled by server configuration, lab datasets work & path traversal is blocked!
    monkeypatch.setenv("VAIDH_ENABLE_DEV_INSPECTOR", "true")
    ds = c.get("/api/lab/datasets").json()["datasets"]
    assert any(d["name"] == "dev_sample.csv" for d in ds)
    r_ok = c.get("/api/lab/dataset/dev_sample.csv")
    assert r_ok.status_code == 200 and r_ok.json()["total_rows"] == 1
    assert c.get("/api/lab/dataset/..%2F.env").status_code in {400, 404}
    assert c.get("/api/dev/trace").status_code == 200


def test_custom_matter_lab_runs_gated_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VAIDH_ENABLE_DEV_INSPECTOR", "true")
    c = _setup(tmp_path, monkeypatch)
    lab_dir = tmp_path / "runs" / "C01-single_react-deadbeef"
    s = SQLiteStore(lab_dir / "state.db")
    s.close()
    m = c.post("/api/matters/create", json={"name": "Gate Check Matter", "client_name": "Client X", "lead_lawyer_name": "Counsel"}).json()
    lab_runs = c.get("/api/lab/runs").json()["runs"]
    assert all(not r["run_id"].startswith("ws_") for r in lab_runs)
    assert any(r["run_id"] == lab_dir.name for r in lab_runs)
    assert m["run_id"].startswith("ws_")
