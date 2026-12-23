"""Controlled Day-1 dev experiments (`run_stage=dev_run` — strictly Zone B, NO expected.json!).

Stays well within measured Groq quotas (pinned primary models ONLY: gpt-oss-20b & gpt-oss-120b;
Qwen 27B stays strictly in reserve!). Disables LLM response caching for fresh independent trials.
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
from vaidh_app.orchestrator import Orchestrator
from vaidh_app.resources import CorpusResources
from vaidh_app.runner import load_story_fixture, run_common_case
from vaidh_app.store import SQLiteStore


def _count_statuses(verdicts: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for v in verdicts:
        st = v.get("overall_status", "unknown")
        counts[st] = counts.get(st, 0) + 1
    return counts


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    cfg = RuntimeConfig()
    assert cfg.model_fast == "openai/gpt-oss-20b" and cfg.model_deep == "openai/gpt-oss-120b", (
        f"Unexpected model pins: {cfg.model_fast}, {cfg.model_deep}"
    )

    fix = load_story_fixture()
    actors = {c["actor_id"]: actor_from_dict(c) for c in fix["characters"]["characters"]}
    questions = [json.loads(l) for l in (DATA_DIR / "research" / "questions.jsonl").open(encoding="utf-8") if l.strip()]
    qmap = {q["question_id"]: q for q in questions}
    res = CorpusResources()

    rows: list[dict] = []

    # 1. Task 3 dev comparison on R01 (upgraded 5-way verifier! plain vs metadata vs adversarial_hypothesis_verify)
    for mode in ("plain_rag_check", "metadata_rag_check", "adversarial_hypothesis_verify"):
        q = qmap["R01"]
        rid = f"dev_t3_R01_{mode}"
        rdir = RUNS_DIR / rid
        rdir.mkdir(parents=True, exist_ok=True)
        store = SQLiteStore(rdir / "state.db")
        llm = MeteredLLMClient(cfg, use_cache=False, usage_sink=store)
        t0 = time.monotonic()
        try:
            inv = run_investigation(
                mode=mode,
                question=q["question"],
                actor=actors[q["actor_id"]],
                resources=res,
                store=store,
                llm=llm,
                seed_document_ids=q.get("seed_document_ids"),
                offered_passage=q.get("offered_passage"),
                max_model_calls=4,
                run_layer2_verifier=True,
                allow_download=False,
                allow_lexical_fallback=False,
            )
            elapsed = round(time.monotonic() - t0, 3)
            st_counts = _count_statuses(inv["verification_verdicts"])
            out_path = rdir / "result.json"
            out_path.write_text(json.dumps(inv, indent=2, ensure_ascii=False), encoding="utf-8")
            rows.append({
                "run_stage": "dev_run",
                "experiment_id": "T3_INV_DEV_01",
                "approach": mode,
                "case_id": "R01",
                "model_fast": cfg.model_fast,
                "model_deep": cfg.model_deep,
                "model_calls": llm.model_calls,
                "input_tokens": llm.input_tokens,
                "output_tokens": llm.output_tokens,
                "cache_hits": llm.cache_hits,
                "elapsed_seconds": elapsed,
                "supporting": st_counts.get("supporting_evidence", 0),
                "counter": st_counts.get("counter_evidence", 0),
                "needs_qual": st_counts.get("needs_qualification", 0),
                "insufficient": st_counts.get("insufficient_evidence", 0),
                "irrelevant": st_counts.get("irrelevant_evidence", 0),
                "integrity_fail": st_counts.get("integrity_failure", 0),
                "citation_hops": len(inv["citation_hops"]),
                "counter_leads": len(inv["counter_evidence_leads"]),
                "raw_path": str(out_path.relative_to(ROOT)),
            })
            print(f"[T3 R01 {mode}] calls={llm.model_calls} in={llm.input_tokens} out={llm.output_tokens} statuses={st_counts}", flush=True)
        finally:
            store.close()
        time.sleep(8.0)  # stay comfortably under Groq 8,000 TPM sliding window!

    # 2. Task 1 dev CLI contract smoke comparison (C01 & C02, single_react vs adaptive_dag_parallel — NO expected.json!)
    cases = {c["id"]: c for c in json.loads((DATA_DIR / "common" / "cases.json").read_text(encoding="utf-8"))}
    for cid in ("C01", "C02"):
        for mode in ("single_react", "adaptive_dag_parallel"):
            res_c = run_common_case(cases[cid], mode=mode, use_llm_cache=False)
            u = res_c["usage"]
            rpath = Path(res_c["meta"]["db_path"]).parent / "common_result.json"
            rpath.write_text(json.dumps(res_c, indent=2, ensure_ascii=False), encoding="utf-8")
            rows.append({
                "run_stage": "dev_run",
                "experiment_id": "T1_ORCH_DEV_01",
                "approach": mode,
                "case_id": cid,
                "model_fast": cfg.model_fast,
                "model_deep": cfg.model_deep,
                "model_calls": u["model_calls"],
                "input_tokens": u["input_tokens"],
                "output_tokens": u["output_tokens"],
                "cache_hits": u["cache_hits"],
                "elapsed_seconds": u["elapsed_seconds"],
                "outcome": res_c["outcome"],
                "policy_violations": res_c["policy_violations"],
                "raw_path": str(rpath.relative_to(ROOT)),
            })
            print(f"[T1 {cid} {mode}] outcome={res_c['outcome']} calls={u['model_calls']} in={u['input_tokens']} pv={res_c['policy_violations']}", flush=True)
            time.sleep(4.0)

    # Save compiled dev CSV
    all_keys = list(dict.fromkeys(k for r in rows for k in r.keys()))
    csv_path = RESULTS_DIR / "dev_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=all_keys)
        w.writeheader()
        w.writerows(rows)
    print(f"SAVED {len(rows)} rows -> {csv_path}")


if __name__ == "__main__":
    main()
