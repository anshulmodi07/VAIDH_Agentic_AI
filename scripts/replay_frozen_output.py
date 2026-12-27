"""Post-freeze replay shim feeding already-executed official JSON outputs into `common/check.py`."""
from __future__ import annotations
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys_label, trial = sys.argv[1], sys.argv[2]
case_path = Path(sys.argv[-1])
case_id = json.loads(case_path.read_text(encoding="utf-8"))["id"]
out_file = ROOT / "results" / "official_common36_outputs" / f"official_{case_id}_{sys_label}_t{trial}.json"
print(out_file.read_text(encoding="utf-8"))
