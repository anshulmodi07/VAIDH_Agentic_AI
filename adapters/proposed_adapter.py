"""CLI adapter for the proposed integrated agent (`adaptive_dag_parallel`).

Contract: final CLI argument is a case JSON path; prints EXACTLY one JSON object to stdout.
All diagnostics go to stderr.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vaidh_app.runner import run_common_case


def main() -> None:
    if len(sys.argv) < 2:
        print("Usage: python adapters/proposed_adapter.py <case_json_path>", file=sys.stderr)
        sys.exit(2)
    case = json.loads(Path(sys.argv[-1]).read_text(encoding="utf-8"))
    result = run_common_case(case, mode="adaptive_dag_parallel", use_llm_cache=False)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
