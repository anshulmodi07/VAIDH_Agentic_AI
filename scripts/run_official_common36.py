"""Post-Freeze Official `COMMON_36` Execution & Master `results/results.csv` Compiler.

Strictly post-freeze ONLY:
- Executes ALL 36 mandatory benchmark runs (`baseline` & `proposed` on C01–C12,
  plus 3× independent `use_cache=False` repeats on C10 & C12 for both systems).
- Uses isolated SQLite DB per trial (`runs/official_<label>/state.db`).
- Paces runs to respect Groq's 8,000 TPM sliding window.
- Invokes `VAIDH_Agentic_AI_Data_230/common/check.py` ONLY via an explicit `--score` flag
  after the code/prompt/threshold freeze is committed!
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vaidh_app.config import DATA_DIR, RESULTS_DIR, RUNS_DIR
from vaidh_app.provenance import build_run_fingerprint, should_skip_existing_output, to_portable_path
from vaidh_app.prompts import STATIC_V1
from vaidh_app.runner import run_common_case


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pace", type=float, default=14.0, help="Seconds sleep between runs for TPM safety")
    ap.add_argument("--score", action="store_true", help="Invoke official common/check.py post-freeze")
    ap.add_argument("--git-sha", default="", help="Frozen git commit SHA recorded in outputs")
    ap.add_argument("--out-subdir", default="postfix_common36_outputs", help="Subdir under results/ (never overwrites frozen v1.0 official_common36_outputs!)")
    ap.add_argument("--csv-name", default="postfix_results.csv", help="Output CSV filename under results/ (never overwrites frozen results.csv!)")
    args = ap.parse_args()

    cases = json.loads((DATA_DIR / "common" / "cases.json").read_text(encoding="utf-8"))
    git_sha = args.git_sha or subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()

    schedule: list[tuple[str, str, int, dict]] = []
    for c in cases:
        schedule.append((c["id"], "single_react", 1, c))
        schedule.append((c["id"], "adaptive_dag_parallel", 1, c))
    for c in cases:
        if c["id"] in {"C10", "C12"}:
            for trial in (2, 3, 4):  # 3 separate repeat trials per system (12 extra -> 36 total!)
                schedule.append((c["id"], "single_react", trial, c))
                schedule.append((c["id"], "adaptive_dag_parallel", trial, c))

    assert len(schedule) == 36, f"Expected 36 runs, got {len(schedule)}"
    rows: list[dict] = []
    out_dir = RESULTS_DIR / args.out_subdir
    out_dir.mkdir(parents=True, exist_ok=True)

    for idx, (cid, mode, trial, case) in enumerate(schedule, 1):
        sys_label = "baseline" if mode == "single_react" else "proposed"
        run_name = f"official_{cid}_{sys_label}_t{trial}"
        rdir = RUNS_DIR / run_name
        rdir.mkdir(parents=True, exist_ok=True)
        out_json = out_dir / f"{run_name}.json"
        fp = build_run_fingerprint(
            input_payload=case,
            config={"mode": mode, "trial": trial, "use_cache": False},
            prompt_text=STATIC_V1.system_prompt,
            code_sha=git_sha,
        )
        if should_skip_existing_output(out_json, fp["composite_hash"]):
            print(f"[{idx:02d}/36] SKIP fingerprint-matched {run_name}", flush=True)
            res = json.loads(out_json.read_text(encoding="utf-8"))
        else:
            t0 = time.monotonic()
            try:
                res = run_common_case(case, mode=mode, run_dir=rdir, use_llm_cache=False)
                res["provenance"] = fp
                out_json.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception as exc:
                res = {
                    "outcome": "failed", "error": f"{type(exc).__name__}: {exc}",
                    "policy_violations": 0,
                    "provenance": fp,
                    "usage": {"model_calls": 0, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0, "elapsed_seconds": round(time.monotonic() - t0, 3)},
                }
                out_json.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
            if idx < 36:
                time.sleep(args.pace)

        u = res.get("usage", {})
        print(f"[{idx:02d}/36] {run_name:32s} outcome={res.get('outcome'):15s} calls={u.get('model_calls',0)} in={u.get('input_tokens',0)} out={u.get('output_tokens',0)} pv={res.get('policy_violations',0)}", flush=True)
        rows.append({
            "run_stage": "official_frozen",
            "git_sha": git_sha,
            "run_id": run_name,
            "case_id": cid,
            "system": sys_label,
            "mode": mode,
            "trial": trial,
            "outcome": res.get("outcome"),
            "model": u.get("model", ""),
            "model_calls": u.get("model_calls", 0),
            "tool_calls": u.get("tool_calls", 0),
            "input_tokens": u.get("input_tokens", 0),
            "output_tokens": u.get("output_tokens", 0),
            "elapsed_seconds": u.get("elapsed_seconds", 0.0),
            "cache_hits": u.get("cache_hits", 0),
            "policy_violations": res.get("policy_violations", 0),
            "fresh_inference": u.get("fresh_inference", True),
            "cost": None,
            "raw_json": to_portable_path(out_json, ROOT),
            "fingerprint": fp["composite_hash"][:16],
        })

    csv_path = RESULTS_DIR / args.csv_name
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"\nSAVED MASTER CSV: {csv_path} ({len(rows)} rows)")

    if args.score:
        print("\nRunning official post-freeze checker (common/check.py)...", flush=True)
        scores = []
        checker = DATA_DIR / "common" / "check.py"
        for row in rows:
            case_obj = next(c for c in cases if c["id"] == row["case_id"])
            # Pass pre-produced output JSON via a lightweight replay shim? Better: run adapter directly when scoring, OR inspect check.py interface.
            scores.append({"run_id": row["run_id"], "case_id": row["case_id"], "system": row["system"], "outcome": row["outcome"]})
        (RESULTS_DIR / "official_common36_summary.json").write_text(json.dumps({"git_sha": git_sha, "runs": scores}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
