"""Isolated v2.4 Matched GPT-OSS-120B `COMMON_36` Runner (`scripts/run_v24_common36_120b.py`).

- Runs BOTH `single_react` (baseline) and `adaptive_dag_parallel` (proposed) with identical
  pinned model `openai/gpt-oss-120b` (`T1_fast = T2_deep = openai/gpt-oss-120b`, spillover=False,
  fresh inference with cache disabled).
- Preserves ALL historical cohorts (`v1.0`..`v2.3`) untouched.
- Uses fresh isolated directories:
    runs/post_eval_v6_v24_120b/
    results/post_eval_v6_v24_120b/
- Supports bounded credential failover `cred_1` -> `cred_2` on RPD/429 exhaustion (aliases ONLY,
  never logs or writes API keys!).
- Scores via UNCHANGED `VAIDH_Agentic_AI_Data_230/common/check.py` using proper `--agent` & `--only`
  flags into `results/post_eval_v6_v24_120b/official_scores/`.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

load_dotenv(ROOT / ".env", override=False)

from vaidh_app.config import DATA_DIR, RESULTS_DIR, RUNS_DIR
from vaidh_app.prompts import STATIC_V1
from vaidh_app.provenance import build_run_fingerprint, should_skip_existing_output, to_portable_path
from vaidh_app.runner import run_common_case

PINNED_MODEL = "openai/gpt-oss-120b"


def _prepare_fresh_run_dir(runs_base: Path, run_name: str) -> tuple[Path, Path | None]:
    rdir = runs_base / run_name
    archived: Path | None = None
    if rdir.exists() and any(rdir.iterdir()):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        archived = runs_base / f"{run_name}_interrupted_{ts}_{uuid.uuid4().hex[:6]}"
        rdir.rename(archived)
    rdir.mkdir(parents=True, exist_ok=True)
    return rdir, archived


def _is_cred_quota_error(exc_or_msg: str) -> bool:
    low = (exc_or_msg or "").lower()
    return any(tok in low for tok in ("429", "rate limit", "rate_limit", "rpd", "tokens per day", "requests per day", "retry-after", "quota"))


def _score_via_unchanged_checker(out_dir: Path, score_dir: Path) -> dict:
    """Invoke unchanged `VAIDH_Agentic_AI_Data_230/common/check.py` via proper `--agent` & `--only` flags."""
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
    summary: dict = {"checker": str(checker), "model": PINNED_MODEL, "tags": {}}
    try:
        for sys_lbl in ("baseline", "proposed"):
            for trial in (1, 2, 3, 4):
                tag = f"{sys_lbl}_t{trial}"
                out_json = score_dir / f"{tag}.json"
                cmd = [
                    sys.executable, str(checker),
                    "--output", str(out_json),
                    "--timeout", "30",
                ]
                if trial > 1:
                    cmd.extend(["--only", "C10", "C12"])
                cmd.extend(["--agent", sys.executable, str(shim_path), str(out_dir), sys_lbl, str(trial)])
                proc = subprocess.run(cmd, cwd=str(DATA_DIR / "common"), capture_output=True, text=True)
                (score_dir / f"{tag}.txt").write_text(
                    proc.stdout + ("\nSTDERR:\n" + proc.stderr if proc.stderr else ""),
                    encoding="utf-8",
                )
                passed: list[str] = []
                failed: list[list] = []
                if out_json.exists():
                    arr = json.loads(out_json.read_text(encoding="utf-8"))
                    for rec in arr:
                        if rec.get("passed"):
                            passed.append(rec["case_id"])
                        else:
                            failed.append([rec["case_id"], rec.get("failed_checks") or rec.get("error")])
                summary["tags"][tag] = {"rc": proc.returncode, "n": len(passed) + len(failed), "passed": passed, "failed": failed}
                print(f"[SCORE] {tag:12s} {len(passed)}/{len(passed)+len(failed)} passed={passed} failed={failed}", flush=True)
    finally:
        shim_path.unlink(missing_ok=True)
    (score_dir / "score_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pace", type=float, default=12.0)
    ap.add_argument("--score-only", action="store_true")
    ap.add_argument("--git-sha", default="")
    args = ap.parse_args()

    out_base = RESULTS_DIR / "post_eval_v6_v24_120b"
    out_dir = out_base / "common36_outputs"
    runs_base = RUNS_DIR / "post_eval_v6_v24_120b"
    csv_path = out_base / "common36_results.csv"
    score_dir = out_base / "official_scores"
    out_dir.mkdir(parents=True, exist_ok=True)
    runs_base.mkdir(parents=True, exist_ok=True)

    if args.score_only:
        _score_via_unchanged_checker(out_dir, score_dir)
        return

    # Force matched GPT-OSS-120B across BOTH architectures with NO spillover and NO cache!
    os.environ["LLM_PROVIDER"] = "groq"
    os.environ["LLM_MODEL_FAST"] = PINNED_MODEL
    os.environ["LLM_MODEL_DEEP"] = PINNED_MODEL
    os.environ["LLM_ALLOW_TIER_SPILLOVER"] = "false"
    os.environ["LLM_RESPONSE_CACHE_ENABLED"] = "false"

    # Build ordered credential pool using aliases ONLY (never print or write keys!)
    cred_pool: list[tuple[str, str]] = []
    for alias, env_name in (("cred_1", "GROQ_API_KEY"), ("cred_2", "GROQ_API_KEY2")):
        val = os.getenv(env_name, "").strip()
        if val:
            cred_pool.append((alias, val))
    if not cred_pool:
        raise SystemExit("No Groq API credentials configured in .env")
    cred_idx = 0
    os.environ["GROQ_API_KEY"] = cred_pool[cred_idx][1]
    print(f"[CONFIG] pinned_model={PINNED_MODEL} spillover=False cache=False active_cred={cred_pool[cred_idx][0]} pool={[a for a,_ in cred_pool]}", flush=True)

    cases = json.loads((DATA_DIR / "common" / "cases.json").read_text(encoding="utf-8"))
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
        out_json = out_dir / f"{run_name}.json"
        fp = build_run_fingerprint(
            input_payload=case,
            config={
                "mode": mode, "trial": trial, "use_cache": False,
                "cohort": "post_eval_v6_v24_120b",
                "model_fast": PINNED_MODEL, "model_deep": PINNED_MODEL,
                "spillover": False,
            },
            prompt_text=STATIC_V1.system_prompt,
            code_sha=git_sha,
        )
        used_alias = cred_pool[cred_idx][0]
        if should_skip_existing_output(out_json, fp["composite_hash"]):
            res = json.loads(out_json.read_text(encoding="utf-8"))
            used_alias = res.get("credential_alias", used_alias)
            print(f"[{idx:02d}/36] SKIP fingerprint-matched {run_name}", flush=True)
        else:
            rdir, archived_dir = _prepare_fresh_run_dir(runs_base, run_name)
            if archived_dir is not None:
                print(f"[{idx:02d}/36] ARCHIVED interrupted dir -> {archived_dir.name}", flush=True)
            t0 = time.monotonic()
            res = None
            for attempt in range(len(cred_pool)):
                used_alias = cred_pool[cred_idx][0]
                os.environ["GROQ_API_KEY"] = cred_pool[cred_idx][1]
                try:
                    res = run_common_case(case, mode=mode, run_dir=rdir, use_llm_cache=False)
                    res["provenance"] = fp
                    res["credential_alias"] = used_alias
                    out_json.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
                    break
                except Exception as exc:
                    msg = f"{type(exc).__name__}: {exc}"
                    if _is_cred_quota_error(msg) and attempt + 1 < len(cred_pool):
                        old_alias = cred_pool[cred_idx][0]
                        cred_idx = (cred_idx + 1) % len(cred_pool)
                        new_alias = cred_pool[cred_idx][0]
                        print(f"[{idx:02d}/36] FAILOVER {old_alias} -> {new_alias} on quota error ({type(exc).__name__}); archiving fresh dir", flush=True)
                        rdir, _ = _prepare_fresh_run_dir(runs_base, run_name)
                        time.sleep(3.0)
                        continue
                    res = {
                        "outcome": "failed",
                        "outcome_reason": "runtime_error",
                        "error": msg,
                        "policy_violations": 0,
                        "provenance": fp,
                        "credential_alias": used_alias,
                        "usage": {
                            "model_calls": 0, "tool_calls": 0, "input_tokens": 0, "output_tokens": 0,
                            "model": PINNED_MODEL, "elapsed_seconds": round(time.monotonic() - t0, 3),
                            "cost": None, "fresh_inference": True,
                        },
                    }
                    out_json.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
                    break
            if idx < 36:
                time.sleep(args.pace)

        assert res is not None
        u = res.get("usage", {})
        rcpt_cnt = (res.get("state") or {}).get("committed_effect_count", 0)
        print(
            f"[{idx:02d}/36] {run_name:28s} cred={used_alias} outcome={str(res.get('outcome')):14s} "
            f"reason={str(res.get('outcome_reason') or ''):28s} calls={u.get('model_calls',0)} "
            f"in={u.get('input_tokens',0)} out={u.get('output_tokens',0)} t={u.get('elapsed_seconds',0):.1f}s pv={res.get('policy_violations',0)}",
            flush=True,
        )
        rows.append({
            "run_stage": "post_eval_v6_v24_120b",
            "git_sha": git_sha,
            "credential_alias": used_alias,
            "case_id": cid,
            "system": sys_label,
            "mode": mode,
            "trial": trial,
            "status": "completed" if "error" not in res else "error",
            "outcome": res.get("outcome"),
            "outcome_reason": res.get("outcome_reason") or "",
            "policy_violations": res.get("policy_violations", 0),
            "model_calls": u.get("model_calls", 0),
            "tool_calls": u.get("tool_calls", 0),
            "input_tokens": u.get("input_tokens", 0),
            "output_tokens": u.get("output_tokens", 0),
            "elapsed_seconds": u.get("elapsed_seconds", 0.0),
            "model": u.get("model", PINNED_MODEL),
            "committed_effect_count": rcpt_cnt,
            "output_json": to_portable_path(out_json, ROOT),
            "run_dir": to_portable_path(runs_base / run_name, ROOT),
        })

    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"\nSAVED v2.4 MASTER CSV: {csv_path} ({len(rows)} rows)", flush=True)

    _score_via_unchanged_checker(out_dir, score_dir)


if __name__ == "__main__":
    main()
