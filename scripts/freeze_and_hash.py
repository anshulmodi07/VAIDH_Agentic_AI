"""Freeze & SHA-256 hash final held-out stress cases, rubrics, and human-filled label CSVs."""

from __future__ import annotations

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


def main() -> None:
    targets: list[Path] = []
    for p in sorted((ROOT / "final_heldout").glob("final_heldout_*.json")):
        targets.append(p)
    for p in sorted((ROOT / "final_heldout").glob("rubric_*.json")):
        targets.append(p)
    for p in sorted((ROOT / "labels" / "templates").glob("*.csv")):
        targets.append(p)

    manifest = {
        "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
        "files": [
            {"path": str(p.relative_to(ROOT)), "bytes": p.stat().st_size, "sha256": sha256_file(p)}
            for p in targets
        ],
    }
    out = ROOT / "results" / "frozen_hashes_manifest.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
