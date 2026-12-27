"""R10: Experiment Provenance, Fingerprint-Checked Resume & Portable Relative Paths."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any


def _sha256_canonical(obj: Any) -> str:
    s = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def current_git_sha(cwd: Path | None = None) -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=str(cwd) if cwd else None,
            capture_output=True, text=True, timeout=5,
        )
        return proc.stdout.strip() if proc.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def is_git_dirty(cwd: Path | None = None) -> bool:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain", "--", "vaidh_app", "scripts", "adapters"],
            cwd=str(cwd) if cwd else None,
            capture_output=True, text=True, timeout=5,
        )
        return bool(proc.stdout.strip()) if proc.returncode == 0 else False
    except Exception:
        return False


def file_sha256(path: Path | str) -> str:
    p = Path(path)
    if not p.exists():
        return "missing"
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_run_fingerprint(
    *,
    input_payload: Any,
    config: dict[str, Any],
    prompt_text: str = "",
    code_sha: str | None = None,
    runner_path: Path | str | None = None,
) -> dict[str, Any]:
    """Build deterministic provenance fingerprint binding code SHA, dirty state, runner hash, input, prompt & config."""
    sha = code_sha or current_git_sha()
    dirty = is_git_dirty()
    runner_hash = file_sha256(runner_path) if runner_path else ""
    input_hash = _sha256_canonical(input_payload)
    prompt_hash = hashlib.sha256((prompt_text or "").encode("utf-8")).hexdigest()
    config_hash = _sha256_canonical(config)
    composite_hash = _sha256_canonical({
        "code_sha": sha,
        "dirty": dirty,
        "runner_hash": runner_hash,
        "input_hash": input_hash,
        "prompt_hash": prompt_hash,
        "config_hash": config_hash,
    })
    return {
        "code_sha": sha,
        "dirty": dirty,
        "runner_hash": runner_hash,
        "input_hash": input_hash,
        "prompt_hash": prompt_hash,
        "config_hash": config_hash,
        "composite_hash": composite_hash,
    }


def should_skip_existing_output(
    out_path: Path,
    expected_composite_hash: str,
    *,
    min_rows: int = 1,
    required_keys: tuple[str, ...] = (),
    expected_arm_ids: tuple[str, ...] = (),
    arm_key: str = "arm_id",
) -> bool:
    """R10 + Review 4 invariant: NEVER skip unless fingerprint matches, required keys/rows exist, and arms are unique & complete!"""
    if not out_path.exists():
        return False
    try:
        data = json.loads(out_path.read_text(encoding="utf-8"))
    except Exception:
        return False
    prov = data.get("provenance") or {}
    if not prov.get("composite_hash") or prov.get("composite_hash") != expected_composite_hash:
        return False
    for k in required_keys:
        if not data.get(k):
            return False
    if min_rows > 0:
        rows = data.get("rows")
        if not isinstance(rows, list) or len(rows) < min_rows:
            return False
        if expected_arm_ids:
            seen = [str(r.get(arm_key, "")) for r in rows if isinstance(r, dict)]
            if len(seen) != len(set(seen)) or set(seen) != set(expected_arm_ids):
                return False
    return True


def to_portable_path(path: Path | str, root: Path) -> str:
    """Convert machine-local path into portable POSIX relative path whenever inside `root`."""
    p = Path(path).resolve()
    r = Path(root).resolve()
    try:
        return p.relative_to(r).as_posix()
    except ValueError:
        return p.name
