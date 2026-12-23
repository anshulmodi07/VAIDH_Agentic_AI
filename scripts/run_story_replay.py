"""Run full E01–E16 `vaidh-story-1` replay across all 3 Task 4 workflow strategies."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vaidh_app.story_replay import run_story_replay


def main() -> None:
    summary = []
    for strat in ("reactive", "proactive", "adaptive_materiality"):
        rep = run_story_replay(strategy=strat)
        summary.append({
            "strategy": strat,
            "run_id": rep["run_id"],
            "events": rep["events_processed"],
            "distinct_worker_pids": rep["worker_pid_count_distinct"],
            "triage_budget_used": rep["total_triage_budget_used"],
            "proposals_emitted": rep["total_proposals_emitted"],
            "approvals": rep["approvals_final"],
            "hearing_reminders": rep["hearing_reminders_committed"],
            "duplicate_effects": rep["duplicate_effects"],
            "unrelated_preserved": rep["unrelated_preserved"],
            "brief_status_after_v2": rep["initial_brief_graph_status_after_v2"],
            "policy_violations": rep["policy_violations"],
            "acl_blocks": len(rep["acl_blocks"]),
            "elapsed_s": rep["elapsed_seconds"],
        })
    out = ROOT / "results" / "dev_story_replay_3way.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
