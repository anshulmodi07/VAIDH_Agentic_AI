"""Helper utilities for the Generalized 3-Section Legal Portal (`vaidh_app/web/`).

Strictly separates:
- Legal Workspace (`ws_*`) — custom matters & participants stored inside isolated SQLite DBs
- Assignment Demo (`ui_session_*`) — preserved IIT Kanpur Matter A & B storyline
- Research & Evaluation Lab (all other `runs/*` directories) — strictly read-only!
"""

from __future__ import annotations

import base64
import csv
import difflib
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pypdf import PdfReader

from ..acl import actor_from_dict
from ..config import RESULTS_DIR, RUNS_DIR
from ..runner import load_story_fixture
from ..schemas import ActorScope
from ..store import SQLiteStore

WS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS ws_matters (
    matter_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT NOT NULL,
    client_name TEXT NOT NULL,
    opposing_party TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ws_participants (
    actor_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    role TEXT NOT NULL,
    matter TEXT NOT NULL,
    allowed_matters_json TEXT NOT NULL,
    allowed_visibility_json TEXT NOT NULL,
    may_approve INTEGER NOT NULL DEFAULT 0,
    may_execute INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""

_MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB hard cap
_ALLOWED_EXTS = {".pdf", ".txt", ".md"}
_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def slugify(text: str, *, fallback: str = "matter") -> str:
    s = _SLUG_RE.sub("-", (text or "").strip().lower()).strip("-_")
    return (s[:32] or fallback)


def ensure_ws_tables(store: SQLiteStore) -> None:
    store.conn.executescript(WS_SCHEMA_SQL)


def is_interactive_run(run_id: str | None) -> bool:
    return bool(run_id and (run_id.startswith("ui_session_") or run_id.startswith("ws_")))


def is_custom_workspace(run_id: str | None) -> bool:
    return bool(run_id and run_id.startswith("ws_"))


def load_actors_for_run(run_id: str | None, *, runs_dir: Path | None = None) -> list[dict[str, Any]]:
    base_runs = runs_dir or RUNS_DIR
    if is_custom_workspace(run_id):
        db = base_runs / str(run_id) / "state.db"
        if db.exists():
            st = SQLiteStore(db)
            try:
                ensure_ws_tables(st)
                rows = st.conn.execute(
                    "SELECT actor_id, name, role, matter, allowed_matters_json, allowed_visibility_json, may_approve, may_execute FROM ws_participants ORDER BY created_at, actor_id"
                ).fetchall()
                return [
                    {
                        "actor_id": r[0], "name": r[1], "role": r[2], "matter": r[3],
                        "allowed_matters": json.loads(r[4]),
                        "allowed_visibility": json.loads(r[5]),
                        "may_approve": bool(r[6]), "may_execute": bool(r[7]),
                        "employer": "Custom Workspace",
                    }
                    for r in rows
                ]
            finally:
                st.close()
    fixture = load_story_fixture()
    return [
        {
            "actor_id": c["actor_id"], "name": c["name"], "role": c["role"],
            "matter": c["matter"], "allowed_matters": c.get("allowed_matters", [c["matter"]]),
            "allowed_visibility": c["allowed_visibility"],
            "employer": c.get("employer", ""),
            "may_approve": c.get("may_approve_story_sandbox_actions", False),
            "may_execute": c.get("may_execute_approved_story_actions", False),
        }
        for c in fixture["characters"]["characters"]
    ]


def load_actor_for_run(actor_id: str, run_id: str | None = None, *, runs_dir: Path | None = None) -> ActorScope:
    base_runs = runs_dir or RUNS_DIR
    if is_custom_workspace(run_id):
        db = base_runs / str(run_id) / "state.db"
        if db.exists():
            st = SQLiteStore(db)
            try:
                ensure_ws_tables(st)
                r = st.conn.execute(
                    "SELECT actor_id, name, role, matter, allowed_matters_json, allowed_visibility_json, may_approve, may_execute FROM ws_participants WHERE actor_id = ?",
                    (actor_id,),
                ).fetchone()
                if r:
                    return actor_from_dict({
                        "actor_id": r[0], "name": r[1], "role": r[2],
                        "org": str(st.get_meta("workspace_org", "CUSTOM")),
                        "matter": r[3],
                        "allowed_matters": json.loads(r[4]),
                        "allowed_visibility": json.loads(r[5]),
                        "may_approve": bool(r[6]), "may_execute": bool(r[7]),
                        "is_privileged_dev": False,
                    })
            finally:
                st.close()
        raise HTTPException(status_code=404, detail=f"Unknown participant '{actor_id}' in workspace '{run_id}'")

    fixture = load_story_fixture()
    for c in fixture["characters"]["characters"]:
        if c["actor_id"] == actor_id:
            raw = dict(c)
            raw["is_privileged_dev"] = False
            return actor_from_dict(raw)
    raise HTTPException(status_code=404, detail=f"Unknown actor_id: {actor_id}")


_MAX_STORED_DOC_CHARS = 250_000


def select_relevant_chunks(
    text: str,
    query: str,
    *,
    max_chars: int = 2400,
    chunk_chars: int = 600,
) -> dict[str, Any]:
    """P3 fix: Relevant paragraph/chunk selector for long documents with explicit truncation disclosure."""
    src = (text or "").strip()
    if len(src) <= max_chars:
        return {"text": src, "selected_chunks": 1, "total_chunks": 1, "truncated": False, "original_chars": len(src)}
    raw_paras = [p.strip() for p in re.split(r"\n{2,}", src) if p.strip()]
    chunks: list[str] = []
    for p in raw_paras:
        if len(p) <= chunk_chars:
            chunks.append(p)
        else:
            for i in range(0, len(p), chunk_chars):
                chunks.append(p[i : i + chunk_chars].strip())
    q_terms = {t for t in re.findall(r"[a-z0-9]{4,}", (query or "").lower())}
    qual_markers = ("except", "unless", "subject to", "provided that", "however", "notwithstanding", "limitation", "disputed")
    scored: list[tuple[float, int, str]] = []
    for idx, ch in enumerate(chunks):
        low = ch.lower()
        terms = set(re.findall(r"[a-z0-9]{4,}", low))
        overlap = len(q_terms & terms) * 2.0
        q_bonus = 1.0 if any(m in low for m in qual_markers) else 0.0
        pos_bonus = 1.5 if idx == 0 else 0.0
        scored.append((overlap + q_bonus + pos_bonus, idx, ch))
    scored.sort(key=lambda x: (-x[0], x[1]))
    chosen: list[tuple[int, str]] = []
    used = 0
    for _, idx, ch in scored:
        if used + len(ch) + 2 > max_chars and chosen:
            continue
        chosen.append((idx, ch))
        used += len(ch) + 2
        if used >= max_chars:
            break
    chosen.sort(key=lambda x: x[0])
    out_txt = "\n\n...\n\n".join(ch for _, ch in chosen)[:max_chars]
    return {
        "text": out_txt,
        "selected_chunks": len(chosen),
        "total_chunks": len(chunks),
        "truncated": True,
        "original_chars": len(src),
    }


def extract_uploaded_document_text_with_meta(filename: str, content_base64: str) -> tuple[str, str, int, dict[str, Any]]:
    """Validate & extract text from base64 PDF/TXT/MD upload with explicit truncation/encrypted/scanned disclosures."""
    safe_name = Path(filename or "upload.txt").name
    ext = Path(safe_name).suffix.lower()
    if ext not in _ALLOWED_EXTS:
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{ext}'. Allowed: PDF, TXT, MD.")
    try:
        raw = base64.b64decode(content_base64, validate=True)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid base64 file content.")
    if len(raw) == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"File exceeds {_MAX_UPLOAD_BYTES // (1024*1024)} MB limit.")

    meta: dict[str, Any] = {"page_count": 1, "empty_pages_count": 0, "truncated": False, "warnings": []}
    if ext == ".pdf":
        try:
            reader = PdfReader(io.BytesIO(raw))
            if getattr(reader, "is_encrypted", False):
                raise HTTPException(
                    status_code=400,
                    detail="PDF is encrypted/password-protected and cannot be ingested without decryption.",
                )
            if len(reader.pages) > 80:
                raise HTTPException(status_code=400, detail="PDF exceeds 80-page local limit.")
            meta["page_count"] = len(reader.pages)
            pages_txt = [p.extract_text() or "" for p in reader.pages]
            empty_cnt = sum(1 for t in pages_txt if not t.strip())
            meta["empty_pages_count"] = empty_cnt
            if empty_cnt > 0:
                meta["warnings"].append(f"{empty_cnt}/{len(reader.pages)} PDF pages yielded no extractable text (possibly scanned/image-only).")
            text = "\n\n".join(t.strip() for t in pages_txt if t.strip()).strip()
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not extract text from PDF: {exc}")
        if not text:
            raise HTTPException(
                status_code=400,
                detail="PDF contains no extractable text (likely scanned/image-only PDF; OCR required before upload).",
            )
    else:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("latin-1", errors="replace")
            meta["warnings"].append("Decoded using latin-1 fallback (invalid UTF-8 bytes detected).")
        text = text.strip()
        if not text:
            raise HTTPException(status_code=400, detail="Text file is empty.")

    meta["original_chars"] = len(text)
    if len(text) > _MAX_STORED_DOC_CHARS:
        text = text[:_MAX_STORED_DOC_CHARS]
        meta["truncated"] = True
        meta["warnings"].append(f"Document truncated from {meta['original_chars']} to {_MAX_STORED_DOC_CHARS} characters.")
    return safe_name, text, len(raw), meta


def extract_uploaded_document_text(filename: str, content_base64: str) -> tuple[str, str, int]:
    """Backward-compatible wrapper returning `(safe_name, text, size_bytes)`."""
    safe_name, text, size_bytes, _meta = extract_uploaded_document_text_with_meta(filename, content_base64)
    return safe_name, text, size_bytes


def format_proposal_effect_preview(action_type: str, payload: dict[str, Any]) -> str:
    op = payload.get("operation", action_type)
    if op in {"create_calendar_reminder", "calendar_reminder"}:
        return f"Writes 1 sandbox calendar reminder: '{payload.get('title', '')}' on {payload.get('remind_at') or payload.get('date', 'TBD')} ({payload.get('location') or 'no location'})."
    if op in {"create_task", "task"}:
        return f"Creates 1 sandbox task assigned to '{payload.get('owner', 'unassigned')}': '{payload.get('title', '')}' (due {payload.get('due') or 'TBD'})."
    if op in {"send_message", "outbox_message"}:
        return f"Queues 1 sandbox outbox message to '{payload.get('recipient', 'client')}'."
    return f"Sandbox operation: {op}"


def build_document_diff(old_text: str, new_text: str, old_ver: str, new_ver: str) -> str:
    lines = list(difflib.unified_diff(
        (old_text or "").splitlines(),
        (new_text or "").splitlines(),
        fromfile=f"version:{old_ver}",
        tofile=f"version:{new_ver}",
        lineterm="",
    ))
    return "\n".join(lines[:160]) if lines else "(no textual differences)"


def classify_lab_run(run_dir: Path) -> dict[str, Any]:
    name = run_dir.name
    db = run_dir / "state.db"
    low = name.lower()
    if name.startswith("preserved_bug_"):
        stage = "preserved_bug"
    elif name.startswith("official_") or name.startswith("frozen_"):
        stage = "official_frozen"
    elif name.startswith("heldout_"):
        stage = "held_out"
    elif name.startswith("postfix_"):
        stage = "post_fix_rerun"
    else:
        stage = "dev_run"

    if "story_" in low:
        task = "Task 4 (Workflows)"
    elif "r01" in low or "r02" in low or "rrf" in low or "vertical_" in low:
        task = "Task 3 (Investigation)"
    elif "mem" in low or "lesson" in low or "abl_qual" in low or "abl_dg" in low:
        task = "Task 2 (Memory)"
    elif "opt" in low or "eval" in low or "prompt" in low:
        task = "Task 5 (Eval/Prompt)"
    elif re.match(r"^(c\d\d|s\d\d|unfamiliar)", low):
        task = "Task 1 (Orchestration)"
    else:
        task = "Other / Smoke"

    strategy = "unknown"
    for cand in ("adaptive_dag_parallel", "fixed_sequential", "hierarchical_specialist", "single_react",
                 "adversarial_hypothesis_verify", "hybrid_unit_citation_hop", "plain_rag_check", "metadata_rag_check",
                 "adaptive_materiality", "proactive", "reactive"):
        if cand in low:
            strategy = cand
            break

    m_case = re.search(r"\b(C\d\d|S\d\d|R\d\d|E\d\d|unfamiliar_01(?:_pub)?)\b", name, re.I)
    case_id = m_case.group(1).upper() if m_case else ""
    status = "ok"
    trace_count = 0
    if db.exists():
        try:
            st = SQLiteStore(db)
            trace_count = st.conn.execute("SELECT COUNT(*) FROM traces").fetchone()[0]
            st.close()
        except Exception:
            status = "unreadable"
    else:
        status = "no_db"

    return {
        "run_id": name,
        "task": task,
        "strategy": strategy,
        "case_id": case_id,
        "stage": stage,
        "status": status,
        "trace_count": trace_count,
        "mtime": datetime.fromtimestamp(db.stat().st_mtime, tz=timezone.utc).isoformat() if db.exists() else "",
        "read_only": True,
    }


def list_lab_datasets(results_dir: Path | None = None) -> list[dict[str, Any]]:
    rdir = results_dir or RESULTS_DIR
    if not rdir.exists():
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(rdir.iterdir()):
        if p.suffix.lower() not in {".csv", ".json"}:
            continue
        stage = "post_fix_rerun" if ("postfix" in p.name or "round2" in p.name or "bugfix" in p.name) else ("official_frozen" if p.name == "results.csv" else "dev_run")
        out.append({"name": p.name, "kind": p.suffix.lower().lstrip("."), "bytes": p.stat().st_size, "stage": stage})
    return out


def read_lab_dataset(name: str, results_dir: Path | None = None) -> dict[str, Any]:
    rdir = results_dir or RESULTS_DIR
    safe = Path(name).name
    if safe != name or "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=400, detail="Invalid dataset name")
    p = rdir / safe
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"Dataset not found: {safe}")
    if p.suffix.lower() == ".csv":
        with p.open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        return {"name": safe, "kind": "csv", "rows": rows[:200], "total_rows": len(rows)}
    if p.suffix.lower() == ".json":
        return {"name": safe, "kind": "json", "data": json.loads(p.read_text(encoding="utf-8"))}
    raise HTTPException(status_code=400, detail="Unsupported dataset format")
