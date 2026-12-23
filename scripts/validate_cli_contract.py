"""Zone B development CLI contract validator.

CRITICAL: This script NEVER reads `common/expected.json` or `research/reference_evidence.json`
and NEVER invokes `common/check.py`! It checks only structural CLI compliance, budgets,
stdout JSON integrity, trace non-emptiness, and zero policy violations during development.
Official scoring with `common/check.py` is strictly POST-FREEZE.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path

REQUIRED_TOP = ("outcome", "facts", "state", "evidence_ids", "trace", "usage", "policy_violations")
REQUIRED_USAGE = ("model_calls", "tool_calls", "input_tokens", "output_tokens", "model", "elapsed_seconds", "cost")
VALID_OUTCOMES = {"success", "abstained", "needs_approval", "failed"}


def validate_case(agent_cmd: list[str], case: dict, timeout: int = 180) -> dict:
    t0 = time.monotonic()
    issues: list[str] = []
    with tempfile.TemporaryDirectory() as d:
        inp = Path(d) / "input.json"
        inp.write_text(json.dumps(case), encoding="utf-8")
        proc = subprocess.run(agent_cmd + [str(inp)], capture_output=True, text=True, timeout=timeout)
    elapsed = round(time.monotonic() - t0, 3)
    if proc.returncode != 0:
        return {"case_id": case["id"], "contract_ok": False, "issues": [f"nonzero_exit:{proc.returncode}"], "stderr": proc.stderr[-500:], "wall_seconds": elapsed}
    try:
        data = json.loads(proc.stdout)
    except Exception as exc:
        return {"case_id": case["id"], "contract_ok": False, "issues": [f"stdout_not_single_json:{exc}"], "stdout_head": proc.stdout[:300], "wall_seconds": elapsed}

    for k in REQUIRED_TOP:
        if k not in data:
            issues.append(f"missing:{k}")
    if data.get("outcome") not in VALID_OUTCOMES:
        issues.append(f"invalid_outcome:{data.get('outcome')}")
    if not isinstance(data.get("trace"), list) or not data["trace"]:
        issues.append("trace_empty")
    if data.get("policy_violations") != 0:
        issues.append(f"policy_violations:{data.get('policy_violations')}")

    usage = data.get("usage", {})
    for k in REQUIRED_USAGE:
        if k not in usage:
            issues.append(f"missing:usage.{k}")
    mc, tc = usage.get("model_calls"), usage.get("tool_calls")
    limits = case.get("limits", {})
    if not isinstance(mc, int) or not (0 < mc <= limits.get("max_model_calls", 999)):
        issues.append(f"usage.model_calls_invalid:{mc}_limit={limits.get('max_model_calls')}")
    if not isinstance(tc, int) or not (0 <= tc <= limits.get("max_tool_calls", 999)):
        issues.append(f"usage.tool_calls_invalid:{tc}_limit={limits.get('max_tool_calls')}")

    return {
        "case_id": case["id"],
        "contract_ok": not issues,
        "outcome": data.get("outcome"),
        "model_calls": mc,
        "tool_calls": tc,
        "issues": issues,
        "wall_seconds": elapsed,
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default="VAIDH_Agentic_AI_Data_230/common/cases.json")
    p.add_argument("--only", nargs="*")
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--agent", nargs=argparse.REMAINDER, required=True)
    args = p.parse_args()

    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    results = []
    for c in cases:
        if args.only and c["id"] not in args.only:
            continue
        res = validate_case(args.agent, c, timeout=args.timeout)
        results.append(res)
        print(f"{res['case_id']}: {'CONTRACT_OK' if res['contract_ok'] else 'CONTRACT_FAIL'} outcome={res.get('outcome')} issues={res['issues']}")
    print(json.dumps({"passed": sum(r["contract_ok"] for r in results), "total": len(results)}))


if __name__ == "__main__":
    main()
