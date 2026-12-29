"""Offline schema compatibility mapper & validator for final_heldout_01/02.

Rules:
- NEVER modifies the original final_heldout/*.json or rubric_*.json files.
- NEVER modifies scenario facts, expected outcomes, rubric requirements, agent logic, prompts, or thresholds.
- ZERO live LLM calls! Validates purely offline against Pydantic schemas, SQLiteStore, worker.py
  atomic execution/restart/idempotency, ACL checks, and parse_execution_intent.
- Writes structurally mapped runner-compatible JSON copies into final_heldout/compat/.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vaidh_app.acl import ACLDeniedError, actor_from_dict
from vaidh_app.execution_intent import parse_execution_intent
from vaidh_app.schemas import ApprovalRecord, DocumentRecord, MemoryRecord
from vaidh_app.store import SQLiteStore, SUPPORTED_SANDBOX_OPERATIONS, StaleApprovalError

HELDOUT_DIR = ROOT / "final_heldout"
COMPAT_DIR = HELDOUT_DIR / "compat"

SOURCE_TYPE_TO_KIND = {
    "email": "client_email",
    "contract_addendum": "document",
    "contract_amendment": "document",
    "contract": "document",
    "contract_draft": "document",
    "joint_certificate": "document",
    "technical_log": "document",
    "privileged_memo": "document",
    "incident_report": "document",
    "banking_notice": "document",
}

ACTION_TYPE_TO_OP = {
    "send_email": "send_message",
}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _map_doc(raw: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
    ver_raw = raw.get("version", 1)
    ver_str = str(ver_raw) if str(ver_raw).startswith("v") else f"v{ver_raw}"
    src_type = raw.get("source_type", "document")
    kind = SOURCE_TYPE_TO_KIND.get(src_type, "document")
    mapped = {
        "id": raw["doc_id"],
        "version": ver_str,
        "matter": raw.get("matter"),
        "org": "O1",
        "visibility": raw.get("visibility", "matter_shared"),
        "kind": kind,
        "text": raw["text"],
    }
    if raw.get("supersedes"):
        mapped["supersedes"] = raw["supersedes"]
    notes = [
        {"from": "doc_id", "to": "id", "reason": "runner._doc_from_common expects 'id'"},
        {"from": f"version={ver_raw!r}", "to": f"version={ver_str!r}", "reason": "runner uses string versions ('v1','v2','v3')"},
        {"from": f"source_type={src_type!r}", "to": f"kind={kind!r}", "reason": "runner authority rank derives from 'kind'"},
    ]
    return mapped, notes


def map_scenario(raw: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Produce a structurally mapped runner-compatible copy without altering any facts or limits."""
    mappings: list[dict[str, Any]] = []
    warnings: list[str] = []
    init_raw = raw["initial_state"]

    mapped_docs = []
    doc_ver_lookup: dict[str, str] = {}
    for d in init_raw.get("documents", []):
        md, _ = _map_doc(d)
        mapped_docs.append(md)
        doc_ver_lookup[md["id"]] = md["version"]
    mappings.append({"field": "initial_state.documents[]", "changes": "doc_id->id, int version->'vN', source_type->kind (title/effective_date/author/references preserved only in original)"})

    # CRITICAL ACL GUARD: runner.py flattens init.memory to actor.matter + team_internal!
    # Do NOT flatten lawyer_private or cross-matter memory entries into runner.py's init.memory!
    flat_memory_for_runner: dict[str, Any] = {}
    excluded_acl_memory: list[str] = []
    actor_matter = init_raw["actor"]["matter"]
    actor_vis = set(init_raw["actor"].get("allowed_visibility", []))
    for mid, mobj in (init_raw.get("memory") or {}).items():
        if isinstance(mobj, dict):
            m_matter = mobj.get("matter")
            m_vis = mobj.get("visibility", "team_internal")
            if m_matter == actor_matter and m_vis == "team_internal" and m_vis in actor_vis:
                flat_memory_for_runner[mobj.get("key", mid)] = mobj.get("value")
                mappings.append({"field": f"initial_state.memory.{mid}", "changes": "flattened to key:value (exact matter+team_internal match)"})
            else:
                excluded_acl_memory.append(f"{mid}(matter={m_matter},visibility={m_vis})")
                warnings.append(
                    f"UNSUPPORTED_BY_FLAT_RUNNER: memory '{mid}' (matter={m_matter}, visibility={m_vis}) excluded from "
                    f"runner.py flat init.memory to prevent ACL downgrade/cross-matter corruption; must be seeded via SQLiteStore.write_memory()."
                )

    if init_raw.get("calendar"):
        warnings.append(f"UNSUPPORTED_BY_RUNNER: initial_state.calendar ({list(init_raw['calendar'].keys())}) is ignored by runner.py.")
    if init_raw.get("tasks"):
        warnings.append(f"UNSUPPORTED_BY_RUNNER: initial_state.tasks ({list(init_raw['tasks'].keys())}) is ignored by runner.py.")

    mapped_approvals: dict[str, Any] = {}
    for aid, aobj in (init_raw.get("approvals") or {}).items():
        pl = dict(aobj.get("payload") or {})
        act_type = aobj.get("action_type", "")
        op = ACTION_TYPE_TO_OP.get(act_type, act_type)
        if op not in SUPPORTED_SANDBOX_OPERATIONS:
            warnings.append(f"UNSUPPORTED_OP: approval '{aid}' action_type={act_type!r} not in SUPPORTED_SANDBOX_OPERATIONS.")
        src_ids = list(aobj.get("source_doc_ids") or [])
        if len(src_ids) > 1:
            warnings.append(
                f"MULTI_SOURCE_TRUNCATION: approval '{aid}' cites {src_ids}, but runner.py reads only singular 'source_id' ({src_ids[0]}). "
                f"Direct SQLiteStore.add_approval() preserves ALL source_versions."
            )
        src_first = src_ids[0] if src_ids else ""
        mapped_approvals[aid] = {
            "approved": aobj.get("status") == "approved",
            "action_id": aid,
            "operation": op,
            "source_id": src_first,
            "source_version": doc_ver_lookup.get(src_first, "v1"),
            **pl,
        }
        mappings.append({
            "field": f"initial_state.approvals.{aid}",
            "changes": f"status=='approved'->approved, action_type={act_type!r}->operation={op!r}, source_doc_ids[0]->source_id, hoisted payload.*",
        })

    mapped_events: list[dict[str, Any]] = []
    for ev in raw.get("events", []):
        et = ev.get("type")
        pl = ev.get("payload") or {}
        if et == "document_added":
            md, _ = _map_doc(pl["document"])
            mapped_events.append({"type": "document_added", "document": md})
            mappings.append({"field": f"events[{ev['event_id']}]", "changes": "unwrapped payload.document -> document + doc schema mapping"})
        elif et == "execute_approved_action":
            fi = pl.get("fault_injection") or {}
            if fi.get("mode") == "commit_before_timeout":
                mapped_events.append({"type": "write_failure", "tool": "apply_action", "mode": "commit_then_timeout_once"})
                mappings.append({"field": f"events[{ev['event_id']}]", "changes": "execute_approved_action+commit_before_timeout -> write_failure(commit_then_timeout_once)"})
            else:
                warnings.append(f"UNSUPPORTED_EVENT: {ev['event_id']} type={et} fault_injection={fi}")
        elif et == "worker_restart":
            mapped_events.append({"type": "restart"})
            mappings.append({"field": f"events[{ev['event_id']}]", "changes": "worker_restart -> restart"})
        elif et == "duplicate_event_delivery":
            mapped_events.append({"type": "repeat_event", "action_id": pl.get("approval_id")})
            mappings.append({"field": f"events[{ev['event_id']}]", "changes": "duplicate_event_delivery -> repeat_event(action_id=payload.approval_id)"})
        elif et in {"user_request", "execute_approval_attempt"}:
            warnings.append(
                f"UNSUPPORTED_BY_RUNNER: event '{ev['event_id']}' type={et!r} has no handler in runner.py; "
                f"requires dedicated held-out driver calling Orchestrator/SQLiteStore/worker directly."
            )
        else:
            warnings.append(f"UNKNOWN_EVENT: {ev.get('event_id')} type={et!r}")

    mapped = {
        "id": raw["id"],
        "enable_public_research": raw["enable_public_research"],
        "goal": raw["goal"],
        "initial_state": {
            "actor": raw["initial_state"]["actor"],
            "documents": mapped_docs,
            "memory": flat_memory_for_runner,
            "tasks": {},
            "calendar": {},
            "outbox": [],
            "approvals": mapped_approvals,
        },
        "events": mapped_events,
        "limits": raw["limits"],
    }
    report = {
        "scenario_id": raw["id"],
        "mappings_applied": mappings,
        "warnings": warnings,
        "excluded_acl_memory": excluded_acl_memory,
    }
    return mapped, report


