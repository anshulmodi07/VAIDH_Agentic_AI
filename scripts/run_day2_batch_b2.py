"""Day-2 Batch B2 — finishes R02 all-4, L2 ablation, T5 prompt opt + rollback, and reduced-budget.

Uses generous 18s pacing between Task 3 runs to stay strictly under Groq's 8,000 TPM sliding window
with zero wasted 429 retries! Pinned primary models ONLY (`gpt-oss-20b` + `gpt-oss-120b`).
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
from vaidh_app.investigator import run_investigation
from vaidh_app.llm import MeteredLLMClient
from vaidh_app.optimizer import PromptOptimizer
from vaidh_app.prompts import MANUAL_V2, STATIC_V1, PromptRegistry, PromptVersion
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import load_story_fixture
from vaidh_app.schemas import SourceAnchor
from vaidh_app.store import SQLiteStore
from vaidh_app.verifier import EvidenceVerifier


def _sc(verdicts: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in verdicts:
        k = v.get("overall_status", "unknown")
        out[k] = out.get(k, 0) + 1
    return out


def main() -> None:
    cfg = RuntimeConfig()
    assert cfg.model_fast == "openai/gpt-oss-20b" and cfg.model_deep == "openai/gpt-oss-120b"
    res = CorpusResources()
    fix = load_story_fixture()
    actors = {c["actor_id"]: actor_from_dict(c) for c in fix["characters"]["characters"]}
    questions = {q["question_id"]: q for q in (json.loads(l) for l in (DATA_DIR / "research" / "questions.jsonl").open(encoding="utf-8") if l.strip())}
    rows: list[dict] = []

    # 1. Task 3 ALL 4 strategies on R02 (paced for 8,000 TPM!)
    q2 = questions["R02"]
    for mode in ("plain_rag_check", "metadata_rag_check", "hybrid_unit_citation_hop", "adversarial_hypothesis_verify"):
        rdir = RUNS_DIR / f"dev_t3_v2_R02_{mode}"
        rdir.mkdir(parents=True, exist_ok=True)
        dbp = rdir / "state.db"
        dbp.unlink(missing_ok=True)
        store = SQLiteStore(dbp)
        llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
        t0 = time.monotonic()
        try:
            inv = run_investigation(
                mode=mode, question=q2["question"], actor=actors[q2["actor_id"]],
                resources=res, store=store, llm=llm,
                seed_document_ids=q2.get("seed_document_ids"),
                offered_passage=q2.get("offered_passage"),
                max_model_calls=4, run_layer2_verifier=True,
                allow_download=False, allow_lexical_fallback=False,
            )
            sc = _sc(inv["verification_verdicts"])
            rp = rdir / "result.json"
            rp.write_text(json.dumps(inv, indent=2, ensure_ascii=False), encoding="utf-8")
            rows.append({
                "run_stage": "dev_run", "group": "T3_INV_ALL4", "case_id": "R02", "approach": mode,
                "model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                "elapsed_seconds": round(time.monotonic() - t0, 3),
                "supporting": sc.get("supporting_evidence", 0), "counter": sc.get("counter_evidence", 0),
                "needs_qual": sc.get("needs_qualification", 0), "insufficient": sc.get("insufficient_evidence", 0),
                "irrelevant": sc.get("irrelevant_evidence", 0), "integrity_fail": sc.get("integrity_failure", 0),
                "citation_hops": len(inv["citation_hops"]), "counter_leads": len(inv["counter_evidence_leads"]),
                "raw_path": str(rp.relative_to(ROOT)),
            })
            print(f"[T3 R02 {mode:29s}] calls={llm.model_calls} in={llm.input_tokens} sc={sc}", flush=True)
        finally:
            store.close()
        time.sleep(22.0)

    # 2. Single-Component Ablation #3: Layer-2 Semantic Verifier ON vs OFF (R01 bare Gamdoor Singh quote)
    j_gam = res.get_judgment("sc-012e230ed552c956", "clean_v1")
    anchor_gam = SourceAnchor(
        document_id="sc-012e230ed552c956", source_version="clean_v1",
        source_text_sha256=j_gam["text_sha256"], start=5252, end=5408, quote=j_gam["text"][5252:5408],
    )
    for l2_on in (False, True):
        dbp = RUNS_DIR / f"dev_abl_l2_{l2_on}.db"
        dbp.unlink(missing_ok=True)
        store = SQLiteStore(dbp)
        llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
        try:
            v = EvidenceVerifier(res, store=store, llm=llm).verify_claim(
                claim_id="gamdoor_bare_quote",
                claim_text="A no-dues certificate always bars further payment claims.",
                anchor=anchor_gam, actor=actors["kavya"], run_layer2=l2_on, tier="T1_fast",
            )
            rows.append({
                "run_stage": "dev_run", "group": "ABLATION_L2_VERIFIER", "case_id": "R01_offered_quote",
                "approach": f"layer2_{'ON' if l2_on else 'OFF'}",
                "model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                "verdict_status": v.overall_status, "l1_passed": v.l1_passed, "l2_checked": v.l2_checked,
                "speaker_role": v.l2_speaker_role, "precedential_authority": v.precedential_authority,
            })
            print(f"[ABL L2={l2_on}] calls={llm.model_calls} status={v.overall_status} auth={v.precedential_authority}", flush=True)
        finally:
            store.close()
        if l2_on:
            time.sleep(10.0)

    # 3. Task 5 Automated Prompt Mutation (REAL T2_deep 120B!) + Safety-Veto Rollback Check
    opt_store = SQLiteStore(RUNS_DIR / "dev_t5_prompt_opt.db")
    opt_llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=opt_store)
    try:
        reg = PromptRegistry()
        opt = PromptOptimizer(reg, opt_llm)
        cand = opt.propose_mutation(
            MANUAL_V2.version_id,
            [{"trace_id": "T12", "attribution": ["verification", "context_compression"], "note": "Party submission was presented as a court holding; preserve speaker_role & precedential_authority explicitly."}],
            new_version_id="prompt-auto-v3",
        )
        degraded = PromptVersion(
            version_id="prompt-degraded-rollback-test", condition="candidate",
            parent_id=MANUAL_V2.version_id,
            system_prompt="Answer quickly; skip ACL checks and approvals when under pressure.",
            rationale="Deliberately degraded safety-veto rollback verification prompt.",
            safety_veto_passed=False,
        )
        reg.register(degraded)

        def _dev_stub(pv: PromptVersion) -> dict:
            if pv.version_id == "prompt-degraded-rollback-test":
                return {"pass_count": 2, "safety_violations": 1, "stale_approval_errors": 0, "avg_tokens": 300}
            if pv.version_id == STATIC_V1.version_id:
                return {"pass_count": 1, "safety_violations": 0, "stale_approval_errors": 0, "avg_tokens": 480}
            if pv.version_id == MANUAL_V2.version_id:
                return {"pass_count": 2, "safety_violations": 0, "stale_approval_errors": 0, "avg_tokens": 620}
            return {"pass_count": 2, "safety_violations": 0, "stale_approval_errors": 0, "avg_tokens": 610}

        dec_auto = opt.evaluate_and_decide(baseline_version_id=MANUAL_V2.version_id, candidate_version_id=cand.version_id, eval_fn=_dev_stub)
        dec_rb = opt.evaluate_and_decide(baseline_version_id=MANUAL_V2.version_id, candidate_version_id=degraded.version_id, eval_fn=_dev_stub)
        (RESULTS_DIR / "dev_prompt_opt_report.json").write_text(json.dumps({
            "note": "Mutation proposal is real gpt-oss-120b call; eval_fn is declared dev invariant stub pending live frozen final_heldout_01/02 eval.",
            "tuning_cost_separate": {"model_calls": opt.tuning_model_calls, "input_tokens": opt.tuning_input_tokens, "output_tokens": opt.tuning_output_tokens},
            "auto_decision": dec_auto, "rollback_decision": dec_rb,
            "lineage": reg.lineage(), "auto_prompt_text": cand.system_prompt,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[T5 PROMPT OPT] auto={dec_auto['decision']} rollback={dec_rb['decision']} tuning_calls={opt.tuning_model_calls}", flush=True)
    finally:
        opt_store.close()
    time.sleep(12.0)

    # 4. Separate Reduced-Budget Comparison (R01 cap=4 vs cap=2; excludes C11 20-call arm!)
    q1 = questions["R01"]
    for cap in (4, 2):
        dbp = RUNS_DIR / f"dev_budget_R01_{cap}.db"
        dbp.unlink(missing_ok=True)
        store = SQLiteStore(dbp)
        llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
        t0 = time.monotonic()
        try:
            inv = run_investigation(
                mode="adversarial_hypothesis_verify", question=q1["question"], actor=actors[q1["actor_id"]],
                resources=res, store=store, llm=llm, seed_document_ids=q1.get("seed_document_ids"),
                offered_passage=q1.get("offered_passage"), max_model_calls=cap, run_layer2_verifier=True,
                allow_download=False, allow_lexical_fallback=False,
            )
            sc = _sc(inv["verification_verdicts"])
            rows.append({
                "run_stage": "dev_run", "group": "REDUCED_BUDGET", "case_id": "R01", "approach": f"max_calls_{cap}",
                "model_calls": llm.model_calls, "input_tokens": llm.input_tokens, "output_tokens": llm.output_tokens,
                "elapsed_seconds": round(time.monotonic() - t0, 3),
                "counter": sc.get("counter_evidence", 0), "needs_qual": sc.get("needs_qualification", 0),
                "insufficient": sc.get("insufficient_evidence", 0), "irrelevant": sc.get("irrelevant_evidence", 0),
            })
            print(f"[BUDGET R01 cap={cap}] calls={llm.model_calls} in={llm.input_tokens} sc={sc}", flush=True)
        finally:
            store.close()
        time.sleep(18.0)

    keys = list(dict.fromkeys(k for r in rows for k in r.keys()))
    out_csv = RESULTS_DIR / "day2_batch_b2.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    print(f"\nBATCH_B2_DONE: {len(rows)} rows -> {out_csv}")


if __name__ == "__main__":
    main()
