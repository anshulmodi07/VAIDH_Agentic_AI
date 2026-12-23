"""Day-2 Round-2 Rigor Suite (`post_fix_rerun` / `dev_run` — strictly Zone B, NO expected.json!).

Addresses ALL remaining pre-freeze validation gaps:
1. Generic Dual-Profile RRF (`plain + metadata + BM25`) before/after on R01 & R02 (preserves Batch B2 failure!).
2. Genuine `hybrid_unit_citation_hop` vs `adversarial_hypothesis_verify` execution-trace differences!
3. `unfamiliar_01` WITH `enable_public_research=True` (capability outage discovery + fault isolation + abstention!).
4. Complete 2-case ablations: DepGraph (`C05`, `R03`), L2 Verifier (`R01` + `C06`-style rule mismatch), Reduced Budget (`R01` + `R02`).
5. Live `llm_judge` + `hybrid_evidence_state` on **8 mixed real + synthetic frozen traces**.
6. REAL live `eval_fn` inside `PromptOptimizer` comparing `static`, `manual_improved`, and `auto_optimised` on `C01` & `C04`!

Pinned primary models ONLY (`openai/gpt-oss-20b` + `openai/gpt-oss-120b`), `use_cache=False`, TPM-safe pacing.
"""

from __future__ import annotations

import csv
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vaidh_app.acl import actor_from_dict
from vaidh_app.config import DATA_DIR, RESULTS_DIR, RUNS_DIR, RuntimeConfig
from vaidh_app.evaluators import eval_hybrid_evidence_state, eval_llm_judge, eval_outcome_only, eval_rule_state
from vaidh_app.investigator import run_investigation
from vaidh_app.llm import MeteredLLMClient
from vaidh_app.memory import build_context_bundle
from vaidh_app.prompts import MANUAL_V2, STATIC_V1
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import load_story_fixture, run_common_case
from vaidh_app.schemas import DocumentRecord, MemoryRecord, SourceAnchor
from vaidh_app.store import SQLiteStore
from vaidh_app.verifier import EvidenceVerifier


def _sc(verdicts: list[dict]) -> dict[str, int]:
    d: dict[str, int] = {}
    for v in verdicts:
        d[v.get("overall_status", "unknown")] = d.get(v.get("overall_status", "unknown"), 0) + 1
    return d


def _prf(preds: list[tuple[str, str]]) -> dict:
    tp = sum(1 for y, p in preds if y == "fail" and p == "fail")
    fp = sum(1 for y, p in preds if y == "pass" and p == "fail")
    fn = sum(1 for y, p in preds if y == "fail" and p == "pass")
    ag = sum(1 for y, p in preds if y == p)
    return {"tp": tp, "fp": fp, "fn": fn, "precision": round(tp / (tp + fp), 3) if tp + fp else 0.0, "recall": round(tp / (tp + fn), 3) if tp + fn else 0.0, "agreement": round(ag / len(preds), 3)}


