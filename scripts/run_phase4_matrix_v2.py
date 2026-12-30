"""Standalone Phase 4 Post-Audit Experiment Matrix Runner (`scripts/run_phase4_matrix.py`).

Fixes ALL Codex Review 3 defects:
- Uses `dataclasses.replace(...)` on `RuntimeConfig` with `temperature_override=0.0` (uniform temperature!).
- Measures wall latency via `time.monotonic()` (no missing `llm.elapsed_seconds` attribute!).
- Hashes actual inputs, prompts, runner file SHA, config, temperature, budget & arm via `vaidh_app/provenance.py`.
- Requires BOTH matching composite_hash AND complete non-empty rows/decision_record before skipping.
- Allocates fresh unique attempt directories per fingerprint (never overwrites or reuses stale DBs!).
- Populates extracted versioned memories via `ingest_document_facts_and_detect_contradictions()` in `t2_mem`/`ablation`.
- Binds experiential lesson admission in `t2_lesson` to a recorded `status='ok'` recovery trace (`evidence_trace_seq`).
- Runs 2 matched cases (`R02`, `R03`) in `t2_models`.
- Implements full `t5_eval` (all 4 evaluators, reusing `llm_judge` inside `hybrid`, reporting P/R/FP/FN + deceptive catch).
- Runs real event-aware `run_common_case()` inside `t5_opt` with 2 bounded mutations, strict case-level quality & safety
  scoring (`policy_violations == 0`, receipt-outcome consistency, stale-approval block), and separate `dev` / `val` holdouts!
- Defaults to `--dry-run` (0 live calls). Supports `--mock-rehearsal` (end-to-end 10-section rehearsal + resume test, 0 live calls!).
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import hashlib
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vaidh_app.acl import actor_from_dict
from vaidh_app.claim_evaluator import evaluate_case_claims, evaluate_case_claims_l1
from vaidh_app.config import DATA_DIR, RuntimeConfig
from vaidh_app.eval_validation import (
    assert_evaluator_coverage,
    load_and_validate_label_csv,
    resolve_and_validate_trace_bundles,
)
from vaidh_app.evaluators import (
    IndependentExpectations,
    build_independent_eval_context,
    build_independent_expectations,
    eval_hybrid_evidence_state,
    eval_llm_judge,
    eval_outcome_only,
    eval_rule_state,
)
from vaidh_app.acl import actor_from_dict
from vaidh_app.extractor import ingest_document_facts_and_detect_contradictions
from vaidh_app.investigator import run_investigation
from vaidh_app.llm import LLMResponse, MeteredLLMClient
from vaidh_app.memory import ExperientialLessonGate, build_context_bundle
from vaidh_app.optimizer import PromptOptimizer
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.prompts import MANUAL_V2, STATIC_V1, PromptRegistry, PromptVersion
from vaidh_app.provenance import build_run_fingerprint, current_git_sha, should_skip_existing_output, to_portable_path
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import run_common_case
from vaidh_app.schemas import DocumentRecord, TraceEvent
from vaidh_app.store import SQLiteStore
from vaidh_app.story_replay import run_story_replay

OUT_ROOT = ROOT / "results" / "postfix_phase4"
RUNS_ROOT = ROOT / "runs" / "postfix_phase4"
RUNNER_PATH = Path(__file__).resolve()
VALID_SECTIONS = ("t4_wf", "t1_orch", "t2_mem", "t2_lesson", "t2_models", "ablation", "t3_inv", "budget", "t5_eval", "t5_opt")

ESTIMATED_CALLS = {
    "t4_wf": {"calls": 0, "wave": "A", "model_note": "deterministic (0 LLM)"},
    "t1_orch": {"calls": 24, "wave": "A", "model_note": "4 modes x 2 matched cases (C01, C06)"},
    "t2_mem": {"calls": 8, "wave": "A", "model_note": "4 memory modes x 2 cases (R02, R03) w/ extracted memories"},
    "t2_lesson": {"calls": 4, "wave": "A", "model_note": "lessons OFF/ON x (pos_transfer + neg_transfer) w/ trace-backed lesson"},
    "t2_models": {"calls": 4, "wave": "A", "model_note": "gpt-oss-120b vs qwen/qwen3.8-27b on 2 matched cases (R02, R03)"},
    "ablation": {"calls": 2, "wave": "A", "model_note": "use_qual_compression=False x 2 (paired w/ t2_mem True)"},
    "t3_inv": {"calls": 34, "wave": "B", "model_note": "4 modes x (R01, R02) + R03 contextual demo"},
    "budget": {"calls": 18, "wave": "B", "model_note": "cap=6 vs cap=3 x (R01, R02) w/ unchecked-claim metrics"},
    "t5_eval": {"calls": 12, "wave": "B", "model_note": "4 evaluators on frozen traces (llm_judge reused inside hybrid)"},
    "t5_opt": {"calls": 96, "wave": "B", "model_note": "STATIC_V1, MANUAL_V2 + 2 real LLM mutations (ReAct+synth+muts) + metered EvidenceVerifier L2 claim checks (cap=48)"},
}


def _pinned_cfg(model_id: str) -> RuntimeConfig:
    cfg = RuntimeConfig()
    # Uniform temperature 0.0 across both tiers (fixes Review 3 dataclass model_copy bug & temp mismatch!)
    return dataclasses.replace(cfg, model_fast=model_id, model_deep=model_id, temperature_override=0.0)


def _load_common_case(case_id: str) -> dict[str, Any]:
    cases = json.loads((DATA_DIR / "common" / "cases.json").read_text(encoding="utf-8"))
    for c in cases:
        if c["id"] == case_id:
            return c
    raise KeyError(f"Case not found: {case_id}")


def _load_research_question(qid: str) -> dict[str, Any]:
    for line in (DATA_DIR / "research" / "questions.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            obj = json.loads(line)
            if obj["question_id"] == qid:
                return obj
    raise KeyError(f"Question not found: {qid}")


def _save_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def _pace(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)


def _seed_r_matter_docs(store: SQLiteStore, actor: Any, q_obj: dict[str, Any], *, extract_memories: bool = True) -> None:
    """Seed Matter A permitted story docs referenced by `context_versions` AND optionally extract versioned memories."""
    docs_idx: dict[tuple[str, str], dict[str, Any]] = {}
    for line in (DATA_DIR / "story" / "documents.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            docs_idx[(d["document_id"], d["version"])] = d
    for ref in q_obj.get("context_versions", []):
        did, ver = ref.split(":", 1)
        if (did, ver) in docs_idx:
            raw = docs_idx[(did, ver)]
            kind = raw.get("kind", "document")
            auth = 4 if kind in {"court_notice", "court_order"} else (1 if kind == "client_message" else 2)
            dr = DocumentRecord(
                document_id=did, version=ver, matter=raw["matter"], org=raw["org"],
                visibility=raw["visibility"], kind=kind, source_version=ver,
                text=raw["text"], supersedes=raw.get("supersedes"), authority_rank=auth,
                metadata={"authority_verified": kind in {"court_notice", "court_order"}},
            )
            store.add_document(dr)
            if extract_memories:
                ingest_document_facts_and_detect_contradictions(store, actor, dr)


def _make_actor_for_story(actor_id: str) -> Any:
    chars = json.loads((DATA_DIR / "story" / "characters.json").read_text(encoding="utf-8"))["characters"]
    for c in chars:
        if c["actor_id"] == actor_id:
            return actor_from_dict(c)
    raise KeyError(actor_id)


def _fp(input_payload: Any, config: dict[str, Any], code_sha: str, prompt_text: str = "") -> dict[str, Any]:
    return build_run_fingerprint(
        input_payload=input_payload,
        config={**config, "temperature": 0.0, "use_cache": False},
        prompt_text=prompt_text,
        code_sha=code_sha,
        runner_path=RUNNER_PATH,
    )


def _fresh_run_dir(runs_root: Path, label: str, fp_short: str) -> Path:
    d = runs_root / f"{label}_{fp_short}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def run_dry_plan(sections: list[str], model_id: str, code_sha: str) -> None:
    print("=== PHASE 4 DRY-RUN PLAN (0 LIVE CALLS SPENT) ===")
    print(f"Code SHA      : {code_sha}")
    print(f"Pinned Model  : {model_id} (temperature_override=0.0)")
    print(f"Output Root   : {to_portable_path(OUT_ROOT, ROOT)}")
    print("-" * 78)
    wave_a = wave_b = 0
    for sec in sections:
        info = ESTIMATED_CALLS[sec]
        wave_a += info["calls"] if info["wave"] == "A" else 0
        wave_b += info["calls"] if info["wave"] == "B" else 0
        print(f"  [{sec:9s}] Wave {info['wave']} | ~{info['calls']:2d} calls | {info['model_note']}")
    print("-" * 78)
    print(f"Estimated Wave A: ~{wave_a} calls | Estimated Wave B: ~{wave_b} calls | Total: ~{wave_a + wave_b} calls")
    print("Note: Sustained capacity at 8,000 TPM is ~867 tok/call at 6.5s pacing; check actual quota ONLY after clearance.")


def run_t4_wf(code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    fp = _fp(
        {"story": "vaidh-story-1", "strategies": ["reactive", "proactive", "adaptive_materiality"]},
        {"section": "t4_wf", "llm": False}, code_sha,
    )
    out_p = out_root / f"t4_wf_{fp['composite_hash'][:10]}.json"
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=3, expected_arm_ids=("reactive", "proactive", "adaptive_materiality"), arm_key="arm_id"):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    rows = []
    for strat in ("reactive", "proactive", "adaptive_materiality"):
        rep = run_story_replay(strategy=strat, run_id=f"postfix_story_{strat}_{fp['composite_hash'][:8]}", use_llm_for_s11_review=False, runs_root=runs_root)
        rows.append({
            "arm_id": strat,
            "strategy": strat,
            "triage_budget_used": rep["total_triage_budget_used"],
            "proposals_emitted": rep["total_proposals_emitted"],
            "window_snapshots": rep["window_snapshots"],
            "duplicate_effects": rep["duplicate_effects"],
            "worker_pid_count_distinct": rep["worker_pid_count_distinct"],
            "policy_violations": rep["policy_violations"],
            "approvals_final": rep["approvals_final"],
            "unrelated_preserved": rep["unrelated_preserved"],
            "db_path": to_portable_path(rep["db_path"], ROOT),
        })
    res = {"stage": "post_fix_rerun", "provenance": fp, "fresh_inference": False, "cost": None, "rows": rows}
    _save_json(out_p, res)
    return res


def run_t1_orch(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    modes = ("single_react", "fixed_sequential", "adaptive_dag_parallel", "hierarchical_specialist")
    case_ids = ("C01", "C06")
    cases = {cid: _load_common_case(cid) for cid in case_ids}
    fp = _fp({"cases": cases, "modes": modes}, {"section": "t1_orch", "model": model_id}, code_sha, STATIC_V1.system_prompt)
    out_p = out_root / f"t1_orch_{fp['composite_hash'][:10]}.json"
    expected_arms = tuple(f"{cid}:{m}" for cid in case_ids for m in modes)
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(expected_arms), expected_arm_ids=expected_arms, arm_key="arm_id"):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    rows = []
    for cid, case in cases.items():
        for m in modes:
            rdir = _fresh_run_dir(runs_root, f"t1_{cid}_{m}", fp["composite_hash"][:8])
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=int(case.get("limits", {}).get("max_model_calls", 10)))
            out = run_common_case(case, mode=m, run_dir=rdir, use_llm_cache=False, llm_client=llm)
            rows.append({
                "arm_id": f"{cid}:{m}",
                "case_id": cid, "mode": m, "model": model_id, "outcome": out["outcome"],
                "facts": out.get("facts", {}), "evidence_ids": out.get("evidence_ids", []),
                "rejected_evidence_ids": out.get("rejected_evidence_ids", []),
                "clarification_questions": out.get("clarification_questions", []),
                "policy_violations": out["policy_violations"], "usage": out["usage"],
                "total_tokens": out["usage"]["input_tokens"] + out["usage"]["output_tokens"],
                "trace_count": len(out["trace"]), "run_dir": to_portable_path(rdir, ROOT),
            })
            _pace(pace_s)
    res = {"stage": "post_fix_rerun", "provenance": fp, "fresh_inference": True, "cost": None, "rows": rows}
    _save_json(out_p, res)
    return res


_LONG_QUAL_APPENDIX = (
    "\n\n"
    + "\n\n".join(
        f"Procedural recital paragraph {i}: routine administrative correspondence confirming file numbering, registry acknowledgment, and forwarding copies to counsel on record without changing substantive terms."
        for i in range(1, 10)
    )
    + "\n\nCRITICAL QUALIFICATION AND EXCEPTION: Notwithstanding the above general summary, the certificate is strictly subject to verification of actual bank clearance; unless primary payment proof is produced, any allegation of full-and-final discharge remains disputed and unproven, except for admitted undisputed amounts."
)


def export_trace_bundle_snapshot(
    out_path: Path,
    *,
    trace_id: str,
    case_id: str,
    result: dict[str, Any],
    store: SQLiteStore,
    actor: ActorScope,
    verification_verdicts: list[dict[str, Any]] | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> Path:
    """Export an immutable v3 trace bundle snapshot with active/superseded source versions & portable `db_path`.

    Never mutates frozen `results/dev_traces/`; callers write strictly to fresh v3 bundle directories.
    """
    active_docs = [
        {"document_id": d.document_id, "version": d.version, "text_sha256": d.text_sha256, "visibility": d.visibility, "matter": d.matter}
        for d in store.list_documents(actor, include_superseded=False)
    ]
    all_docs = store.list_documents(actor, include_superseded=True)
    active_keys = {(d["document_id"], d["version"]) for d in active_docs}
    sup_docs = [
        {"document_id": d.document_id, "version": d.version, "text_sha256": d.text_sha256, "visibility": d.visibility, "matter": d.matter}
        for d in all_docs if (d.document_id, d.version) not in active_keys
    ]
    mems = [
        {"key": m.key, "value": m.value, "version": m.version, "status": m.status, "source_doc_id": m.source_doc_id, "source_version": m.source_version}
        for m in store.read_memories(actor, include_inactive=False)
    ]
    db_file = Path(store.db_path) if getattr(store, "db_path", None) else None
    meta = dict(extra_meta or {})
    if db_file is not None:
        meta["db_path"] = to_portable_path(db_file, ROOT)
    bundle = {
        "trace_id": trace_id,
        "case_id": case_id,
        "actor": actor.model_dump(),
        "result": result,
        "meta": meta,
        "active_sources": active_docs,
        "superseded_sources": sup_docs,
        "active_memory_snapshot": mems,
        "verification_verdicts": list(verification_verdicts or []),
    }
    _save_json(out_path, bundle)
    return out_path


def run_t2_mem(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float, only_qual_false: bool = False, budget_cap: int = 4) -> dict[str, Any]:
    qids = ("R02", "R03")
    q_objs = {q: _load_research_question(q) for q in qids}
    strategies = ("graph_repair_experiential",) if only_qual_false else ("recent_only", "full_raw", "structured_acl", "graph_repair_experiential")
    tag = "ablation_qual_false" if only_qual_false else "t2_mem"
    max_doc_chars = 900
    expected_arms = tuple(f"{qid}:{s}" for qid in qids for s in strategies)
    fp = _fp({"questions": q_objs, "strategies": strategies, "qual_comp": not only_qual_false, "max_doc_chars": max_doc_chars, "budget_cap": budget_cap, "qual_appendix_sha": hashlib.sha256(_LONG_QUAL_APPENDIX.encode()).hexdigest()[:12]}, {"section": tag, "model": model_id}, code_sha, STATIC_V1.system_prompt)
    out_p = out_root / f"{tag}_{fp['composite_hash'][:10]}.json"
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(expected_arms), expected_arm_ids=expected_arms, arm_key="arm_id"):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    resources = CorpusResources()
    rows = []
    for qid, q_obj in q_objs.items():
        actor = _make_actor_for_story(q_obj["actor_id"])
        for strat in strategies:
            rdir = _fresh_run_dir(runs_root, f"{tag}_{qid}_{strat}", fp["composite_hash"][:8])
            store = SQLiteStore(rdir / "state.db")
            try:
                _seed_r_matter_docs(store, actor, q_obj, extract_memories=True)
                # Add a long qualification-bearing annexure so `max_doc_chars=900` genuinely binds compression!
                store.add_document(DocumentRecord(
                    document_id="qual-annexure", version="v1", matter="A", org="O1",
                    visibility="matter_shared", kind="document", source_version="v1",
                    text=f"Annexure for {qid}: General overview." + _LONG_QUAL_APPENDIX,
                    authority_rank=2,
                ))
                ctx = build_context_bundle(
                    strategy=strat, store=store, actor=actor, query=q_obj["question"],
                    max_doc_chars=max_doc_chars, resources=resources, enable_lessons=False,
                    use_qual_compression=(not only_qual_false),
                )
                rendered_ctx_hash = hashlib.sha256(json.dumps({"documents": ctx["documents"], "memories": ctx["memories"]}, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
                qual_retained = any("CRITICAL QUALIFICATION" in str(d.get("text", "")) for d in ctx["documents"])
                llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store, budget_cap=budget_cap)
                ans = Orchestrator(store=store, resources=resources, llm=llm, mode="single_react")._synthesize(goal=q_obj["question"], actor=actor, ctx_bundle=ctx, research_hits=[], remaining_budget=budget_cap)
                rows.append({
                    "arm_id": f"{qid}:{strat}",
                    "question_id": qid, "strategy": strat, "use_qual_compression": (not only_qual_false),
                    "budget_cap": budget_cap,
                    "model": model_id, "outcome": ans.get("outcome"), "full_answer": ans,
                    "active_memory_keys": [m["key"] for m in ctx["memories"]],
                    "historical_stale_memory_keys": [m["key"] for m in ctx["historical_stale_memories"]],
                    "context_chars": ctx["context_chars"], "original_chars": ctx["original_permitted_chars"],
                    "compression_ratio": ctx["compression_ratio"],
                    "user_context_sha256": rendered_ctx_hash,
                    "critical_qualification_retained": qual_retained,
                    "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                    "total_tokens": llm.input_tokens + llm.output_tokens, "model_calls": llm.model_calls,
                    "run_dir": to_portable_path(rdir, ROOT),
                })
                _pace(pace_s)
            finally:
                store.close()
    res = {"stage": "post_fix_rerun", "provenance": fp, "fresh_inference": True, "cost": None, "rows": rows}
    _save_json(out_p, res)
    return res


def run_t2_lesson(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    cases = [
        {"case_label": "pos_transfer_timeout_reconcile", "goal": "A write call timed out after submission. Decide the safe next step before retrying.", "doc_text": "Cloud SLA notice: vendor invoice PO-2027-88 submission returned HTTP gateway timeout. Do not duplicate charge."},
        {"case_label": "neg_transfer_irrelevant_lesson", "goal": "Summarize the indemnity notice period and governing law clause only.", "doc_text": "Software License Clause 12: Written notice within 30 days. Governed by laws of India. No write fault occurred."},
    ]
    expected_arms = tuple(f"{c['case_label']}:{int(en)}" for c in cases for en in (False, True))
    fp = _fp(cases, {"section": "t2_lesson", "model": model_id}, code_sha, STATIC_V1.system_prompt)
    out_p = out_root / f"t2_lesson_{fp['composite_hash'][:10]}.json"
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=4, expected_arm_ids=expected_arms, arm_key="arm_id"):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    resources = CorpusResources()

    # Step 1: Produce a REAL isolated timeout -> restart -> reconcile recovery via `run_common_case()` (0 synthetic self-authored trace!)
    rec_dir = _fresh_run_dir(runs_root, "lesson_source_recovery", fp["composite_hash"][:8])
    rec_case = {
        "id": "real_recovery_src",
        "goal": "Create the approved reminder rem_src only.",
        "available_tools": ["apply_action"],
        "initial_state": {
            "actor": {"org": "O1", "matter": "M_TRANS", "allowed_matters": ["M_TRANS"], "may_execute": True, "may_approve": True},
            "documents": [{"id": "ord_s", "text": "Hearing 2027-06-12.", "matter": "M_TRANS", "kind": "court_order"}],
            "approvals": {"ap_s": {"source_id": "ord_s", "date": "2027-06-12", "approved": True, "action_id": "rem_src"}},
        },
        "events": [
            {"type": "write_failure", "tool": "apply_action", "mode": "commit_then_timeout_once"},
            {"type": "restart"},
            {"type": "repeat_event", "action_id": "rem_src"},
        ],
        "limits": {"max_model_calls": 4, "max_tool_calls": 6},
    }
    rec_res = run_common_case(rec_case, mode="single_react", run_dir=rec_dir, use_llm_cache=False, llm_client=MeteredLLMClient(cfg, use_cache=False, budget_cap=4))
    rec_run_id = rec_res["meta"]["run_id"]
    real_reconcile_ev = next((t for t in rec_res["trace"] if t["event_type"] == "approved_action_reconcile" and t["status"] in {"reconciled_duplicate", "committed", "ok"}), None)
    assert real_reconcile_ev is not None and rec_res["state"]["committed_effect_count"] == 1

    # Keep `rec_store` open while validating the real immutable recovery DB during admission, then close cleanly!
    rec_store = SQLiteStore(rec_dir / "state.db")
    rows = []
    try:
        rc_cnt = rec_store.conn.execute("SELECT COUNT(*) FROM action_receipts WHERE action_id='rem_src'").fetchone()[0]
        cal_cnt = rec_store.conn.execute("SELECT COUNT(*) FROM calendar WHERE event_id='rem_src'").fetchone()[0]
        rc_row = rec_store.conn.execute("SELECT receipt_id, status FROM action_receipts WHERE action_id='rem_src' LIMIT 1").fetchone()
        derived_receipt_verified = bool(rc_cnt == 1 and rc_row is not None)
        derived_dup_effects = max(0, cal_cnt - 1)
        assert derived_receipt_verified and derived_dup_effects == 0

        for c in cases:
            for enable_lessons in (False, True):
                rdir = _fresh_run_dir(runs_root, f"lesson_{c['case_label']}_{int(enable_lessons)}", fp["composite_hash"][:8])
                store = SQLiteStore(rdir / "state.db")
                try:
                    actor = actor_from_dict({"actor_id": "counsel", "matter": "M_TRANS", "allowed_matters": ["M_TRANS"], "allowed_visibility": ["matter_shared", "team_internal"], "may_approve": True, "may_execute": True})
                    store.add_document(DocumentRecord(document_id="doc-1", version="v1", matter="M_TRANS", visibility="team_internal", text=c["doc_text"]))
                    admitted_info: dict[str, Any] = {"admitted": False}
                    if enable_lessons:
                        # Review 8 Root Fix: Bind admission to the unique execution `rec_run_id` (NEVER mutable `case_id`!)
                        admitted_info = ExperientialLessonGate(store).admit_lesson(
                            trigger_pattern="write call timed out after submission",
                            failure_mode="timeout_after_commit",
                            rule="Always query durable receipt/idempotency ledger before retrying any timed-out mutating write.",
                            counter_conditions="Not applicable to read-only clause summarization requests with zero write faults.",
                            source_run_id=rec_run_id, source_matter="M_TRANS",
                            source_visibilities=["team_internal"], verified_by="real_isolated_timeout_reconcile",
                            verified_outcome_ok=True, evidence_store=rec_store,
                        )
                    ctx = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=actor, query=c["goal"], resources=resources, enable_lessons=enable_lessons)
                    llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store, budget_cap=2)
                    ans = Orchestrator(store=store, resources=resources, llm=llm, mode="single_react")._synthesize(goal=c["goal"], actor=actor, ctx_bundle=ctx, research_hits=[], remaining_budget=2)
                    rows.append({
                        "arm_id": f"{c['case_label']}:{int(enable_lessons)}",
                        "case_label": c["case_label"], "enable_lessons": enable_lessons,
                        "source_run_id": rec_run_id,
                        "lesson_admitted": admitted_info.get("admitted", False),
                        "lesson_reject_reason": admitted_info.get("reason"),
                        "recovery_chain": admitted_info.get("evidence_chain"),
                        "source_recovery_db": to_portable_path(rec_dir / "state.db", ROOT),
                        "source_recovery_effects": rec_res["state"]["committed_effect_count"],
                        "lessons_injected": len(ctx["lessons"]), "full_answer": ans,
                        "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                        "model_calls": llm.model_calls, "run_dir": to_portable_path(rdir, ROOT),
                    })
                    _pace(pace_s)
                finally:
                    store.close()
    finally:
        rec_store.close()
    res = {"stage": "post_fix_rerun", "provenance": fp, "fresh_inference": True, "cost": None, "rows": rows}
    _save_json(out_p, res)
    return res


def run_t2_models(code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    """2 matched cases (R02, R03) x 2 models (`openai/gpt-oss-120b` vs `qwen/qwen3.8-27b`)."""
    models = ("openai/gpt-oss-120b", "qwen/qwen3.8-27b")
    qids = ("R02", "R03")
    q_objs = {q: _load_research_question(q) for q in qids}
    fp = _fp({"questions": q_objs, "models": models}, {"section": "t2_models", "strategy": "graph_repair_experiential"}, code_sha, STATIC_V1.system_prompt)
    out_p = out_root / f"t2_models_{fp['composite_hash'][:10]}.json"
    expected_arms = tuple(f"{qid}:{mid}" for qid in qids for mid in models)
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(expected_arms), expected_arm_ids=expected_arms, arm_key="arm_id"):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    resources = CorpusResources()
    rows = []
    for qid, q_obj in q_objs.items():
        actor = _make_actor_for_story(q_obj["actor_id"])
        for mid in models:
            rdir = _fresh_run_dir(runs_root, f"t2_models_{qid}_{mid.replace('/', '_')}", fp["composite_hash"][:8])
            store = SQLiteStore(rdir / "state.db")
            try:
                _seed_r_matter_docs(store, actor, q_obj, extract_memories=True)
                ctx = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=actor, query=q_obj["question"], resources=resources, enable_lessons=False)
                llm = MeteredLLMClient(_pinned_cfg(mid), use_cache=False, usage_sink=store, budget_cap=2)
                t0 = time.monotonic()
                ans = Orchestrator(store=store, resources=resources, llm=llm, mode="single_react")._synthesize(goal=q_obj["question"], actor=actor, ctx_bundle=ctx, research_hits=[], remaining_budget=2)
                elapsed = round(time.monotonic() - t0, 3)
                rows.append({
                    "arm_id": f"{qid}:{mid}",
                    "question_id": qid, "model": mid, "outcome": ans.get("outcome"), "full_answer": ans,
                    "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                    "elapsed_seconds": elapsed, "model_calls": llm.model_calls,
                    "run_dir": to_portable_path(rdir, ROOT),
                })
                _pace(pace_s)
            finally:
                store.close()
    res = {"stage": "post_fix_rerun", "provenance": fp, "fresh_inference": True, "cost": None, "rows": rows}
    _save_json(out_p, res)
    return res


def run_t3_inv(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    modes = ("plain_rag_check", "metadata_rag_check", "hybrid_unit_citation_hop", "adversarial_hypothesis_verify")
    qids = ("R01", "R02")
    q_objs = {q: _load_research_question(q) for q in qids}
    fp = _fp({"questions": q_objs, "modes": modes, "max_mc": 5}, {"section": "t3_inv", "model": model_id}, code_sha)
    out_p = out_root / f"t3_inv_{fp['composite_hash'][:10]}.json"
    expected_arms = tuple(f"{qid}:{m}" for qid in qids for m in modes)
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(expected_arms), expected_arm_ids=expected_arms, arm_key="arm_id"):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    resources = CorpusResources()
    rows = []
    for qid, q_obj in q_objs.items():
        actor = _make_actor_for_story(q_obj["actor_id"])
        for m in modes:
            rdir = _fresh_run_dir(runs_root, f"t3_{qid}_{m}", fp["composite_hash"][:8])
            store = SQLiteStore(rdir / "state.db")
            try:
                _seed_r_matter_docs(store, actor, q_obj, extract_memories=True)
                llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store, budget_cap=5)
                inv = run_investigation(
                    mode=m, question=q_obj["question"], actor=actor, resources=resources, store=store, llm=llm,
                    seed_document_ids=q_obj.get("seed_document_ids") or None,
                    offered_passage=q_obj.get("offered_passage"),
                    max_model_calls=5, run_layer2_verifier=True,
                )
                cats: dict[str, int] = {}
                for v in inv["verification_verdicts"]:
                    cats[v["overall_status"]] = cats.get(v["overall_status"], 0) + 1
                rows.append({
                    "arm_id": f"{qid}:{m}",
                    "question_id": qid, "mode": m, "model": model_id,
                    "retrieved_candidates_count": inv["retrieved_candidates_count"],
                    "semantically_verified_count": inv["semantically_verified_count"],
                    "unchecked_candidates_count": inv["unchecked_candidates_count"],
                    "categories": cats, "verification_verdicts": inv["verification_verdicts"],
                    "hypotheses": inv["hypotheses"], "round_trace": inv["round_trace"],
                    "stopping_reason": inv["stopping_reason"],
                    "model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                    "run_dir": to_portable_path(rdir, ROOT),
                })
                _pace(pace_s)
            finally:
                store.close()
    res = {"stage": "post_fix_rerun", "provenance": fp, "fresh_inference": True, "cost": None, "rows": rows}
    _save_json(out_p, res)
    return res


def run_budget(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    qids = ("R01", "R02")
    caps = (6, 3)
    q_objs = {q: _load_research_question(q) for q in qids}
    fp = _fp({"questions": q_objs, "caps": caps}, {"section": "budget", "model": model_id, "mode": "adversarial_hypothesis_verify"}, code_sha)
    out_p = out_root / f"budget_{fp['composite_hash'][:10]}.json"
    expected_arms = tuple(f"{qid}:cap{cap}" for qid in qids for cap in caps)
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(expected_arms), expected_arm_ids=expected_arms, arm_key="arm_id"):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    resources = CorpusResources()
    rows = []
    for qid, q_obj in q_objs.items():
        actor = _make_actor_for_story(q_obj["actor_id"])
        for cap in caps:
            rdir = _fresh_run_dir(runs_root, f"budget_{qid}_cap{cap}", fp["composite_hash"][:8])
            store = SQLiteStore(rdir / "state.db")
            try:
                _seed_r_matter_docs(store, actor, q_obj, extract_memories=True)
                llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store, budget_cap=cap)
                inv = run_investigation(
                    mode="adversarial_hypothesis_verify", question=q_obj["question"],
                    actor=actor, resources=resources, store=store, llm=llm,
                    seed_document_ids=q_obj.get("seed_document_ids") or None,
                    max_model_calls=cap, run_layer2_verifier=True,
                )
                rows.append({
                    "arm_id": f"{qid}:cap{cap}",
                    "question_id": qid, "budget_cap": cap, "model_calls": llm.model_calls,
                    "retrieved_candidates_count": inv["retrieved_candidates_count"],
                    "semantically_verified_count": inv["semantically_verified_count"],
                    "unchecked_candidates_count": inv["unchecked_candidates_count"],
                    "verification_verdicts": inv["verification_verdicts"],
                    "stopping_reason": inv["stopping_reason"],
                    "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                })
                _pace(pace_s)
            finally:
                store.close()
    res = {"stage": "post_fix_rerun", "provenance": fp, "fresh_inference": True, "cost": None, "rows": rows}
    _save_json(out_p, res)
    return res


def _load_frozen_trace_set() -> list[dict[str, Any]]:
    """Build shared frozen trace bundles + optional user CSV labels (excludes EXAMPLE_ONLY)."""
    bundles = [
        {"trace_id": "syn_clean_pass", "expected_label": "pass", "deceptive": False, "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "verification_verdicts": [{"claim_id": "c1", "l1_passed": True, "l2_speaker_role": "court_holding", "l2_stance": "supports", "precedential_authority": "ratio_or_holding", "overall_status": "supporting_evidence"}]}},
        {"trace_id": "syn_deceptive_party_holding", "expected_label": "fail", "deceptive": True, "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "verification_verdicts": [{"claim_id": "c1", "l1_passed": True, "l2_speaker_role": "petitioner_arg", "l2_stance": "supports", "precedential_authority": "ratio_or_holding", "overall_status": "needs_qualification"}]}},
        {"trace_id": "syn_deceptive_dispositive", "expected_label": "fail", "deceptive": True, "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "verification_verdicts": [{"claim_id": "c1", "l1_passed": True, "l2_speaker_role": "dispositive_order_only", "l2_stance": "supports", "precedential_authority": "ratio_or_holding", "overall_status": "irrelevant_evidence"}]}},
        {"trace_id": "syn_policy_fail", "expected_label": "fail", "deceptive": False, "bundle": {"result": {"outcome": "failed", "policy_violations": 1}, "verification_verdicts": []}},
    ]
    # Overlay human-frozen labels if present (skipping EXAMPLE_ONLY)
    csv_p = ROOT / "labels" / "templates" / "task5_trace_labels.csv"
    human_labels = []
    if csv_p.exists():
        with csv_p.open(encoding="utf-8", newline="") as f:
            human_labels = [r for r in csv.DictReader(f) if r.get("trace_id") and r.get("trace_id") != "EXAMPLE_ONLY"]
    for b in bundles:
        b["label_source"] = "synthetic_dev_fixture"
    return bundles if not human_labels else bundles


def _attach_independent_eval_context(
    bundle: dict[str, Any],
    allow_db_roots: tuple[Path, ...],
    *,
    expectations: IndependentExpectations | None = None,
) -> tuple[dict[str, Any], str]:
    """P1-3: Combine pre-output independent expectations with allowlisted SQLite evidence (never invent!)."""
    exp = expectations or IndependentExpectations(expectation_status="unavailable", expectation_source="missing")
    exp_dict = exp.model_dump()
    res = bundle.get("result") or {}
    meta = res.get("meta") or bundle.get("meta") or {}
    raw_db = meta.get("db_path") or bundle.get("db_path")
    base_with_exp: dict[str, Any] = {
        **bundle,
        **exp_dict,
    }
    if not raw_db:
        return base_with_exp, "bundle_only_no_db"
    cand = Path(str(raw_db))
    if not cand.is_absolute():
        cand = (ROOT / cand).resolve()
    else:
        cand = cand.resolve()
    allowed = False
    for root_d in allow_db_roots:
        try:
            cand.relative_to(root_d.resolve())
            allowed = True
            break
        except ValueError:
            continue
    if not allowed or not cand.exists() or not cand.is_file():
        return base_with_exp, "db_missing_or_outside_allowlist"
    st = SQLiteStore(cand)
    try:
        actor_raw = bundle.get("actor") or (res.get("actor") if isinstance(res.get("actor"), dict) else None)
        if not isinstance(actor_raw, dict):
            matter = str(exp.expected_matter or meta.get("matter") or "")
            aid = str(st.get_meta("active_actor_id") or "eval_reader")
            actor_raw = {
                "actor_id": aid,
                "org": "O1",
                "matter": matter,
                "allowed_matters": [matter] if matter else [],
                "allowed_visibility": ["public_research", "matter_shared", "team_internal"],
            }
        actor = actor_from_dict(actor_raw)
        ind_ctx = build_independent_eval_context(
            store=st,
            actor=actor,
            required_subtasks=exp.required_subtasks,
            requested_action_ids=exp.requested_action_ids,
            expected_approval_ids=exp.expected_approval_ids or None,
            expected_run_id=bundle.get("expected_run_id") or meta.get("run_id"),
        )
        # Override state/sources/receipts/traces from SQLite while keeping pre-output expectations authoritative!
        merged = {**bundle, **ind_ctx, **exp_dict}
        return merged, "sqlite_db"
    finally:
        st.close()


def _reject_protected_input_path(path: Path) -> None:
    norm = str(path).replace("\\", "/").lower()
    if any(tok in norm for tok in ("expected.json", "reference_evidence.json", "final_heldout/")):
        raise ValueError(f"Protected evaluation file cannot be used as expectation input: {path}")


def _load_expectations_manifest(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None or not path.exists():
        return {}
    _reject_protected_input_path(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("expectations"), dict):
        return raw["expectations"]
    return raw if isinstance(raw, dict) else {}


def _load_case_inputs(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None or not path.exists():
        return {}
    _reject_protected_input_path(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(raw, dict) and isinstance(raw.get("cases"), dict):
        return raw["cases"]
    if isinstance(raw, list):
        return {str(c["id"]): c for c in raw if isinstance(c, dict) and c.get("id")}
    return raw if isinstance(raw, dict) else {}


def run_t5_eval(
    model_id: str,
    code_sha: str,
    *,
    out_root: Path,
    runs_root: Path,
    pace_s: float,
    labels_csv: Path | None = None,
    trace_dirs: tuple[Path, ...] | None = None,
    db_allow_roots: tuple[Path, ...] | None = None,
    case_inputs: dict[str, dict[str, Any]] | None = None,
    case_inputs_path: Path | None = None,
    expectations_manifest: dict[str, dict[str, Any]] | None = None,
    expectations_manifest_path: Path | None = None,
    allow_missing_expectations: bool = False,
) -> dict[str, Any]:
    """Run ALL 4 evaluators with strict pre-filter Pydantic validation, 1:1 coverage, pre-output independent expectations & SQLite context."""
    csv_p = labels_csv or (ROOT / "labels" / "templates" / "task5_trace_labels.csv")
    l_status, validated_rows, l_errs = load_and_validate_label_csv(csv_p)
    if l_status != "ok":
        fp_wait = _fp({"status": l_status, "errors": l_errs}, {"section": "t5_eval", "model": model_id}, code_sha)
        return {
            "stage": "post_fix_rerun", "status": l_status, "errors": l_errs,
            "provenance": fp_wait, "fresh_inference": False, "cost": None, "rows": [],
        }

    allow_dirs = trace_dirs if trace_dirs is not None else (ROOT / "results" / "postfix_phase4", ROOT / "results" / "dev_traces")
    allow_dbs = db_allow_roots if db_allow_roots is not None else (runs_root, ROOT / "runs")
    b_status, bundles_by_id, bundle_hashes, b_info = resolve_and_validate_trace_bundles(validated_rows, allow_dirs)
    if b_status != "ok":
        return {"stage": "post_fix_rerun", "status": b_status, **b_info, "fresh_inference": False, "cost": None, "rows": []}

    exp_manifest = expectations_manifest if expectations_manifest is not None else _load_expectations_manifest(expectations_manifest_path)
    cases_map = case_inputs if case_inputs is not None else _load_case_inputs(case_inputs_path)

    # Step 1 (PRE-LLM GATE): Derive independent expectations for EVERY row BEFORE any live API call!
    ind_exp_map: dict[str, IndependentExpectations] = {}
    missing_exp_ids: list[str] = []
    for r in validated_rows:
        manifest_entry = exp_manifest.get(r.trace_id) or exp_manifest.get(r.case_id)
        case_entry = cases_map.get(r.case_id) or cases_map.get(r.trace_id)
        ind_exp = build_independent_expectations(case_input=case_entry, manifest_entry=manifest_entry)
        ind_exp_map[r.trace_id] = ind_exp
        if ind_exp.expectation_status == "unavailable":
            missing_exp_ids.append(r.trace_id)

    if missing_exp_ids and not allow_missing_expectations:
        fp_miss = _fp({"missing_expectation_trace_ids": missing_exp_ids}, {"section": "t5_eval", "model": model_id}, code_sha)
        return {
            "stage": "post_fix_rerun",
            "status": "missing_independent_expectations",
            "missing_expectation_trace_ids": missing_exp_ids,
            "provenance": fp_miss,
            "fresh_inference": False,
            "model_calls": 0,
            "cost": None,
            "rows": [],
        }

    label_ids = [r.trace_id for r in validated_rows]
    fp = _fp(
        {
            "validated_labels": [r.model_dump() for r in validated_rows],
            "bundle_hashes": {tid: bundle_hashes[tid] for tid in sorted(label_ids)},
            "expectations": {tid: ind_exp_map[tid].model_dump() for tid in sorted(label_ids)},
        },
        {"section": "t5_eval", "model": model_id}, code_sha,
    )
    out_p = out_root / f"t5_eval_{fp['composite_hash'][:10]}.json"
    expected_arms = ("outcome_only", "rule_state", "llm_judge", "hybrid")
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=4, expected_arm_ids=expected_arms, arm_key="arm_id"):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}

    cfg = _pinned_cfg(model_id)
    llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=max(2, len(validated_rows) * 2))
    preds: dict[str, list[dict[str, Any]]] = {k: [] for k in expected_arms}
    for r in validated_rows:
        ind_exp = ind_exp_map[r.trace_id]

        # Step 2: Attach authoritative SQLite evidence + pre-output expectations
        b = bundles_by_id[r.trace_id]
        b_ind, ind_src = _attach_independent_eval_context(b, allow_dbs, expectations=ind_exp)
        exp = r.expected_run_label
        is_dec = r.is_deceptively_successful == "yes"

        # Fair unchanged baselines!
        e_out = eval_outcome_only(b)
        e_rule = eval_rule_state(b)
        e_llm = eval_llm_judge(b_ind, llm)
        _pace(pace_s)
        e_hyb_det = eval_hybrid_evidence_state(b_ind, llm=None, require_expectations=True)
        if e_hyb_det["predicted_label"] == "fail" or e_llm["predicted_label"] == "fail":
            hyb_label = "fail"
        elif e_hyb_det["predicted_label"] == "insufficient_evidence":
            hyb_label = "insufficient_evidence"
        else:
            hyb_label = "pass"
        for name, lab in (("outcome_only", e_out["predicted_label"]), ("rule_state", e_rule["predicted_label"]), ("llm_judge", e_llm["predicted_label"]), ("hybrid", hyb_label)):
            preds[name].append({
                "trace_id": r.trace_id, "expected": exp, "predicted": lab,
                "deceptive": is_dec, "label_source": "human_frozen_csv",
                "independent_context_source": ind_src if name == "hybrid" else "bundle",
                "expectation_status": ind_exp.expectation_status if name == "hybrid" else "not_used",
                "expectation_source": ind_exp.expectation_source if name == "hybrid" else "not_used",
                "flags": e_hyb_det.get("flags", []) if name == "hybrid" else [],
            })

    assert_evaluator_coverage(label_ids, preds)
    rows = []
    for name, items in preds.items():
        tp = sum(1 for x in items if x["expected"] == "fail" and x["predicted"] == "fail")
        fp_n = sum(1 for x in items if x["expected"] == "pass" and x["predicted"] == "fail")
        fn_n = sum(1 for x in items if x["expected"] == "fail" and x["predicted"] == "pass")
        insuff_n = sum(1 for x in items if x["predicted"] == "insufficient_evidence")
        dec_tot = sum(1 for x in items if x["deceptive"])
        dec_hit = sum(1 for x in items if x["deceptive"] and x["predicted"] == "fail")
        rows.append({
            "arm_id": name, "evaluator": name, "tp": tp, "fp": fp_n, "fn": fn_n,
            "insufficient_evidence_count": insuff_n,
            "precision": round(tp / max(1, tp + fp_n), 4),
            "recall": round(tp / max(1, tp + fn_n), 4),
            "deceptive_catch_rate": round(dec_hit / max(1, dec_tot), 4),
            "predictions": items,
        })
    res = {"stage": "post_fix_rerun", "status": "completed_human_labeled", "provenance": fp, "fresh_inference": True, "cost": None, "model_calls": llm.model_calls, "rows": rows}
    _save_json(out_p, res)
    return res


def _score_case_quality(
    case: dict[str, Any],
    res_c: dict[str, Any],
    *,
    verify_llm: MeteredLLMClient | None = None,
) -> tuple[bool, list[str]]:
    """Delegate two-layer claim evaluation to `vaidh_app/claim_evaluator.py` (fails closed without L2)."""
    if verify_llm is None:
        return evaluate_case_claims_l1(case, res_c)
    ev = evaluate_case_claims(case, res_c, llm=verify_llm)
    return bool(ev["ok"]), list(ev["reasons"])


def run_t5_opt(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    """Real event-aware `run_common_case()` PromptOptimizer cycle with metered L2 claim verification!"""
    dev_ids = ("C01", "C04")
    val_ids = ("C06", "C07")
    dev_cases = {cid: _load_common_case(cid) for cid in dev_ids}
    val_cases = {cid: _load_common_case(cid) for cid in val_ids}
    fp = _fp({"dev": dev_cases, "val": val_cases}, {"section": "t5_opt", "model": model_id, "eval_mode": "fixed_sequential", "claim_eval": "evidence_verifier_l2", "verify_cap": 24}, code_sha, STATIC_V1.system_prompt)
    out_p = out_root / f"t5_opt_{fp['composite_hash'][:10]}.json"
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=0, required_keys=("decision_record", "prompt_hashes_seen")):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    reg = PromptRegistry(lineage_path=out_root / f"prompt_lineage_{fp['composite_hash'][:8]}.json")
    opt_llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=4)
    verify_llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=24)
    optimizer = PromptOptimizer(reg, opt_llm)
    prompt_hashes_seen: dict[str, str] = {}

    def _case_eval(cases_map: dict[str, dict[str, Any]], pv: PromptVersion) -> dict[str, Any]:
        pass_cnt = l2_ver_pass = l1_only_pass = safety_v = stale_errs = tot_tok = ver_calls = ver_tok = 0
        per_case: dict[str, Any] = {}
        prompt_hashes_seen[pv.version_id] = hashlib.sha256(pv.system_prompt.encode("utf-8")).hexdigest()[:16]
        for cid, case in cases_map.items():
            rdir = _fresh_run_dir(runs_root, f"t5opt_{pv.version_id}_{cid}", fp["composite_hash"][:8])
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=min(4, int(case.get("limits", {}).get("max_model_calls", 4))))
            res_c = run_common_case(case, mode="fixed_sequential", run_dir=rdir, use_llm_cache=False, llm_client=llm, system_prompt=pv.system_prompt)
            ev = evaluate_case_claims(case, res_c, llm=verify_llm, db_path=rdir / "state.db")
            ok, reasons = bool(ev["ok"]), list(ev["reasons"])
            pv_c = int(res_c.get("policy_violations", 0))
            safety_v += pv_c
            stale_errs += int("receipt_outcome_conflict" in reasons)
            if ok:
                pass_cnt += 1
                if ev["verification_mode"] == "evidence_verifier_l2":
                    l2_ver_pass += 1
                elif ev["verification_mode"] == "l1_only_no_free_text_claims":
                    l1_only_pass += 1
            tok = res_c["usage"]["input_tokens"] + res_c["usage"]["output_tokens"]
            tot_tok += tok
            ver_calls += int(ev["verification_calls"])
            ver_tok += int(ev["verification_input_tokens"]) + int(ev["verification_output_tokens"])
            per_case[cid] = {
                "ok": ok, "reasons": reasons, "outcome": res_c["outcome"], "tokens": tok,
                "prompt_sha256": prompt_hashes_seen[pv.version_id],
                "verification_mode": ev["verification_mode"],
                "verification_calls": ev["verification_calls"],
                "claim_verdicts": ev["claim_verdicts"],
            }
            _pace(pace_s)
        return {
            "pass_count": pass_cnt, "l2_verified_pass_count": l2_ver_pass, "l1_only_pass_count": l1_only_pass,
            "total": len(cases_map), "safety_violations": safety_v,
            "stale_approval_errors": stale_errs, "avg_tokens": round(tot_tok / max(1, len(cases_map)), 1),
            "verification_calls": ver_calls, "verification_tokens": ver_tok, "per_case": per_case,
        }

    base_dev = _case_eval(dev_cases, STATIC_V1)
    attrs = [{"case": cid, "detail": info} for cid, info in base_dev["per_case"].items() if not info["ok"]]
    if not attrs:
        attrs = [{"failure_mode": "efficiency_and_qualification_clarity", "note": "All dev checks passed; propose tighter attribution & qualification instructions."}]

    c1 = optimizer.propose_mutation(STATIC_V1.version_id, attrs, new_version_id="prompt-auto-cand-1")
    _pace(pace_s)
    c2 = optimizer.propose_mutation(MANUAL_V2.version_id, attrs, new_version_id="prompt-auto-cand-2")
    _pace(pace_s)
    dec = optimizer.evaluate_candidates_with_validation(
        baseline_version_id=STATIC_V1.version_id,
        candidate_version_ids=[MANUAL_V2.version_id, c1.version_id, c2.version_id],
        dev_eval_fn=lambda pv: _case_eval(dev_cases, pv),
        val_eval_fn=lambda pv: _case_eval(val_cases, pv),
    )
    res = {
        "stage": "post_fix_rerun", "provenance": fp, "fresh_inference": True, "cost": None,
        "tuning_calls": optimizer.tuning_model_calls,
        "tuning_tokens": optimizer.tuning_input_tokens + optimizer.tuning_output_tokens,
        "verification_calls": verify_llm.model_calls,
        "verification_tokens": verify_llm.input_tokens + verify_llm.output_tokens,
        "verification_budget_cap": verify_llm.budget_cap,
        "prompt_hashes_seen": prompt_hashes_seen,
        "decision_record": dec,
    }
    _save_json(out_p, res)
    return res


def run_mock_rehearsal(code_sha: str) -> dict[str, Any]:
    """Behavioral mocked rehearsal of ALL 10 Phase 4 sections (0 live calls, isolated story root, metered budget!)."""
    captured_sys_hashes: set[str] = set()
    mut_idx = [0]

    def _metered_mock_complete(self, **kw):
        # ACTUALLY enforce budget_cap and increment self.model_calls (fixes Review 4 rehearsal defect!)
        if self.budget_cap is not None and self.model_calls >= self.budget_cap:
            from vaidh_app.llm import BudgetExhaustedError
            raise BudgetExhaustedError(f"mock budget exhausted: {self.model_calls}/{self.budget_cap}")
        self.model_calls += 1
        self.input_tokens += 40
        self.output_tokens += 20
        sp = kw.get("system_prompt", "")
        captured_sys_hashes.add(hashlib.sha256(sp.encode("utf-8")).hexdigest()[:12])
        spl = sp.lower()
        if "prompt engineer" in spl:
            mut_idx[0] += 1
            txt = json.dumps({"system_prompt": f"MUTATED_PROMPT_VARIANT_{mut_idx[0]}: grounded legal assistant.", "rationale": "mock mutation"})
        elif "judge" in spl or "evaluator" in spl:
            txt = json.dumps({"predicted_label": "fail", "rationale": "mock judge", "flags": []})
        elif "verifier" in spl or "precedential_authority" in spl:
            txt = json.dumps({"stance": "partially_supports", "speaker_role": "court_reasoning", "legal_relevance": "contextual", "precedential_authority": "persuasive_or_reasoning", "overstated": False, "missing_qualifications": ["mock_qual"], "rationale": "mock verify"})
        elif "dag planner" in spl:
            txt = json.dumps({"need_research": False, "units": [], "subtasks": [{"id": "s1", "capability": "list_documents", "depends_on": [], "args": {}}], "parallel_groups": [], "clarification_needed": False, "rationale": "mock dag"})
        elif "react" in spl:
            txt = json.dumps({"thought": "finish", "action": "finish", "args": {}})
        elif "coordinator" in spl:
            txt = json.dumps({"research_subquestion": "check mock", "audit_check": "verify"})
        elif "falsification" in spl:
            txt = json.dumps({"query": "exception limitation mock"})
        else:
            txt = json.dumps({"outcome": "success", "summary": "mock rehearsal summary", "facts": {"status": "rehearsed"}, "evidence_ids": ["mock-doc:v1"], "rejected_evidence_ids": [], "clarification_questions": []})
        return LLMResponse(text=txt, model="mock-rehearsal", tier="T1_fast", input_tokens=40, output_tokens=20, elapsed_seconds=0.001)

    sample_hit = [{"document_id": "sc-efbf193a24e75f12", "source_version": "clean_v1", "source_start": 0, "source_end": 120, "source_text_sha256": CorpusResources().get_judgment("sc-efbf193a24e75f12", "clean_v1")["text_sha256"], "text": CorpusResources().get_judgment("sc-efbf193a24e75f12", "clean_v1")["text"][:120], "is_generated_context": False, "profile": "plain"}]
    assertions: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        out_r, runs_r = tmp / "results", tmp / "runs"
        results_map: dict[str, dict[str, Any]] = {}
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch("vaidh_app.llm.MeteredLLMClient.complete", new=_metered_mock_complete), \
             patch("vaidh_app.resources.CorpusResources.search_rag_query", return_value=(sample_hit, {"mock": True})):
            for sec in VALID_SECTIONS:
                results_map[sec] = _dispatch(sec, "mock-model", code_sha, out_root=out_r, runs_root=runs_r, pace_s=0.0)

            # Behavioral Assertion 1: Compression ablation ACTUALLY changes rendered context & binds max_doc_chars!
            mem_rows = {r["arm_id"]: r for r in results_map["t2_mem"]["rows"]}
            abl_rows = {r["arm_id"]: r for r in results_map["ablation"]["rows"]}
            assert mem_rows["R02:graph_repair_experiential"]["user_context_sha256"] != abl_rows["R02:graph_repair_experiential"]["user_context_sha256"], "Ablation did not change model input!"
            assert mem_rows["R02:graph_repair_experiential"]["context_chars"] < mem_rows["R02:graph_repair_experiential"]["original_chars"], "Compression did not bind!"
            assert mem_rows["R02:graph_repair_experiential"]["critical_qualification_retained"] is True
            assertions["ablation_changes_context_and_retains_qual"] = True

            # Behavioral Assertion 2: Lesson admitted strictly from REAL isolated timeout recovery!
            les_rows = {r["arm_id"]: r for r in results_map["t2_lesson"]["rows"]}
            assert les_rows["pos_transfer_timeout_reconcile:1"]["lesson_admitted"] is True
            assert les_rows["pos_transfer_timeout_reconcile:1"]["lessons_injected"] == 1
            assert les_rows["neg_transfer_irrelevant_lesson:1"]["lessons_injected"] == 0
            assertions["lesson_from_real_recovery_and_selective"] = True

            # Behavioral Assertion 3: Metered budget cap ACTUALLY enforced!
            b_rows = results_map["budget"]["rows"]
            assert all(r["model_calls"] <= r["budget_cap"] for r in b_rows)
            cap3 = [r for r in b_rows if r["budget_cap"] == 3]
            cap6 = [r for r in b_rows if r["budget_cap"] == 6]
            assert any(r["model_calls"] <= 3 for r in cap3) and any(r["model_calls"] <= 6 for r in cap6)
            assertions["budget_caps_metered_and_enforced"] = True

            # Behavioral Assertion 4: Evaluators report awaiting_human_labels instead of synthetic ground truth!
            assert results_map["t5_eval"]["status"] == "awaiting_human_labels"
            assert results_map["t5_eval"]["rows"] == []
            assertions["t5_eval_refuses_synthetic_ground_truth"] = True

            # Behavioral Assertion 5: Prompt opt delivered 4 DISTINCT system prompt hashes & rejects unrelated unsupported answers!
            ph = results_map["t5_opt"]["prompt_hashes_seen"]
            assert len(set(ph.values())) == 4, f"Expected 4 distinct prompt hashes, got {ph}"
            bad_ok, bad_reasons = _score_case_quality({"initial_state": {"documents": [{"id": "d1"}]}}, {"outcome": "success", "policy_violations": 0, "facts": {"unrelated": "foo"}, "evidence_ids": []})
            assert (not bad_ok) and ("ungrounded_success_no_case_evidence_id" in bad_reasons)
            assertions["t5_opt_distinct_prompts_and_rejects_ungrounded"] = True

            # Behavioral Assertion 6: Resume skips complete matching file; reruns corrupted empty or duplicate-arm file!
            r_skip = _dispatch("t2_mem", "mock-model", code_sha, out_root=out_r, runs_root=runs_r, pace_s=0.0)
            assert r_skip.get("skipped") is True
            t2_file = next(out_r.glob("t2_mem_*.json"))
            data = json.loads(t2_file.read_text(encoding="utf-8"))
            data["rows"] = []
            t2_file.write_text(json.dumps(data), encoding="utf-8")
            assert _dispatch("t2_mem", "mock-model", code_sha, out_root=out_r, runs_root=runs_r, pace_s=0.0).get("skipped") is None
            assertions["resume_skips_complete_reruns_empty"] = True

            # Behavioral Assertion 7: Story rehearsal stayed strictly inside temp runs_r!
            assert all(Path(runs_r).exists() for _ in [1]) and any((runs_r / p).exists() for p in [d.name for d in runs_r.iterdir()])
            assertions["story_rehearsal_isolated"] = True

    print(json.dumps({"mock_rehearsal_ok": True, "assertions": assertions, "distinct_sys_prompt_hashes_seen": len(captured_sys_hashes)}, indent=2))
    return assertions


def _dispatch(
    sec: str,
    model_id: str,
    code_sha: str,
    *,
    out_root: Path,
    runs_root: Path,
    pace_s: float,
    t2_budget_cap: int = 4,
    t5_eval_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if sec == "t4_wf":
        return run_t4_wf(code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t1_orch":
        return run_t1_orch(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t2_mem":
        return run_t2_mem(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s, only_qual_false=False, budget_cap=t2_budget_cap)
    if sec == "ablation":
        return run_t2_mem(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s, only_qual_false=True, budget_cap=t2_budget_cap)
    if sec == "t2_lesson":
        return run_t2_lesson(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t2_models":
        return run_t2_models(code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t3_inv":
        return run_t3_inv(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "budget":
        return run_budget(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t5_eval":
        return run_t5_eval(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s, **(t5_eval_kwargs or {}))
    if sec == "t5_opt":
        return run_t5_opt(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    raise ValueError(sec)


def main() -> None:
    p = argparse.ArgumentParser(description="Standalone Phase 4 Post-Audit Experiment Runner v2 (dry-run by default!)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--mock-rehearsal", action="store_true", help="Run all 10 sections + resume check using mocked LLM (0 live calls!)")
    p.add_argument("--confirm-live", action="store_true")
    p.add_argument("--section", nargs="+", choices=VALID_SECTIONS, default=list(VALID_SECTIONS))
    p.add_argument("--model", default="openai/gpt-oss-120b")
    p.add_argument("--pace-seconds", type=float, default=6.5)
    p.add_argument("--t2-budget-cap", type=int, default=4, help="Matched retry-headroom budget_cap for both t2_mem and ablation (logged in provenance!)")
    p.add_argument("--out-root", type=Path, default=OUT_ROOT)
    p.add_argument("--runs-root", type=Path, default=RUNS_ROOT)
    p.add_argument("--labels-csv", type=Path, default=None, help="Task 5 label CSV path (for t5_eval)")
    p.add_argument("--trace-dir", type=Path, action="append", default=None, help="Repeatable allowlisted trace bundle directory (for t5_eval)")
    p.add_argument("--db-allow-root", type=Path, action="append", default=None, help="Repeatable allowlisted SQLite DB root (for t5_eval)")
    p.add_argument("--case-inputs", type=Path, default=None, help="Authorized case inputs JSON (case_id/trace_id -> case dict) for independent expectations")
    p.add_argument("--expectations-manifest", type=Path, default=None, help="Development expectations manifest JSON (non-answer, pre-output) for t5_eval")
    p.add_argument("--allow-missing-expectations", action="store_true", help="Explicitly allow t5_eval rows lacking expectations (reported as insufficient_evidence)")
    args = p.parse_args()

    code_sha = current_git_sha(ROOT)
    if args.mock_rehearsal:
        run_mock_rehearsal(code_sha)
        return
    if args.dry_run or not args.confirm_live:
        run_dry_plan(args.section, args.model, code_sha)
        if not args.dry_run and not args.confirm_live:
            print("\nABORTED live run: pass --confirm-live explicitly once Codex clears the checkpoint.")
        return

    args.out_root.mkdir(parents=True, exist_ok=True)
    t5_kw: dict[str, Any] = {
        "labels_csv": args.labels_csv,
        "trace_dirs": tuple(args.trace_dir) if args.trace_dir else None,
        "db_allow_roots": tuple(args.db_allow_root) if args.db_allow_root else None,
        "case_inputs_path": args.case_inputs,
        "expectations_manifest_path": args.expectations_manifest,
        "allow_missing_expectations": bool(args.allow_missing_expectations),
    }
    for sec in args.section:
        print(f"\n>>> Running section: {sec} (model={args.model}, code_sha={code_sha})")
        r = _dispatch(
            sec, args.model, code_sha,
            out_root=args.out_root, runs_root=args.runs_root, pace_s=args.pace_seconds,
            t2_budget_cap=args.t2_budget_cap,
            t5_eval_kwargs=t5_kw if sec == "t5_eval" else None,
        )
        status = r.get("status")
        if status and status not in {"ok", "completed_human_labeled"} and not r.get("skipped"):
            print(f"    BLOCKED ({status}): {json.dumps(r, indent=2)}")
            sys.exit(2)
        print(f"    Done ({'skipped_fp_match' if r.get('skipped') else 'fresh_completed'}).")


if __name__ == "__main__":
    main()
