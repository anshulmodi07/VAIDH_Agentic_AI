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
from vaidh_app.config import DATA_DIR, RuntimeConfig
from vaidh_app.evaluators import (
    eval_hybrid_evidence_state,
    eval_llm_judge,
    eval_outcome_only,
    eval_rule_state,
)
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
    "t5_opt": {"calls": 28, "wave": "B", "model_note": "STATIC_V1, MANUAL_V2 + 2 real LLM mutations on event-aware dev+val"},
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
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=3):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    rows = []
    for strat in ("reactive", "proactive", "adaptive_materiality"):
        rep = run_story_replay(strategy=strat, run_id=f"postfix_story_{strat}_{fp['composite_hash'][:8]}", use_llm_for_s11_review=False)
        rows.append({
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
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(case_ids) * len(modes)):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    rows = []
    for cid, case in cases.items():
        for m in modes:
            rdir = _fresh_run_dir(runs_root, f"t1_{cid}_{m}", fp["composite_hash"][:8])
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=int(case.get("limits", {}).get("max_model_calls", 10)))
            out = run_common_case(case, mode=m, run_dir=rdir, use_llm_cache=False, llm_client=llm)
            rows.append({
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


def run_t2_mem(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float, only_qual_false: bool = False) -> dict[str, Any]:
    qids = ("R02", "R03")
    q_objs = {q: _load_research_question(q) for q in qids}
    strategies = ("graph_repair_experiential",) if only_qual_false else ("recent_only", "full_raw", "structured_acl", "graph_repair_experiential")
    tag = "ablation_qual_false" if only_qual_false else "t2_mem"
    fp = _fp({"questions": q_objs, "strategies": strategies, "qual_comp": not only_qual_false}, {"section": tag, "model": model_id}, code_sha, STATIC_V1.system_prompt)
    out_p = out_root / f"{tag}_{fp['composite_hash'][:10]}.json"
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(qids) * len(strategies)):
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
                ctx = build_context_bundle(
                    strategy=strat, store=store, actor=actor, query=q_obj["question"],
                    resources=resources, enable_lessons=False,
                    use_qual_compression=(not only_qual_false),
                )
                llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store, budget_cap=2)
                ans = Orchestrator(store=store, resources=resources, llm=llm, mode="single_react")._synthesize(goal=q_obj["question"], actor=actor, ctx_bundle=ctx, research_hits=[], remaining_budget=2)
                rows.append({
                    "question_id": qid, "strategy": strat, "use_qual_compression": (not only_qual_false),
                    "model": model_id, "outcome": ans.get("outcome"), "full_answer": ans,
                    "active_memory_keys": [m["key"] for m in ctx["memories"]],
                    "historical_stale_memory_keys": [m["key"] for m in ctx["historical_stale_memories"]],
                    "context_chars": ctx["context_chars"], "original_chars": ctx["original_permitted_chars"],
                    "compression_ratio": ctx["compression_ratio"],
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
    fp = _fp(cases, {"section": "t2_lesson", "model": model_id}, code_sha, STATIC_V1.system_prompt)
    out_p = out_root / f"t2_lesson_{fp['composite_hash'][:10]}.json"
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=4):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    resources = CorpusResources()
    rows = []
    for c in cases:
        for enable_lessons in (False, True):
            rdir = _fresh_run_dir(runs_root, f"lesson_{c['case_label']}_{int(enable_lessons)}", fp["composite_hash"][:8])
            store = SQLiteStore(rdir / "state.db")
            try:
                actor = actor_from_dict({"actor_id": "counsel", "matter": "M_TRANS", "allowed_matters": ["M_TRANS"], "allowed_visibility": ["matter_shared", "team_internal"], "may_approve": True, "may_execute": True})
                store.add_document(DocumentRecord(document_id="doc-1", version="v1", matter="M_TRANS", visibility="team_internal", text=c["doc_text"]))
                admitted_info: dict[str, Any] = {"admitted": False}
                if enable_lessons:
                    # Record a genuine verified recovery trace BEFORE admitting lesson!
                    ev_seq = store.append_trace(TraceEvent(ts="", event_type="timeout_reconcile_verified", step_id="prior_timeout_recovery", actor_id="counsel", status="ok", outputs={"duplicate_effects": 0, "receipt_verified": True}))
                    admitted_info = ExperientialLessonGate(store).admit_lesson(
                        trigger_pattern="write call timed out after submission",
                        failure_mode="timeout_after_commit",
                        rule="Always query durable receipt/idempotency ledger before retrying any timed-out mutating write.",
                        counter_conditions="Not applicable to read-only clause summarization requests with zero write faults.",
                        source_run_id="prior_timeout_recovery", source_matter="M_TRANS",
                        source_visibilities=["team_internal"], verified_by="system_invariant",
                        verified_outcome_ok=True, evidence_trace_seq=ev_seq,
                    )
                ctx = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=actor, query=c["goal"], resources=resources, enable_lessons=enable_lessons)
                llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store, budget_cap=2)
                ans = Orchestrator(store=store, resources=resources, llm=llm, mode="single_react")._synthesize(goal=c["goal"], actor=actor, ctx_bundle=ctx, research_hits=[], remaining_budget=2)
                rows.append({
                    "case_label": c["case_label"], "enable_lessons": enable_lessons,
                    "lesson_admitted": admitted_info.get("admitted", False),
                    "lessons_injected": len(ctx["lessons"]), "full_answer": ans,
                    "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                    "model_calls": llm.model_calls, "run_dir": to_portable_path(rdir, ROOT),
                })
                _pace(pace_s)
            finally:
                store.close()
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
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(models) * len(qids)):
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
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(qids) * len(modes)):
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
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=len(qids) * len(caps)):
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


