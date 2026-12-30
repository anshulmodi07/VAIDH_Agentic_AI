"""Isolated Post-Eval v2 `COMMON_36` Runner (`scripts/run_v2_common36.py`).

- Never touches `runs/official_*`, `results/results.csv`, `results/postfix_results.csv`,
  `results/official_common36_outputs/`, or `results/postfix_common36_outputs/`.
- Stores all isolated SQLite DBs in `runs/post_eval_v2_common36/`.
- Stores all JSON outputs & CSV in `results/post_eval_v2/`.
- Honestly labels every row `run_stage="post_eval_v2_rerun"` (NOT a blind test!).
- Supports `--score` to run the UNCHANGED `VAIDH_Agentic_AI_Data_230/common/check.py`
  post-freeze via an inline temp replay shim into `results/post_eval_v2/official_scores/`.
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path


def _prepare_fresh_run_dir(runs_base: Path, run_name: str) -> tuple[Path, Path | None]:
    """Return a clean empty `rdir`, archiving any prior interrupted directory intact (NEVER deleting evidence!)."""
    rdir = runs_base / run_name
    archived: Path | None = None
    if rdir.exists() and any(rdir.iterdir()):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        archived = runs_base / f"{run_name}_interrupted_{ts}_{uuid.uuid4().hex[:6]}"
        rdir.rename(archived)
    rdir.mkdir(parents=True, exist_ok=True)
    return rdir, archived

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vaidh_app.config import DATA_DIR, RESULTS_DIR, RUNS_DIR
from vaidh_app.prompts import STATIC_V1
from vaidh_app.provenance import build_run_fingerprint, should_skip_existing_output, to_portable_path
from vaidh_app.runner import run_common_case


def _score_via_unchanged_checker(out_dir: Path, score_dir: Path, cases: list[dict]) -> dict:
    """Invoke unchanged `VAIDH_Agentic_AI_Data_230/common/check.py` using a temp replay shim."""
    score_dir.mkdir(parents=True, exist_ok=True)
    checker = DATA_DIR / "common" / "check.py"
    shim_code = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "out_dir = Path(sys.argv[1]); sys_lbl = sys.argv[2]; trial = sys.argv[3]\n"
        "cid = json.loads(Path(sys.argv[-1]).read_text(encoding='utf-8'))['id']\n"
        "print((out_dir / f'official_{cid}_{sys_lbl}_t{trial}.json').read_text(encoding='utf-8'))\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
        tf.write(shim_code)
        shim_path = Path(tf.name)
    summary: dict = {"checker": str(checker), "scores": {}}
    try:
        for sys_lbl in ("baseline", "proposed"):
            for trial in (1, 2, 3, 4):
                cmd = [
                    sys.executable, str(checker),
                    "--cmd", f'"{sys.executable}" "{shim_path}" "{out_dir}" {sys_lbl} {trial}',
                ]
                if trial > 1:
                    cmd.extend(["--cases", "C10,C12"])
                proc = subprocess.run(cmd, capture_output=True, text=True)
                tag = f"{sys_lbl}_t{trial}"
                (score_dir / f"{tag}.txt").write_text(proc.stdout + ("\nSTDERR:\n" + proc.stderr if proc.stderr else ""), encoding="utf-8")
                summary["scores"][tag] = {"rc": proc.returncode, "tail": (proc.stdout or proc.stderr).strip()[-300:]}
                print(f"[SCORE] {tag}: rc={proc.returncode}\n{(proc.stdout or '').strip()}", flush=True)
    finally:
        shim_path.unlink(missing_ok=True)
    (score_dir / "score_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pace", type=float, default=16.0)
    ap.add_argument("--score", action="store_true")
    ap.add_argument("--score-only", action="store_true")
    ap.add_argument("--git-sha", default="")
    args = ap.parse_args()

    out_dir = RESULTS_DIR / "post_eval_v2" / "common36_outputs"
    runs_base = RUNS_DIR / "post_eval_v2_common36"
    csv_path = RESULTS_DIR / "post_eval_v2" / "common36_results.csv"
    score_dir = RESULTS_DIR / "post_eval_v2" / "official_scores"
    out_dir.mkdir(parents=True, exist_ok=True)
    runs_base.mkdir(parents=True, exist_ok=True)

    cases = json.loads((DATA_DIR / "common" / "cases.json").read_text(encoding="utf-8"))
    if args.score_only:
        _score_via_unchanged_checker(out_dir, score_dir, cases)
        return

    git_sha = args.git_sha or subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    schedule: list[tuple[str, str, int, dict]] = []
    for c in cases:
        schedule.append((c["id"], "single_react", 1, c))
        schedule.append((c["id"], "adaptive_dag_parallel", 1, c))
    for c in cases:
        if c["id"] in {"C10", "C12"}:
            for trial in (2, 3, 4):
                schedule.append((c["id"], "single_react", trial, c))
                schedule.append((c["id"], "adaptive_dag_parallel", trial, c))
    assert len(schedule) == 36

    rows: list[dict] = []
    for idx, (cid, mode, trial, case) in enumerate(schedule, 1):
        sys_label = "baseline" if mode == "single_react" else "proposed"
        run_name = f"official_{cid}_{sys_label}_t{trial}"
        rdir = runs_base / run_name
        out_json = out_dir / f"{run_name}.json"
        fp = build_run_fingerprint(
            input_payload=case,
            config={"mode": mode, "trial": trial, "use_cache": False, "cohort": "post_eval_v2"},
            prompt_text=STATIC_V1.system_prompt,
            code_sha=git_sha,
        )
        if should_skip_existing_output(out_json, fp["composite_hash"]):
            print(f"[{idx:02d}/36] SKIP fingerprint-matched {run_name}", flush=True)
            res = json.loads(out_json.read_text(encoding="utf-8"))
        else:
            rdir, archived_dir = _prepare_fresh_run_dir(runs_base, run_name)
            if archived_dir is not None:
                print(f"[{idx:02d}/36] ARCHIVED interrupted dir -> {archived_dir.name} (fresh retry dir created)", flush=True)
            t0 = time.monotonic()
            try:
                res = run_common_case(case, mode=mode, run_dir=rdir, use_llm_cache=False)
                res["provenance"] = fp
                out_json.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
            except Exception as exc:
                res = {
                    "outcome": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                    "policy_violations": 0,
                    "provenance": fp,
                    "usage": {
                        "model_calls": 0, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0,
                        "elapsed_seconds": round(time.monotonic() - t0, 3),
                    },
                }
                out_json.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
            if idx < 36:
                time.sleep(args.pace)

        u = res.get("usage", {})
        print(
            f"[{idx:02d}/36] {run_name:32s} outcome={str(res.get('outcome')):15s} "
            f"calls={u.get('model_calls',0)} in={u.get('input_tokens',0)} out={u.get('output_tokens',0)} pv={res.get('policy_violations',0)}",
            flush=True,
        )
        rows.append({
            "run_stage": "post_eval_v2_rerun",
            "git_sha": git_sha,
            "run_id": run_name,
            "case_id": cid,
            "system": sys_label,
            "mode": mode,
            "trial": trial,
            "outcome": res.get("outcome"),
            "outcome_reason": res.get("outcome_reason") or "",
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

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"\nSAVED V2 MASTER CSV: {csv_path} ({len(rows)} rows)", flush=True)

    if args.score:
        _score_via_unchanged_checker(out_dir, score_dir, cases)


if __name__ == "__main__":
    main()
