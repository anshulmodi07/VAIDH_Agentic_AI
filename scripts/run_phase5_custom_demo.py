"""Phase 5: End-to-End Generalization Demonstration — Completely Unrelated Custom Legal Matter.

Domain: Software License & Cloud IP Indemnity Dispute (`Vanguard AI vs. Vertex Cloud`)
Zero overlap with the supplied no-dues certificate dispute (Matter A/B)!
Demonstrates ALL 10 required steps against the real shared `vaidh_app/` engine:
1. Create brand-new custom matter & participants (Lead Counsel + External Client Rep).
2. Upload TXT legal documents (agreement v1 + client internal note).
3. Automatic structured fact & memory extraction (zero manual DB seeding!).
4. Autonomous planning & public court-library research (live Groq + BGE-M3).
5. Evidence-grounded answer with exact source citations.
6. Introduce contradictory information (opposing counsel email + amended agreement v2).
7. Automatic memory invalidation & proactive review proposal generation.
8. Approval, atomic execution (`BEGIN IMMEDIATE`), and idempotent duplicate prevention.
9. Persistent memory & recovery after a REAL Python subprocess worker restart (distinct PID!).
10. Cross-matter confidentiality (External Client Rep blocked from internal docs & private memory).
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from vaidh_app.config import RESULTS_DIR
from vaidh_app.web.app import app


def main() -> None:
    t0 = time.monotonic()
    c = TestClient(app)

    # 1. Create new unrelated custom legal matter & participants
    m = c.post("/api/matters/create", json={
        "name": "Vanguard AI Cloud IP Indemnity",
        "description": "Indemnity dispute concerning alleged open-source GPL notice breach and termination date.",
        "client_name": "Vanguard AI Pvt. Ltd.",
        "opposing_party": "Vertex Cloud Systems",
        "lead_lawyer_name": "Dr. Meenakshi Rao",
        "tags": ["IP", "SaaS", "indemnity"],
    }).json()
    ws_rid, lead_id, matter_id = m["run_id"], m["lead_actor_id"], m["matter_id"]

    p_ext = c.post("/api/matters/participants", json={
        "run_id": ws_rid, "requester_actor_id": lead_id,
        "actor_id": "rohan_client", "name": "Rohan (Client CTO)", "role": "External Client Rep",
        "allowed_visibility": ["matter_shared"], "may_approve": False, "may_execute": False,
    }).json()

    # 2 & 3. Upload documents (TXT base64) -> automatic structured fact & memory extraction!
    d1_txt = (
        "CLOUD LICENSE & INDEMNITY AGREEMENT v1 (Vanguard AI / Vertex Cloud).\n"
        "Clause 12: Vendor indemnifies client up to USD 250,000 for third-party IP infringement claims.\n"
        "Notice of termination date: 2027-06-15.\n"
        "Subject to limitation period and good faith notice within 30 days under Section 73.\n"
    ).encode("utf-8")
    u1 = c.post("/api/workspace/upload", json={
        "run_id": ws_rid, "actor_id": lead_id, "filename": "cloud_agreement_v1.txt",
        "content_base64": base64.b64encode(d1_txt).decode(),
        "document_id": "cloud-agreement", "version": "v1", "kind": "document", "visibility": "matter_shared",
    }).json()

    d_int = (
        "INTERNAL STRATEGY NOTE: Do not concede indemnity cap until legal team verifies Clause 12 carve-outs. "
        "Internal reserve ceiling USD 90,000."
    ).encode("utf-8")
    u_int = c.post("/api/workspace/upload", json={
        "run_id": ws_rid, "actor_id": lead_id, "filename": "internal_strategy.txt",
        "content_base64": base64.b64encode(d_int).decode(),
        "document_id": "internal-ip-note", "version": "v1", "kind": "document", "visibility": "lawyer_private",
    }).json()

    # 4 & 5. Autonomous planning + public court-library research -> evidence-grounded answer!
    ask1 = c.post("/api/workspace/ask", json={
        "run_id": ws_rid, "actor_id": lead_id,
        "message": "Summarize the indemnity cap, termination date, and any Section 73/contractual exceptions relevant to this IP indemnity dispute.",
        "task_kind": "brief", "orchestration_mode": "adaptive_dag_parallel", "include_public_research": True,
    }).json()

    # 6 & 7. Introduce contradictory email (NO supersedes!) + amended agreement v2 (WITH supersedes!)
    alt_mail = b"Opposing counsel email asserts termination date: 2027-05-01 and disputes the indemnity obligation."
    u_con = c.post("/api/workspace/upload", json={
        "run_id": ws_rid, "actor_id": lead_id, "filename": "opposing_email.txt",
        "content_base64": base64.b64encode(alt_mail).decode(),
        "document_id": "vertex-email", "version": "v1", "kind": "client_email", "visibility": "team_internal",
    }).json()

    v2_txt = (
        "CLOUD LICENSE & INDEMNITY AGREEMENT v2 (AMENDED).\n"
        "Clause 12: Vendor indemnifies client up to USD 250,000 for third-party IP infringement claims.\n"
        "Notice of termination date: 2027-07-30 (supersedes prior termination date).\n"
    ).encode("utf-8")
    u_v2 = c.post("/api/workspace/upload", json={
        "run_id": ws_rid, "actor_id": lead_id, "filename": "cloud_agreement_v2.txt",
        "content_base64": base64.b64encode(v2_txt).decode(),
        "document_id": "cloud-agreement", "version": "v2", "supersedes": "v1", "kind": "document", "visibility": "matter_shared",
    }).json()

    # 8. Approve, execute & test idempotent duplicate prevention!
    prop_id = u_v2["persisted_proposals"][0]["proposal_id"]
    ap_res = c.post("/api/workspace/proposal/decide", json={"run_id": ws_rid, "actor_id": lead_id, "proposal_id": prop_id, "decision": "approve"}).json()
    ex1 = c.post("/api/workspace/proposal/decide", json={"run_id": ws_rid, "actor_id": lead_id, "proposal_id": prop_id, "decision": "execute"}).json()
    ex2 = c.post("/api/workspace/proposal/decide", json={"run_id": ws_rid, "actor_id": lead_id, "proposal_id": prop_id, "decision": "execute"}).json()

    # 9. Persistent memory & recovery after a REAL subprocess worker restart (distinct PID!)
    db_path = ROOT / "runs" / ws_rid / "state.db"
    actor_lead = c.get(f"/api/state?actor_id={lead_id}&run_id={ws_rid}").json()["actor"]
    wp = subprocess.run(
        [sys.executable, "-m", "vaidh_app.worker", "--db", str(db_path), "--cmd", "read_memories", "--payload", json.dumps({"actor": actor_lead})],
        capture_output=True, text=True, check=True,
    )
    w_out = json.loads(wp.stdout)

    # 10. Cross-matter / visibility confidentiality check (External Client Rep!)
    st_ext = c.get(f"/api/state?actor_id=rohan_client&run_id={ws_rid}").json()
    ext_priv_cit = c.get(f"/api/citation?document_id=internal-ip-note&source_version=v1&actor_id=rohan_client&run_id={ws_rid}").status_code
    ext_write_attempt = c.post("/api/workspace/add_document", json={
        "run_id": ws_rid, "actor_id": "rohan_client", "document_id": "denied-doc", "version": "v1", "text": "denied",
    }).status_code
    ext_hist = c.get(f"/api/workspace/history?actor_id=rohan_client&run_id={ws_rid}").json()["messages"]

    # Document version diff
    diff_res = c.get(f"/api/document/history?document_id=cloud-agreement&actor_id={lead_id}&run_id={ws_rid}").json()

    report = {
        "stage": "dev_custom_matter_demo",
        "elapsed_seconds": round(time.monotonic() - t0, 3),
        "matter": m,
        "external_participant": p_ext,
        "step2_3_upload_v1_extraction": u1["extraction"],
        "step2_private_doc_added": u_int["added"]["document_id"],
        "step4_5_live_answer": {
            "msg_id": ask1.get("msg_id"),
            "outcome": ask1["answer"]["outcome"],
            "summary": ask1["answer"]["summary"],
            "citations": ask1["answer"]["citations"],
            "usage": ask1["answer"]["usage"],
            "execution_steps_count": len(ask1["answer"]["execution_steps"]),
        },
        "step6_semantic_contradiction": u_con["extraction"]["contradictions"],
        "step7_v2_invalidation": u_v2["info"]["invalidation"],
        "step7_v2_extraction": u_v2["extraction"]["written_keys"],
        "step7_v2_proposals": len(u_v2["persisted_proposals"]),
        "step8_approval": ap_res["status"],
        "step8_exec_1": ex1["receipt"]["status"],
        "step8_exec_2_idempotent": ex2["receipt"]["status"],
        "step9_restart_parent_pid": os.getpid(),
        "step9_restart_worker_pid": w_out["pid"],
        "step9_distinct_pid": w_out["pid"] != os.getpid(),
        "step9_persisted_memory_keys": [mm["key"] for mm in w_out["memories"]],
        "step10_ext_visible_docs": [d["document_id"] for d in st_ext["documents"]],
        "step10_ext_private_citation_status": ext_priv_cit,
        "step10_ext_write_status": ext_write_attempt,
        "step10_ext_sees_lead_chat": len(ext_hist),
        "version_diff_present": bool(diff_res["versions"][-1]["diff_from_previous"]),
    }
    out_p = RESULTS_DIR / "phase5_custom_matter_demo.json"
    out_p.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print("PHASE 5 DEMO SAVED:", out_p)
    print(json.dumps({
        "matter_id": matter_id,
        "v1_extracted": len(u1["extraction"]["facts"]),
        "contradictions_found": len(u_con["extraction"]["contradictions"]),
        "v2_invalidated_nodes": u_v2["info"]["invalidation"]["affected_count"],
        "v2_proposals": len(u_v2["persisted_proposals"]),
        "exec1": ex1["receipt"]["status"],
        "exec2": ex2["receipt"]["status"],
        "distinct_pid": w_out["pid"] != os.getpid(),
        "ext_priv_cit": ext_priv_cit,
        "ext_write": ext_write_attempt,
        "ext_sees_lead_chat": len(ext_hist),
        "live_usage": ask1["answer"]["usage"],
    }, indent=2))


if __name__ == "__main__":
    main()
