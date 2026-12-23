"""Resumable parallel HTTP downloader for pinned `BAAI/bge-m3` revision + cosine verification.

Why this script exists:
- Unauthenticated `huggingface_hub` default transfer stalled at 0 bytes on Windows (`hf_xet` hang).
- Direct HTTPS Range streaming from `huggingface.co` / `us.aws.cdn.hf.co` works reliably.
- Uses optional `HF_TOKEN` from `.env` / environment if present (never prints it!).
- Verifies exact byte length and runs `rag/encoder.json` cosine check against saved query vectors.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx
import numpy as np
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env", override=False)

MODEL_ID = "BAAI/bge-m3"
REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
OUT_DIR = Path(os.getenv("BGE_M3_LOCAL_DIR", "D:/hf_cache/local_bge_m3"))

FILES = [
    "config.json",
    "config_sentence_transformers.json",
    "modules.json",
    "sentence_bert_config.json",
    "1_Pooling/config.json",
    "special_tokens_map.json",
    "tokenizer_config.json",
    "tokenizer.json",
    "sentencepiece.bpe.model",
    "pytorch_model.bin",
]


def _headers() -> dict[str, str]:
    tok = os.getenv("HF_TOKEN", "").strip()
    return {"Authorization": f"Bearer {tok}"} if tok else {}


def _download_small(client: httpx.Client, rel_path: str) -> None:
    dest = OUT_DIR / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{MODEL_ID}/resolve/{REVISION}/{rel_path}"
    if dest.exists() and dest.stat().st_size > 0:
        print(f"SKIP {rel_path} ({dest.stat().st_size} bytes)", flush=True)
        return
    with client.stream("GET", url, headers=_headers()) as r:
        r.raise_for_status()
        tmp = dest.with_suffix(dest.suffix + ".part")
        with tmp.open("wb") as f:
            for chunk in r.iter_bytes(chunk_size=131072):
                f.write(chunk)
        tmp.replace(dest)
    print(f"OK   {rel_path} ({dest.stat().st_size} bytes)", flush=True)


def _download_chunk(url: str, part_path: Path, start: int, end: int) -> int:
    existing = part_path.stat().st_size if part_path.exists() else 0
    expected = end - start + 1
    if existing == expected:
        return existing
    cur_start = start + existing
    hdrs = {**_headers(), "Range": f"bytes={cur_start}-{end}"}
    mode = "ab" if existing > 0 else "wb"
    with httpx.Client(timeout=120.0, follow_redirects=True) as c:
        with c.stream("GET", url, headers=hdrs) as r:
            r.raise_for_status()
            with part_path.open(mode) as f:
                for chunk in r.iter_bytes(chunk_size=262144):
                    f.write(chunk)
    return part_path.stat().st_size


def _download_large_parallel(rel_path: str, parts: int = 4) -> None:
    dest = OUT_DIR / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/{MODEL_ID}/resolve/{REVISION}/{rel_path}"
    with httpx.Client(timeout=30.0, follow_redirects=True) as c:
        head = c.head(url, headers=_headers())
        head.raise_for_status()
        total = int(head.headers["content-length"])
    if dest.exists() and dest.stat().st_size == total:
        print(f"SKIP {rel_path} ({total/1024/1024:.1f} MB already complete)", flush=True)
        return

    print(f"START {rel_path} ({total/1024/1024:.1f} MB in {parts} parallel resumable parts)", flush=True)
    t0 = time.monotonic()
    part_size = (total + parts - 1) // parts
    part_files: list[tuple[Path, int, int]] = []
    for i in range(parts):
        s = i * part_size
        e = min(total - 1, (i + 1) * part_size - 1)
        part_files.append((dest.parent / f".{dest.name}.part{i}", s, e))

    with ThreadPoolExecutor(max_workers=parts) as ex:
        futs = {ex.submit(_download_chunk, url, pf, s, e): i for i, (pf, s, e) in enumerate(part_files)}
        for fut in as_completed(futs):
            idx = futs[fut]
            got = fut.result()
            print(f"  part {idx} done ({got/1024/1024:.1f} MB)", flush=True)

    # Assemble & verify exact byte count
    tmp_out = dest.with_suffix(dest.suffix + ".assembling")
    with tmp_out.open("wb") as out:
        for pf, _, _ in part_files:
            with pf.open("rb") as src:
                while buf := src.read(4 * 1024 * 1024):
                    out.write(buf)
    assert tmp_out.stat().st_size == total, f"Size mismatch: {tmp_out.stat().st_size} != {total}"
    tmp_out.replace(dest)
    for pf, _, _ in part_files:
        pf.unlink(missing_ok=True)
    dt = round(time.monotonic() - t0, 1)
    print(f"DONE {rel_path} ({total/1024/1024:.1f} MB in {dt}s, {total/1024/1024/max(dt,0.1):.2f} MB/s)", flush=True)


def verify_cosine() -> dict:
    from sentence_transformers import SentenceTransformer

    data_root = REPO_ROOT / "VAIDH_Agentic_AI_Data_230" / "rag"
    cfg = json.loads((data_root / "encoder.json").read_text(encoding="utf-8"))
    t0 = time.monotonic()
    model = SentenceTransformer(str(OUT_DIR), device="cpu", local_files_only=True)
    load_s = round(time.monotonic() - t0, 3)

    queries = [json.loads(l)["query"] for l in (data_root / "query_examples.jsonl").open(encoding="utf-8")]
    ref = np.load(data_root / "query_embeddings.npy", allow_pickle=False)
    t1 = time.monotonic()
    vecs = model.encode(queries, normalize_embeddings=True, convert_to_numpy=True)
    enc_s = round(time.monotonic() - t1, 3)
    cos = [float(np.dot(vecs[i], ref[i]) / (np.linalg.norm(vecs[i]) * np.linalg.norm(ref[i]))) for i in range(len(queries))]
    report = {
        "model_id": cfg["model_id"],
        "revision": cfg["compatible_query_encoder_revision"],
        "local_dir": str(OUT_DIR),
        "load_seconds": load_s,
        "encode_4_queries_seconds": enc_s,
        "avg_seconds_per_query": round(enc_s / len(queries), 3),
        "cosines_vs_saved_examples": [round(c, 6) for c in cos],
        "min_cosine": round(min(cos), 6),
        "passed": min(cos) >= 0.9999,
    }
    print(json.dumps(report, indent=2), flush=True)
    return report


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=60.0, follow_redirects=True) as c:
        for rel in FILES[:-1]:
            _download_small(c, rel)
    _download_large_parallel(FILES[-1], parts=4)
    report = verify_cosine()
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