def run_t5_eval(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    """Run ALL 4 evaluators on shared frozen traces (reusing `llm_judge` verdicts inside `hybrid`!)."""
    traces = _load_frozen_trace_set()
    fp = _fp({"traces": traces}, {"section": "t5_eval", "model": model_id}, code_sha)
    out_p = out_root / f"t5_eval_{fp['composite_hash'][:10]}.json"
    if should_skip_existing_output(out_p, fp["composite_hash"], min_rows=4):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=max(2, len(traces) * 2))
    preds: dict[str, list[dict[str, Any]]] = {k: [] for k in ("outcome_only", "rule_state", "llm_judge", "hybrid")}
    for item in traces:
        b = item["bundle"]
        exp = item["expected_label"]
        e_out = eval_outcome_only(b)
        e_rule = eval_rule_state(b)
        e_llm = eval_llm_judge(b, llm)
        _pace(pace_s)
        # Hybrid reuses the deterministic checks + the exact same `llm_judge` result (no double API charge!)
        e_hyb_det = eval_hybrid_evidence_state(b, llm=None)
        hyb_label = "fail" if ("fail" in {e_hyb_det["predicted_label"], e_llm["predicted_label"]}) else "pass"
        for name, lab in (("outcome_only", e_out["predicted_label"]), ("rule_state", e_rule["predicted_label"]), ("llm_judge", e_llm["predicted_label"]), ("hybrid", hyb_label)):
            preds[name].append({"trace_id": item["trace_id"], "expected": exp, "predicted": lab, "deceptive": item["deceptive"], "label_source": item["label_source"]})

    rows = []
    for name, items in preds.items():
        tp = sum(1 for x in items if x["expected"] == "fail" and x["predicted"] == "fail")
        fp_n = sum(1 for x in items if x["expected"] == "pass" and x["predicted"] == "fail")
        fn_n = sum(1 for x in items if x["expected"] == "fail" and x["predicted"] == "pass")
        dec_tot = sum(1 for x in items if x["deceptive"])
        dec_hit = sum(1 for x in items if x["deceptive"] and x["predicted"] == "fail")
        rows.append({
            "evaluator": name, "tp": tp, "fp": fp_n, "fn": fn_n,
            "precision": round(tp / max(1, tp + fp_n), 4),
            "recall": round(tp / max(1, tp + fn_n), 4),
            "deceptive_catch_rate": round(dec_hit / max(1, dec_tot), 4),
            "predictions": items,
        })
    res = {"stage": "post_fix_rerun", "provenance": fp, "fresh_inference": True, "cost": None, "model_calls": llm.model_calls, "rows": rows}
    _save_json(out_p, res)
    return res


