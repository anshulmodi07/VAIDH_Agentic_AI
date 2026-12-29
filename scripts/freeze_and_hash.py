"""Freeze & SHA-256 hash ALL evaluation inputs:
- Original final held-out scenarios & rubrics (final_heldout/*.json)
- Mapped runner files & compatibility artifacts (final_heldout/compat/*, COMPATIBILITY_REPORT.md)
- Harness & evaluation scripts (scripts/eval_heldout_harness.py, validate_heldout_compat.py, etc.)
- Original candidate human-label CSVs (labels/templates/*.csv)
- Derived binary Task 5 cohort & exclusions log (labels/eval_cohorts/*)
- Frozen Zone B trace manifest & ALL referenced trace bundles (results/dev_traces/*)

Supports --dry-run to validate completeness offline WITHOUT writing results/frozen_hashes_manifest.json.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_targets() -> tuple[list[Path], list[str]]:
    targets: list[Path] = []
    missing: list[str] = []

    def _add(p: Path) -> None:
        if p.exists() and p.is_file():
            if p not in targets:
                targets.append(p)
        else:
            missing.append(str(p.relative_to(ROOT)))

    # 1. Original held-out scenarios & rubrics
    for p in sorted((ROOT / "final_heldout").glob("final_heldout_*.json")):
        _add(p)
    for p in sorted((ROOT / "final_heldout").glob("rubric_*.json")):
        _add(p)
    _add(ROOT / "final_heldout" / "COMPATIBILITY_REPORT.md")

    # 2. Compatibility artifacts & mapped held-out files
    compat_dir = ROOT / "final_heldout" / "compat"
    if compat_dir.exists():
        for p in sorted(compat_dir.glob("*.json")):
            _add(p)
    else:
        missing.append("final_heldout/compat/")

    # 3. Harness & evaluation scripts
    for rel in (
        "scripts/freeze_and_hash.py",
        "scripts/validate_heldout_compat.py",
        "scripts/eval_heldout_harness.py",
        "scripts/run_phase4_matrix.py",
        "scripts/run_official_common36.py",
    ):
        _add(ROOT / rel)

    # 4. Original candidate CSVs (preserved untouched)
    for p in sorted((ROOT / "labels" / "templates").glob("*.csv")):
        _add(p)

    # 5. Derived binary cohort & exclusion/flags ledger
    cohort_dir = ROOT / "labels" / "eval_cohorts"
    if cohort_dir.exists():
        for p in sorted(cohort_dir.iterdir()):
            if p.is_file():
                _add(p)
    else:
        missing.append("labels/eval_cohorts/")

    # 6. Trace manifest + ALL referenced frozen trace bundles
    manifest_p = ROOT / "results" / "dev_traces" / "MANIFEST.json"
    _add(manifest_p)
    if manifest_p.exists():
        mf = json.loads(manifest_p.read_text(encoding="utf-8"))
        for b in mf.get("bundles", []):
            bp = ROOT / b["path"]
            _add(bp)
            if bp.exists() and b.get("sha256") and sha256_file(bp) != b["sha256"]:
                missing.append(f"BUNDLE_SHA_MISMATCH:{b['path']}")

    return sorted(targets, key=lambda x: str(x.relative_to(ROOT))), missing


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="Validate all targets and print manifest preview without writing file")
    args = ap.parse_args()

    targets, missing = collect_targets()
    manifest = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "file_count": len(targets),
        "missing_or_mismatched": missing,
        "files": [
            {"path": str(p.relative_to(ROOT)).replace("\\", "/"), "bytes": p.stat().st_size, "sha256": sha256_file(p)}
            for p in targets
        ],
    }
    if args.dry_run:
        print(json.dumps({"dry_run": True, "file_count": len(targets), "missing_or_mismatched": missing, "sample_paths": [f["path"] for f in manifest["files"]]}, indent=2))
        if missing:
            raise SystemExit(1)
        return

    if missing:
        print(json.dumps({"blocked": True, "missing_or_mismatched": missing}, indent=2))
        raise SystemExit(1)

    out = ROOT / "results" / "frozen_hashes_manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"FROZEN {len(targets)} files -> {out}")


if __name__ == "__main__":
    main()