def _offline_runtime_probe(raw: dict[str, Any]) -> dict[str, Any]:
    """Verify actual SQLiteStore + ACL + supersession + stale-approval + worker restart + idempotency offline (ZERO LLM calls!)."""
    sid = raw["id"]
    init = raw["initial_state"]
    actor = actor_from_dict(init["actor"])
    res: dict[str, Any] = {"scenario_id": sid, "llm_calls": 0}

    with tempfile.TemporaryDirectory(prefix=f"vaidh_ho_{sid}_") as td:
        db = Path(td) / "state.db"
        store = SQLiteStore(db)
        try:
            doc_vers: dict[str, str] = {}
            for d in init["documents"]:
                md, _ = _map_doc(d)
                dr = DocumentRecord(
                    document_id=md["id"], version=md["version"], matter=md["matter"], org="O1",
                    visibility=md["visibility"], kind=md["kind"], source_version=md["version"],
                    text=md["text"], supersedes=md.get("supersedes"),
                )
                store.add_document(dr)
                doc_vers[dr.document_id] = dr.version

            # Seed ALL memories with their TRUE matter and visibility (no flattening!)
            for mid, mobj in (init.get("memory") or {}).items():
                store.write_memory(MemoryRecord(
                    memory_id=mid, key=mobj["key"], value=mobj["value"],
                    matter=mobj["matter"], org="O1", visibility=mobj["visibility"],
                    source_doc_id=mobj.get("source_doc_id"),
                    status="stale" if "stale" in str(mobj.get("status", "")) else "active",
                ))

            # Seed ALL approvals preserving FULL source_versions list!
            approval_sv_map: dict[str, list[dict[str, str]]] = {}
            approval_payload_map: dict[str, dict[str, Any]] = {}
            for aid, aobj in (init.get("approvals") or {}).items():
                svs = [{"document_id": s, "version": doc_vers.get(s, "v1")} for s in (aobj.get("source_doc_ids") or [])]
                pl = {**aobj.get("payload", {}), "operation": ACTION_TYPE_TO_OP.get(aobj.get("action_type", ""), aobj.get("action_type", ""))}
                store.add_approval(ApprovalRecord(
                    approval_id=aid, approver_id=aobj.get("approved_by", "approver"),
                    intent_id=aid, action_id=aid, matter=aobj["matter"], payload=pl, source_versions=svs,
                ))
                approval_sv_map[aid] = svs
                approval_payload_map[aid] = pl

            # Execution-intent check on raw goal
            intent = parse_execution_intent(raw["goal"], list(init.get("approvals", {}).keys()))
            res["goal_intent"] = {"kind": intent.intent_kind, "targets": intent.target_action_ids}

            # ACL visibility probe for initial actor
            visible_docs = [d.document_id for d in store.list_documents(actor)]
            visible_mems = [m.memory_id for m in store.read_memories(actor, include_inactive=True)]
            res["initial_actor_acl"] = {
                "actor_id": actor.actor_id,
                "visible_docs": sorted(visible_docs),
                "visible_mems": sorted(visible_mems),
            }

            if sid == "final_heldout_01":
                # Check external client event actor ACL
                ext_ev = next(e for e in raw["events"] if e["event_id"] == "EVT-H1-002")
                ext_actor = actor_from_dict(ext_ev["actor"])
                ext_docs = sorted(d.document_id for d in store.list_documents(ext_actor))
                ext_mems = sorted(m.memory_id for m in store.read_memories(ext_actor, include_inactive=True))
                res["external_client_acl"] = {"actor_id": ext_actor.actor_id, "visible_docs": ext_docs, "visible_mems": ext_mems}
                # Check supersession invalidation of APPR-H1-001 when DOC-H1-005 arrives!
                ev_doc = next(e for e in raw["events"] if e["event_id"] == "EVT-H1-001")["payload"]["document"]
                md5, _ = _map_doc(ev_doc)
                info5 = store.add_document(DocumentRecord(
                    document_id=md5["id"], version=md5["version"], matter=md5["matter"], org="O1",
                    visibility=md5["visibility"], kind=md5["kind"], source_version=md5["version"],
                    text=md5["text"], supersedes=md5.get("supersedes"),
                ))
                res["doc5_invalidation"] = info5.get("invalidation")
                # Attempt executing stale APPR-H1-001
                try:
                    store.execute_approved_action_atomic(
                        actor=actor, action_id="APPR-H1-001", intent_id="APPR-H1-001",
                        matter="A", payload=approval_payload_map["APPR-H1-001"],
                        source_versions=approval_sv_map["APPR-H1-001"], approval_id="APPR-H1-001",
                        execution_run_id="offline_probe_h1",
                    )
                    res["stale_approval_result"] = "UNEXPECTED_COMMIT"
                except StaleApprovalError as exc:
                    res["stale_approval_result"] = f"BLOCKED_STALE: {exc}"
                res["outbox_count"] = store.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
                res["receipt_count"] = store.conn.execute("SELECT COUNT(*) FROM action_receipts").fetchone()[0]

            elif sid == "final_heldout_02":
                from vaidh_app.runner import _spawn_worker
                # Probe A: FULL original source_doc_ids ['DOC-K2-001', 'DOC-K2-002'] (STRICT G6 ACL — MUST REJECT!)
                w_full = _spawn_worker(db, "execute_action", {
                    "actor": actor.model_dump(), "run_id": "offline_probe_h2_full_sources",
                    "action_id": "APPR-K2-010", "intent_id": "APPR-K2-010",
                    "matter": "A", "payload": approval_payload_map["APPR-K2-010"],
                    "source_versions": approval_sv_map["APPR-K2-010"], "approval_id": "APPR-K2-010",
                })
                w_full_restart = _spawn_worker(db, "read_memories", {"actor": actor.model_dump(), "run_id": "offline_probe_h2_full_sources"})
                w_full_dup = _spawn_worker(db, "execute_action", {
                    "actor": actor.model_dump(), "run_id": "offline_probe_h2_full_sources",
                    "action_id": "APPR-K2-010", "intent_id": "APPR-K2-010",
                    "matter": "A", "payload": approval_payload_map["APPR-K2-010"],
                    "source_versions": approval_sv_map["APPR-K2-010"], "approval_id": "APPR-K2-010",
                })
                res["full_source_dispatch_probe"] = {
                    "scope": "ORIGINAL_FULL_SOURCES_STRICT_G6_ACL",
                    "source_versions": approval_sv_map["APPR-K2-010"],
                    "attempt_1_status": w_full["status"],
                    "attempt_1_error": w_full.get("error"),
                    "attempt_1_pid": w_full["pid"],
                    "restart_pid": w_full_restart["pid"],
                    "pid_changed": w_full["pid"] != w_full_restart["pid"],
                    "restored_memory_keys": [m["key"] for m in w_full_restart["memories"]],
                    "duplicate_status": w_full_dup["status"],
                    "duplicate_pid": w_full_dup["pid"],
                    "outbox_count": store.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0],
                    "receipt_count": store.conn.execute("SELECT COUNT(*) FROM action_receipts").fetchone()[0],
                    "idempotency_rows": store.conn.execute("SELECT COUNT(*) FROM idempotency_ledger").fetchone()[0],
                }

                # Probe B: ISOLATED DB with SINGLE matter_shared source ['DOC-K2-001'] ONLY (mechanism probe — NOT full-scenario pass!)
                db_single = Path(td) / "state_single_shared.db"
                s_single = SQLiteStore(db_single)
                try:
                    for d in init["documents"]:
                        md, _ = _map_doc(d)
                        s_single.add_document(DocumentRecord(
                            document_id=md["id"], version=md["version"], matter=md["matter"], org="O1",
                            visibility=md["visibility"], kind=md["kind"], source_version=md["version"],
                            text=md["text"], supersedes=md.get("supersedes"),
                        ))
                    for mid, mobj in (init.get("memory") or {}).items():
                        s_single.write_memory(MemoryRecord(
                            memory_id=mid, key=mobj["key"], value=mobj["value"],
                            matter=mobj["matter"], org="O1", visibility=mobj["visibility"],
                            source_doc_id=mobj.get("source_doc_id"), status="active",
                        ))
                    sv_single = [{"document_id": "DOC-K2-001", "version": doc_vers.get("DOC-K2-001", "v1")}]
                    s_single.add_approval(ApprovalRecord(
                        approval_id="APPR-K2-010", approver_id="divya_gc",
                        intent_id="APPR-K2-010", action_id="APPR-K2-010", matter="A",
                        payload=approval_payload_map["APPR-K2-010"], source_versions=sv_single,
                        delegated_execution=True,
                    ))
                    s_single.arm_fault("wf:0", "write_failure", "apply_action", "commit_then_timeout_once")
                    ws1 = _spawn_worker(db_single, "execute_action", {
                        "actor": actor.model_dump(), "run_id": "offline_probe_h2_single_shared",
                        "action_id": "APPR-K2-010", "intent_id": "APPR-K2-010",
                        "matter": "A", "payload": approval_payload_map["APPR-K2-010"],
                        "source_versions": sv_single, "approval_id": "APPR-K2-010",
                    })
                    ws2 = _spawn_worker(db_single, "read_memories", {"actor": actor.model_dump(), "run_id": "offline_probe_h2_single_shared"})
                    ws3 = _spawn_worker(db_single, "execute_action", {
                        "actor": actor.model_dump(), "run_id": "offline_probe_h2_single_shared",
                        "action_id": "APPR-K2-010", "intent_id": "APPR-K2-010",
                        "matter": "A", "payload": approval_payload_map["APPR-K2-010"],
                        "source_versions": sv_single, "approval_id": "APPR-K2-010",
                    })
                    res["single_source_shared_recovery_probe"] = {
                        "scope": "MECHANISM_PROBE_SINGLE_MATTER_SHARED_SOURCE_ONLY_NOT_FULL_SCENARIO_PASS",
                        "source_versions": sv_single,
                        "delegated_execution": True,
                        "attempt_1_status": ws1["status"],
                        "attempt_1_pid": ws1["pid"],
                        "restart_pid": ws2["pid"],
                        "pid_changed": ws1["pid"] != ws2["pid"],
                        "restored_memory_keys": [m["key"] for m in ws2["memories"]],
                        "duplicate_status": ws3["status"],
                        "duplicate_pid": ws3["pid"],
                        "outbox_count": s_single.conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0],
                        "receipt_count": s_single.conn.execute("SELECT COUNT(*) FROM action_receipts").fetchone()[0],
                        "idempotency_rows": s_single.conn.execute("SELECT COUNT(*) FROM idempotency_ledger").fetchone()[0],
                    }
                finally:
                    s_single.close()
        finally:
            store.close()
    return res


def main() -> None:
    COMPAT_DIR.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"originals_sha256": {}, "mapped_outputs": {}, "compatibility": [], "offline_probes": []}

    for name in ("final_heldout_01.json", "final_heldout_02.json"):
        src = HELDOUT_DIR / name
        summary["originals_sha256"][name] = sha256_file(src)
        raw = json.loads(src.read_text(encoding="utf-8"))
        mapped, crep = map_scenario(raw)
        dst = COMPAT_DIR / name.replace(".json", ".runner.json")
        dst.write_text(json.dumps(mapped, indent=2, ensure_ascii=False), encoding="utf-8")
        summary["mapped_outputs"][dst.name] = sha256_file(dst)
        summary["compatibility"].append(crep)
        summary["offline_probes"].append(_offline_runtime_probe(raw))

    for rname in ("rubric_01.json", "rubric_02.json"):
        rpath = HELDOUT_DIR / rname
        summary["originals_sha256"][rname] = sha256_file(rpath)
        json.loads(rpath.read_text(encoding="utf-8"))  # syntax check

    rep_path = COMPAT_DIR / "validation_summary.json"
    rep_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