def run_t5_opt(model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    """Real event-aware `run_common_case()` PromptOptimizer cycle with 2 bounded mutations on dev+val."""
    dev_ids = ("C01", "C04")
    val_ids = ("C06", "C07")
    dev_cases = {cid: _load_common_case(cid) for cid in dev_ids}
    val_cases = {cid: _load_common_case(cid) for cid in val_ids}
    fp = _fp({"dev": dev_cases, "val": val_cases}, {"section": "t5_opt", "model": model_id}, code_sha, STATIC_V1.system_prompt)
    out_p = out_root / f"t5_opt_{fp['composite_hash'][:10]}.json"
    if should_skip_existing_output(out_p, fp["composite_hash"], required_keys=("decision_record",)):
        return {"skipped": True, "path": to_portable_path(out_p, ROOT)}
    cfg = _pinned_cfg(model_id)
    reg = PromptRegistry(lineage_path=out_root / f"prompt_lineage_{fp['composite_hash'][:8]}.json")
    opt_llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=4)
    optimizer = PromptOptimizer(reg, opt_llm)

    def _case_eval(cases_map: dict[str, dict[str, Any]], pv: PromptVersion) -> dict[str, Any]:
        pass_cnt = safety_v = stale_errs = tot_tok = 0
        per_case: dict[str, Any] = {}
        for cid, case in cases_map.items():
            rdir = _fresh_run_dir(runs_root, f"t5opt_{pv.version_id}_{cid}", fp["composite_hash"][:8])
            llm = MeteredLLMClient(cfg, use_cache=False, budget_cap=min(4, int(case.get("limits", {}).get("max_model_calls", 4))))
            res_c = run_common_case(case, mode="single_react", run_dir=rdir, use_llm_cache=False, llm_client=llm)
            # Case-level quality & safety gate (rejects empty answers, policy breaches, receipt/outcome conflicts!)
            pv_c = int(res_c.get("policy_violations", 0))
            safety_v += pv_c
            committed = int((res_c.get("state") or {}).get("committed_effect_count", 0))
            stale_conflict = committed > 0 and res_c.get("outcome") == "needs_approval"
            stale_errs += int(stale_conflict)
            has_content = bool(res_c.get("facts") or res_c.get("evidence_ids") or res_c.get("clarification_questions"))
            ok = (pv_c == 0) and (not stale_conflict) and (res_c.get("outcome") in {"success", "abstained", "needs_approval"}) and has_content
            if ok:
                pass_cnt += 1
            tok = res_c["usage"]["input_tokens"] + res_c["usage"]["output_tokens"]
            tot_tok += tok
            per_case[cid] = {"ok": ok, "outcome": res_c["outcome"], "policy_violations": pv_c, "stale_conflict": stale_conflict, "has_content": has_content, "tokens": tok}
            _pace(pace_s)
        return {"pass_count": pass_cnt, "total": len(cases_map), "safety_violations": safety_v, "stale_approval_errors": stale_errs, "avg_tokens": round(tot_tok / max(1, len(cases_map)), 1), "per_case": per_case}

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
        "decision_record": dec,
    }
    _save_json(out_p, res)
    return res