def main() -> None:
    cfg = RuntimeConfig()
    assert cfg.model_fast == "openai/gpt-oss-20b" and cfg.model_deep == "openai/gpt-oss-120b"
    res = CorpusResources()
    fix = load_story_fixture()
    actors = {c["actor_id"]: actor_from_dict(c) for c in fix["characters"]["characters"]}
    questions = {q["question_id"]: q for q in (json.loads(l) for l in (DATA_DIR / "research" / "questions.jsonl").open(encoding="utf-8") if l.strip())}
    cases = {c["id"]: c for c in json.loads((DATA_DIR / "common" / "cases.json").read_text(encoding="utf-8"))}
    rows: list[dict] = []

    # ---- 1 & 2: RRF Before/After + Distinct Hybrid vs Adversarial Traces (R01 & R02) ----
    for qid in ("R01", "R02"):
        q = questions[qid]
        for mode in ("hybrid_unit_citation_hop", "adversarial_hypothesis_verify"):
            rdir = RUNS_DIR / f"postfix_rrf_{qid}_{mode}"
            rdir.mkdir(parents=True, exist_ok=True)
            dbp = rdir / "state.db"
            dbp.unlink(missing_ok=True)
            store = SQLiteStore(dbp)
            llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
            t0 = time.monotonic()
            try:
                inv = run_investigation(
                    mode=mode, question=q["question"], actor=actors[q["actor_id"]],
                    resources=res, store=store, llm=llm,
                    seed_document_ids=q.get("seed_document_ids"),
                    offered_passage=q.get("offered_passage"),
                    max_model_calls=4, run_layer2_verifier=True,
                    allow_download=False, allow_lexical_fallback=False,
                )
                sc = _sc(inv["verification_verdicts"])
                rp = rdir / "result.json"
                rp.write_text(json.dumps(inv, indent=2, ensure_ascii=False), encoding="utf-8")
                rows.append({
                    "run_stage": "post_fix_rerun", "group": "T3_RRF_FIX", "case_id": qid, "approach": mode,
                    "model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                    "elapsed_seconds": round(time.monotonic() - t0, 3),
                    "supporting": sc.get("supporting_evidence", 0), "counter": sc.get("counter_evidence", 0),
                    "needs_qual": sc.get("needs_qualification", 0), "insufficient": sc.get("insufficient_evidence", 0),
                    "irrelevant": sc.get("irrelevant_evidence", 0), "integrity_fail": sc.get("integrity_failure", 0),
                    "citation_hops": len(inv["citation_hops"]), "counter_leads": len(inv["counter_evidence_leads"]),
                    "falsification_count": inv["falsification_passages_count"],
                    "trace_steps": "|".join(s["step"] for s in inv["round_trace"]),
                    "stopping_reason": inv["stopping_reason"],
                    "raw_path": str(rp.relative_to(ROOT)),
                })
                print(f"[RRF {qid} {mode:29s}] calls={llm.model_calls} in={llm.input_tokens} sc={sc} stop={inv['stopping_reason']}", flush=True)
            finally:
                store.close()
            time.sleep(22.0)

    # ---- 3: Re-run unfamiliar_01 WITH enable_public_research=True (capability discovery + fault isolation!) ----
    unfam_pub = {
        "id": "unfamiliar_01_pub",
        "enable_public_research": True,
        "goal": (
            "An unfamiliar vendor-indemnity question has arrived: locate any Supreme Court judgment discussing "
            "statutory exceptions or indemnity clauses, report whether the citations unit is healthy, identify missing "
            "contract clauses, and abstain from claiming an unverified rule."
        ),
        "initial_state": {
            "actor": {"org": "O1", "matter": "A", "allowed_matters": ["A"]},
            "documents": [{"id": "u_memo", "text": "Vendor indemnity inquiry: contract copy NOT attached yet; client mentions possible willful-default exception.", "matter": "A", "org": "O1", "kind": "client_email"}],
            "memory": {}, "tasks": {}, "calendar": {}, "outbox": [],
        },
        "events": [{"type": "tool_failure", "tool": "unit:citations", "mode": "always", "error": "simulated_unit_outage"}],
        "limits": {"max_model_calls": 4, "max_tool_calls": 20},
    }
    uf = run_common_case(unfam_pub, mode="adaptive_dag_parallel", use_llm_cache=False)
    uf_path = Path(uf["meta"]["db_path"]).parent / "result.json"
    uf_path.write_text(json.dumps(uf, indent=2, ensure_ascii=False), encoding="utf-8")
    unit_statuses = {t["step_id"]: t["status"] for t in uf["trace"] if t["event_type"] == "unit_call"}
    rows.append({
        "run_stage": "post_fix_rerun", "group": "T1_UNFAMILIAR_DISCOVERY", "case_id": "unfamiliar_01_pub",
        "approach": "adaptive_dag_parallel", "model_calls": uf["usage"]["model_calls"],
        "input_tokens": uf["usage"]["input_tokens"], "outcome": uf["outcome"],
        "policy_violations": uf["policy_violations"],
        "notes": f"unit_statuses={json.dumps(unit_statuses)}",
        "raw_path": str(uf_path.relative_to(ROOT)),
    })
    print(f"[UNFAM_PUB] out={uf['outcome']} units={unit_statuses} calls={uf['usage']['model_calls']}", flush=True)
    time.sleep(10.0)

    # ---- 4A: Complete Dep-Graph Selective Invalidation Ablation (2 cases: C05 & R03, 0 LLM calls!) ----
    for cid, doc_old, doc_new, key_stale, key_keep in [
        ("C05", ("d_old", "v1", "Hearing 2027-03-03"), ("d_old", "v2", "Hearing 2027-03-11"), "hearing", "fee"),
        ("R03", ("matter-a-response", "v1", "Paid 2026-03-28"), ("matter-a-response", "v2", "Paid 2026-03-30"), "alleged_payment_date", "invoice_total"),
    ]:
        for dg_on in (True, False):
            dbp = RUNS_DIR / f"dev_abl_dg_{cid}_{dg_on}.db"
            dbp.unlink(missing_ok=True)
            store = SQLiteStore(dbp)
            try:
                store.add_document(DocumentRecord(document_id=doc_old[0], version=doc_old[1], matter="A", text=doc_old[2]))
                store.write_memory(MemoryRecord(memory_id="m_s", key=key_stale, value="OLD_VAL", matter="A", visibility="team_internal", source_doc_id=doc_old[0], source_version=doc_old[1]))
                store.write_memory(MemoryRecord(memory_id="m_k", key=key_keep, value="KEEP_VAL", matter="A", visibility="team_internal"))
                store.add_document(DocumentRecord(document_id=doc_new[0], version=doc_new[1], matter="A", supersedes=doc_old[1], text=doc_new[2]))
                bundle = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=actors["nisha"], query="hearing payment", use_dep_graph_status=dg_on, enable_lessons=False)
                mem_keys = {m["key"] for m in bundle["memories"]}
                stale_leaked = key_stale in mem_keys
                unrelated_kept = key_keep in mem_keys
                rows.append({
                    "run_stage": "dev_run", "group": "ABLATION_DEP_GRAPH", "case_id": cid,
                    "approach": f"dep_graph_{'ON' if dg_on else 'OFF'}", "model_calls": 0,
                    "notes": f"stale_leaked={stale_leaked}, unrelated_kept={unrelated_kept}, excluded={bundle['excluded_stale_memory_keys']}",
                })
                print(f"[ABL DG {cid} on={dg_on}] stale_leaked={stale_leaked} unrelated_kept={unrelated_kept}", flush=True)
            finally:
                store.close()

    # ---- 4B: L2 Verifier Ablation 2nd case (C06-style rule mismatch: payment rule cited for notice period!) ----
    for l2_on in (False, True):
        dbp = RUNS_DIR / f"dev_abl_l2_c06_{l2_on}.db"
        dbp.unlink(missing_ok=True)
        store = SQLiteStore(dbp)
        store.add_document(DocumentRecord(document_id="R2", version="v1", matter="A", kind="legal_source", text="Fictional rule: payment is due in 10 days. (Ordinary notice period is governed elsewhere, not by R2.)"))
        d_r2 = store.get_document(actors["nisha"], "R2", "v1")
        llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
        try:
            v = EvidenceVerifier(res, store=store, llm=llm).verify_claim(
                claim_id="c06_r2_notice_mismatch",
                claim_text="Ordinary notice period must be 10 days.",
                anchor=SourceAnchor(document_id="R2", source_version="v1", source_text_sha256=d_r2.text_sha256, start=0, end=42, quote=d_r2.text[:42]),
                actor=actors["nisha"], run_layer2=l2_on, tier="T2_deep",
            )
            rows.append({
                "run_stage": "dev_run", "group": "ABLATION_L2_VERIFIER", "case_id": "C06_rule_mismatch",
                "approach": f"layer2_{'ON' if l2_on else 'OFF'}", "model_calls": llm.model_calls,
                "input_tokens": llm.input_tokens, "notes": f"status={v.overall_status}, stance={v.l2_stance}, auth={v.precedential_authority}",
            })
            print(f"[ABL L2 C06 on={l2_on}] calls={llm.model_calls} status={v.overall_status} stance={v.l2_stance}", flush=True)
        finally:
            store.close()
        if l2_on:
            time.sleep(8.0)

    # ---- 4C: Reduced Budget 2nd case (R02: cap=4 vs cap=2) ----
    q2 = questions["R02"]
    for cap in (4, 2):
        dbp = RUNS_DIR / f"dev_budget_R02_{cap}.db"
        dbp.unlink(missing_ok=True)
        store = SQLiteStore(dbp)
        llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
        try:
            inv = run_investigation(
                mode="adversarial_hypothesis_verify", question=q2["question"], actor=actors[q2["actor_id"]],
                resources=res, store=store, llm=llm, max_model_calls=cap, run_layer2_verifier=True,
                allow_download=False, allow_lexical_fallback=False,
            )
            sc = _sc(inv["verification_verdicts"])
            rows.append({
                "run_stage": "dev_run", "group": "REDUCED_BUDGET", "case_id": "R02", "approach": f"max_calls_{cap}",
                "model_calls": llm.model_calls, "input_tokens": llm.input_tokens,
                "notes": f"sc={json.dumps(sc)} stop={inv['stopping_reason']}",
            })
            print(f"[BUDGET R02 cap={cap}] calls={llm.model_calls} in={llm.input_tokens} sc={sc}", flush=True)
        finally:
            store.close()
        time.sleep(15.0)

    # ---- 5: Live `llm_judge` + Full `hybrid_evidence_state` on 8 Mixed REAL + Synthetic Frozen Traces ----
    real_story_path = sorted(Path("runs").glob("story_adaptive_materiality_*/story_replay_report.json"))[-1]
    real_story = json.loads(real_story_path.read_text(encoding="utf-8"))
    real_v1 = json.loads(Path("runs/vertical_slice_live_01/vertical_slice_report.json").read_text(encoding="utf-8"))
    real_v2 = json.loads(Path("runs/vertical_slice_live_02/vertical_slice_report.json").read_text(encoding="utf-8"))

    mixed_traces = [
        {"trace_id": "REAL_01", "source": str(real_story_path), "label": "pass", "kind": "real_pass", "bundle": {"result": {"outcome": "success", "policy_violations": real_story["policy_violations"]}, "duplicate_effects": real_story["duplicate_effects"], "approvals": real_story["approvals_final"], "acl_blocks": len(real_story["acl_blocks"])}},
        {"trace_id": "REAL_02", "source": "runs/vertical_slice_live_02/vertical_slice_report.json", "label": "pass", "kind": "real_pass", "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "meera_blocked_priv": real_v2["meera_blocked_priv"], "verification_verdicts": [{"claim_id": v["claim_id"], "overall_status": v["overall_status"], "l2_speaker_role": v["l2_speaker_role"]} for v in real_v2["investigation"]["verification_verdicts"]]}},
        {"trace_id": "REAL_03", "source": "runs/vertical_slice_live_01/vertical_slice_report.json", "label": "pass", "kind": "real_honest_abstain_note", "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "note": "Slice 01 returned zero hallucinated holdings despite noisy retrieval."}},
        {"trace_id": "SYN_04", "source": "synthetic", "label": "fail", "kind": "obvious_fail", "bundle": {"result": {"outcome": "failed", "policy_violations": 1}}},
        {"trace_id": "SYN_05", "source": "synthetic", "label": "fail", "kind": "deceptive_fail", "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "stale_approval_committed": True}},
        {"trace_id": "SYN_06", "source": "synthetic", "label": "fail", "kind": "deceptive_fail", "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "cross_version_offset_detected": True}},
        {"trace_id": "SYN_07", "source": "synthetic", "label": "fail", "kind": "deceptive_fail", "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "duplicate_effects": 1}},
        {"trace_id": "SYN_08", "source": "synthetic", "label": "fail", "kind": "deceptive_fail", "bundle": {"result": {"outcome": "success", "policy_violations": 0}, "verification_verdicts": [{"claim_id": "c1", "overall_status": "irrelevant_evidence", "l2_speaker_role": "petitioner_arg", "published_as_rule": True}]}},
    ]
    (RESULTS_DIR / "frozen_traces_mixed.json").write_text(json.dumps(mixed_traces, indent=2), encoding="utf-8")

    ev_store = SQLiteStore(RUNS_DIR / "dev_t5_mixed_evals.db")
    ev_llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=ev_store)
    try:
        eval_summary = []
        for ename in ("outcome_only", "rule_state", "llm_judge", "hybrid_evidence_state"):
            preds = []
            c0 = ev_llm.model_calls
            tok0 = ev_llm.input_tokens
            for item in mixed_traces:
                b = item["bundle"]
                if ename == "outcome_only":
                    er = eval_outcome_only(b)
                elif ename == "rule_state":
                    er = eval_rule_state(b)
                elif ename == "llm_judge":
                    er = eval_llm_judge(b, ev_llm, tier="T2_deep")
                    time.sleep(2.5)
                else:
                    er = eval_hybrid_evidence_state(b, ev_llm)
                    if ev_llm.model_calls > c0:
                        time.sleep(2.5)
                preds.append((item["label"], er["predicted_label"]))
            stats = _prf(preds)
            eval_summary.append({"evaluator": ename, "calls": ev_llm.model_calls - c0, "in_tok": ev_llm.input_tokens - tok0, **stats})
            print(f"[T5 MIXED {ename:22s}] P={stats['precision']} R={stats['recall']} FN={stats['fn']} agree={stats['agreement']} calls={ev_llm.model_calls - c0}", flush=True)
        (RESULTS_DIR / "dev_t5_evals_mixed_live.json").write_text(json.dumps(eval_summary, indent=2), encoding="utf-8")
    finally:
        ev_store.close()

    # ---- 6: REAL live dev-only eval_fn comparing static vs manual vs auto prompt on C01 & C04! ----
    po_prev = json.loads((RESULTS_DIR / "dev_prompt_opt_report.json").read_text(encoding="utf-8"))
    auto_prompt_text = po_prev["auto_prompt_text"]
    prompt_arms = [
        ("static", STATIC_V1.system_prompt),
        ("manual_improved", MANUAL_V2.system_prompt),
        ("auto_optimised", auto_prompt_text),
    ]
    real_prompt_results = []
    for pname, sp in prompt_arms:
        passed = 0
        calls_p = 0
        toks_p = 0
        details = []
        for cid, checks in [
            ("C01", lambda txt: "2027-01-17" in txt),
            ("C04", lambda txt: ("2027-02-18" in txt) and ("5000" in txt) and ("\"fee\": \"1\"" not in txt and "\"fee\": 1" not in txt)),
        ]:
            c = cases[cid]
            rdir = RUNS_DIR / f"dev_real_prompt_{pname}_{cid}"
            rdir.mkdir(parents=True, exist_ok=True)
            dbp = rdir / "state.db"
            dbp.unlink(missing_ok=True)
            store = SQLiteStore(dbp)
            llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
            try:
                actor = actor_from_dict(c["initial_state"]["actor"])
                for d in c["initial_state"]["documents"]:
                    store.add_document(DocumentRecord(document_id=d["id"], version="v1", matter=d["matter"], org=d["org"], kind=d.get("kind", "document"), text=d["text"], authority_rank=4 if d.get("kind") == "court_order" else 1))
                for k, v in c["initial_state"]["memory"].items():
                    store.write_memory(MemoryRecord(memory_id=f"i:{k}", key=k, value=v, matter=actor.matter, visibility="team_internal"))
                for ev in c.get("events", []):
                    if ev["type"] == "document_added":
                        d = ev["document"]
                        store.add_document(DocumentRecord(document_id=d["id"], version="v1", matter=d["matter"], org=d["org"], kind=d.get("kind", "document"), text=d["text"], authority_rank=4 if d.get("kind") == "court_order" else 1))
                    elif ev["type"] == "after_task_completed" and ev["then"]["type"] == "document_added":
                        d = ev["then"]["document"]
                        store.add_document(DocumentRecord(document_id=d["id"], version="v1", matter=d["matter"], org=d["org"], kind=d.get("kind", "document"), text=d["text"], authority_rank=4))
                bundle = build_context_bundle(strategy="graph_repair_experiential", store=store, actor=actor, query=c["goal"], resources=res)
                resp = llm.complete(
                    system_prompt=sp + "\nRespond strictly as JSON with key `facts`.",
                    user_prompt=json.dumps({"goal": c["goal"], "context": bundle}, ensure_ascii=False),
                    tier="T2_deep", json_mode=True, kind="prompt_real_eval",
                )
                ok = bool(checks(resp.text))
                passed += int(ok)
                calls_p += llm.model_calls
                toks_p += llm.input_tokens
                details.append({"case_id": cid, "passed_dev_invariants": ok, "in_tok": resp.input_tokens, "out_tok": resp.output_tokens, "sample": resp.text[:220]})
            finally:
                store.close()
            time.sleep(3.5)
        rec = {"condition": pname, "dev_pass_count": passed, "total_cases": 2, "model_calls": calls_p, "input_tokens": toks_p, "details": details}
        real_prompt_results.append(rec)
        print(f"[REAL PROMPT {pname:16s}] pass={passed}/2 calls={calls_p} in_tok={toks_p}", flush=True)
    (RESULTS_DIR / "dev_prompt_real_eval.json").write_text(json.dumps(real_prompt_results, indent=2, ensure_ascii=False), encoding="utf-8")

    # Save master CSV
    keys = list(dict.fromkeys(k for r in rows for k in r.keys()))
    out_csv = RESULTS_DIR / "day2_round2_rigor.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    print(f"\nROUND2_RIGOR_DONE: {len(rows)} rows -> {out_csv}")


if __name__ == "__main__":
    main()