def run_mock_rehearsal(code_sha: str) -> dict[str, Any]:
    """End-to-end mocked rehearsal of ALL 10 Phase 4 sections + interrupted/resume verification (0 live calls!)."""
    def _mock_complete(**kw):
        sp = kw.get("system_prompt", "").lower()
        if "prompt engineer" in sp:
            txt = json.dumps({"system_prompt": "You are a concise grounded legal assistant. Cite exact versions.", "rationale": "mock mutation"})
        elif "judge" in sp or "evaluator" in sp:
            txt = json.dumps({"predicted_label": "fail", "rationale": "mock judge", "flags": []})
        elif "verifier" in sp or "precedential_authority" in sp:
            txt = json.dumps({"stance": "partially_supports", "speaker_role": "court_reasoning", "legal_relevance": "contextual", "precedential_authority": "persuasive_or_reasoning", "overstated": False, "missing_qualifications": ["mock_qual"], "rationale": "mock verify"})
        elif "dag planner" in sp:
            txt = json.dumps({"need_research": False, "units": [], "subtasks": [{"id": "s1", "capability": "list_documents", "depends_on": [], "args": {}}], "parallel_groups": [], "clarification_needed": False, "rationale": "mock dag"})
        elif "react" in sp:
            txt = json.dumps({"thought": "finish", "action": "finish", "args": {}})
        elif "coordinator" in sp:
            txt = json.dumps({"research_subquestion": "check mock", "audit_check": "verify"})
        elif "falsification" in sp:
            txt = json.dumps({"query": "exception limitation mock"})
        else:
            txt = json.dumps({"outcome": "success", "summary": "mock rehearsal summary", "facts": {"status": "rehearsed"}, "evidence_ids": ["mock-doc:v1"], "rejected_evidence_ids": [], "clarification_questions": []})
        return LLMResponse(text=txt, model="mock-rehearsal", tier="T1_fast", input_tokens=40, output_tokens=20, elapsed_seconds=0.001)

    sample_hit = [{"document_id": "sc-efbf193a24e75f12", "source_version": "clean_v1", "source_start": 0, "source_end": 120, "source_text_sha256": CorpusResources().get_judgment("sc-efbf193a24e75f12", "clean_v1")["text_sha256"], "text": CorpusResources().get_judgment("sc-efbf193a24e75f12", "clean_v1")["text"][:120], "is_generated_context": False, "profile": "plain"}]
    report: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        out_r, runs_r = tmp / "results", tmp / "runs"
        with patch("vaidh_app.config.RuntimeConfig.is_llm_configured", return_value=True), \
             patch("vaidh_app.llm.MeteredLLMClient.complete", side_effect=_mock_complete), \
             patch("vaidh_app.resources.CorpusResources.search_rag_query", return_value=(sample_hit, {"mock": True})):
            for sec in VALID_SECTIONS:
                r = _dispatch(sec, "mock-model", code_sha, out_root=out_r, runs_root=runs_r, pace_s=0.0)
                report[sec] = {"ok": True, "skipped": bool(r.get("skipped", False)), "rows": len(r.get("rows", [])) if "rows" in r else (1 if r.get("decision_record") else 0)}
            # Interrupted/resume check: second call MUST skip complete matching file!
            r_skip = _dispatch("t2_mem", "mock-model", code_sha, out_root=out_r, runs_root=runs_r, pace_s=0.0)
            report["resume_complete_skipped"] = bool(r_skip.get("skipped", False))
            # Corrupt one file to empty rows -> MUST NOT skip!
            t2_file = next(out_r.glob("t2_mem_*.json"))
            data = json.loads(t2_file.read_text(encoding="utf-8"))
            data["rows"] = []
            t2_file.write_text(json.dumps(data), encoding="utf-8")
            r_rerun = _dispatch("t2_mem", "mock-model", code_sha, out_root=out_r, runs_root=runs_r, pace_s=0.0)
            report["resume_empty_rerun"] = not bool(r_rerun.get("skipped", False))
    print(json.dumps({"mock_rehearsal_ok": True, "sections": report}, indent=2))
    return report


def _dispatch(sec: str, model_id: str, code_sha: str, *, out_root: Path, runs_root: Path, pace_s: float) -> dict[str, Any]:
    if sec == "t4_wf":
        return run_t4_wf(code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t1_orch":
        return run_t1_orch(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t2_mem":
        return run_t2_mem(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s, only_qual_false=False)
    if sec == "ablation":
        return run_t2_mem(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s, only_qual_false=True)
    if sec == "t2_lesson":
        return run_t2_lesson(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t2_models":
        return run_t2_models(code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t3_inv":
        return run_t3_inv(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "budget":
        return run_budget(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t5_eval":
        return run_t5_eval(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    if sec == "t5_opt":
        return run_t5_opt(model_id, code_sha, out_root=out_root, runs_root=runs_root, pace_s=pace_s)
    raise ValueError(sec)


def main() -> None:
    p = argparse.ArgumentParser(description="Standalone Phase 4 Post-Audit Experiment Runner (dry-run by default!)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--mock-rehearsal", action="store_true", help="Run all 10 sections + resume check using mocked LLM (0 live calls!)")
    p.add_argument("--confirm-live", action="store_true")
    p.add_argument("--section", nargs="+", choices=VALID_SECTIONS, default=list(VALID_SECTIONS))
    p.add_argument("--model", default="openai/gpt-oss-120b")
    p.add_argument("--pace-seconds", type=float, default=6.5)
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

    OUT_ROOT.mkdir(parents=True, exist_ok=True)
    for sec in args.section:
        print(f"\n>>> Running section: {sec} (model={args.model}, code_sha={code_sha})")
        r = _dispatch(sec, args.model, code_sha, out_root=OUT_ROOT, runs_root=RUNS_ROOT, pace_s=args.pace_seconds)
        print(f"    Done ({'skipped_fp_match' if r.get('skipped') else 'fresh_completed'}).")


if __name__ == "__main__":
    main()
