"""Immutable court-corpus resource host, Capability Discovery Registry, 8 NLP units & RAG.

Design highlights:
- Loaded strictly read-only from `VAIDH_Agentic_AI_Data_230/` (never modifies dataset!).
- All 8 NLP units are independently callable by `document_id` with required provenance context
  (`unit_id`, `document_id`, `source_version`, `source_text_sha256`).
- Lightweight health tracking & circuit breaker per capability: a fault in 1 unit never breaks
  unrelated units.
- Exact NumPy cosine similarity over BOTH `rag/plain/` and `rag/metadata/` (normalizes vectors
  because `metadata` norms vary between 0.999756 and 1.000501!).
- NEVER treats `context_text` prefix in `rag/metadata/` as citable court evidence.
- Disk-caches immutable `BAAI/bge-m3` query vectors under `.cache/query_embeddings/`.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi

from .config import BGE_M3_MODEL_ID, BGE_M3_REVISION, DATA_DIR, EMBEDDING_CACHE_DIR, assert_not_forbidden_path
from .schemas import CapabilitySpec

UNIT_IDS = (
    "metadata",
    "document_type",
    "ner",
    "citations",
    "rhetorical_roles",
    "extractive_summaries",
    "abstractive_summaries",
    "conclusions",
)

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall((text or "").lower())


class CapabilityUnavailableError(RuntimeError):
    """Raised when a requested tool/unit is fault-injected or circuit-open."""


class CapabilityRegistry:
    """Dynamic capability discovery, cost metadata, health tracking & fault isolation."""

    def __init__(self, circuit_threshold: int = 2) -> None:
        self.circuit_threshold = circuit_threshold
        self._specs: dict[str, CapabilitySpec] = {}
        self._overrides: dict[str, Any] = {}
        self._disabled: dict[str, str] = {}
        self._register_defaults()

    def get(self, capability_id: str) -> CapabilitySpec | None:
        return self._specs.get(capability_id)

    def _register_defaults(self) -> None:
        for uid in UNIT_IDS:
            self._specs[f"unit:{uid}"] = CapabilitySpec(
                capability_id=f"unit:{uid}",
                kind="nlp_unit",
                description=f"Independent read-only NLP unit '{uid}' on clean_v1 court text.",
                scope="public_research",
                read_only=True,
                estimated_cost_tokens=150 if uid in {"metadata", "document_type", "conclusions"} else 400,
                fallback_ids=["rag:metadata", "rag:plain", "bm25:judgments"],
            )
        self._specs["rag:plain"] = CapabilitySpec(
            capability_id="rag:plain",
            kind="retrieval",
            description="Dense cosine retrieval over plain court text chunks (3,262 x 1024 bge-m3).",
            scope="public_research",
            read_only=True,
            estimated_cost_tokens=600,
            fallback_ids=["rag:metadata", "bm25:judgments"],
        )
        self._specs["rag:metadata"] = CapabilitySpec(
            capability_id="rag:metadata",
            kind="retrieval",
            description="Dense cosine retrieval over metadata-context-enriched court chunks (cite `text`, never prefix!).",
            scope="public_research",
            read_only=True,
            estimated_cost_tokens=650,
            fallback_ids=["rag:plain", "bm25:judgments"],
        )
        self._specs["bm25:judgments"] = CapabilitySpec(
            capability_id="bm25:judgments",
            kind="retrieval",
            description="Lexical BM25 retrieval over all 230 clean_v1 court judgments (exact names/statutes).",
            scope="public_research",
            read_only=True,
            estimated_cost_tokens=500,
            fallback_ids=["rag:plain"],
        )
        for tid in ("search_documents", "list_documents", "read_document", "read_memory", "write_memory", "list_tasks", "prepare_action", "apply_action"):
            self._specs[tid] = CapabilitySpec(
                capability_id=tid,
                kind="sandbox_tool",
                description=f"ACL-enforced sandbox tool '{tid}'.",
                scope="matter_scoped",
                read_only=tid not in {"write_memory", "prepare_action", "apply_action"},
                fallback_ids=["list_documents"] if tid == "search_documents" else [],
            )

    def list_capabilities(self, *, kind: str | None = None, only_healthy: bool = False) -> list[CapabilitySpec]:
        out = list(self._specs.values())
        if kind:
            out = [c for c in out if c.kind == kind]
        if only_healthy:
            out = [c for c in out if c.health_state != "open_circuit"]
        return out

    def disable(self, capability_id: str, reason: str = "unavailable") -> None:
        self._disabled[capability_id] = reason
        if capability_id in self._specs:
            self._specs[capability_id].health_state = "open_circuit"
            self._specs[capability_id].failure_count += 1

    def set_override(self, capability_id: str, payload: Any) -> None:
        self._overrides[capability_id] = payload

    def pop_override(self, capability_id: str) -> tuple[bool, Any]:
        if capability_id in self._overrides:
            return True, self._overrides.pop(capability_id)
        return False, None

    def is_disabled(self, capability_id: str) -> str | None:
        return self._disabled.get(capability_id)

    def record_failure(self, capability_id: str) -> None:
        spec = self._specs.get(capability_id)
        if not spec:
            return
        spec.failure_count += 1
        spec.health_state = "open_circuit" if spec.failure_count >= self.circuit_threshold else "degraded"

    def record_success(self, capability_id: str) -> None:
        spec = self._specs.get(capability_id)
        if spec and capability_id not in self._disabled:
            spec.failure_count = 0
            spec.health_state = "healthy"

    def resolve_with_fallback(self, capability_id: str) -> tuple[str | None, list[str]]:
        """Return first healthy capability (self or fallback chain) + skipped IDs."""
        skipped: list[str] = []
        spec = self._specs.get(capability_id)
        if not spec:
            return None, [capability_id]
        if capability_id not in self._disabled and spec.health_state != "open_circuit":
            return capability_id, skipped
        skipped.append(capability_id)
        for fb in spec.fallback_ids:
            fb_spec = self._specs.get(fb)
            if fb_spec and fb not in self._disabled and fb_spec.health_state != "open_circuit":
                return fb, skipped
            skipped.append(fb)
        return None, skipped


class QueryEncoderCache:
    """Lazy `BAAI/bge-m3` encoder with persistent disk cache (immutable embeddings only)."""

    def __init__(self, cache_dir: Path = EMBEDDING_CACHE_DIR, device: str = "cpu") -> None:
        self.cache_dir = Path(cache_dir)
        self.device = device
        self._model: Any = None
        self.last_load_seconds: float | None = None

    def _cache_file(self, query: str) -> Path:
        key = hashlib.sha256(f"{BGE_M3_MODEL_ID}@{BGE_M3_REVISION}::{query}".encode("utf-8")).hexdigest()
        return self.cache_dir / f"{key}.npy"

    def encode(self, query: str, *, allow_download: bool = True) -> tuple[np.ndarray, dict[str, Any]]:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        cfile = self._cache_file(query)
        if cfile.exists():
            vec = np.load(cfile, allow_pickle=False).astype(np.float32)
            return vec, {"cache_hit": True, "elapsed_seconds": 0.0, "model": BGE_M3_MODEL_ID}

        if self._model is None:
            from sentence_transformers import SentenceTransformer

            from .config import RuntimeConfig
            local_dir = RuntimeConfig().bge_m3_local_dir
            t0 = time.monotonic()
            if local_dir and (local_dir / "pytorch_model.bin").exists():
                self._model = SentenceTransformer(str(local_dir), device=self.device, local_files_only=True)
            else:
                self._model = SentenceTransformer(
                    BGE_M3_MODEL_ID,
                    revision=BGE_M3_REVISION,
                    device=self.device,
                    local_files_only=not allow_download,
                )
            self.last_load_seconds = round(time.monotonic() - t0, 3)

        t1 = time.monotonic()
        vec = self._model.encode(query, normalize_embeddings=True, convert_to_numpy=True).astype(np.float32)
        elapsed = round(time.monotonic() - t1, 4)
        np.save(cfile, vec, allow_pickle=False)
        return vec, {
            "cache_hit": False,
            "elapsed_seconds": elapsed,
            "model_load_seconds": self.last_load_seconds,
            "model": BGE_M3_MODEL_ID,
            "revision": BGE_M3_REVISION,
        }


class CorpusResources:
    """Read-only host for all 230 judgments, 8 NLP units, both RAG profiles, and BM25."""

    def __init__(self, data_dir: Path = DATA_DIR, encoder_cache: QueryEncoderCache | None = None) -> None:
        self.data_dir = Path(data_dir)
        self.registry = CapabilityRegistry()
        self.encoder = encoder_cache or QueryEncoderCache()

        # Load immutable clean_v1 judgments & source_mapping
        self.judgments: dict[str, dict[str, Any]] = {}
        self._load_jsonl_indexed(self.data_dir / "documents" / "judgments.jsonl", self.judgments)

        self.source_mapping: dict[str, dict[str, Any]] = {}
        self._load_jsonl_indexed(self.data_dir / "documents" / "source_mapping.jsonl", self.source_mapping)

        # Lazy-loaded large indexes
        self._sentences: dict[str, dict[str, Any]] | None = None
        self._units: dict[str, dict[str, dict[str, Any]]] = {}
        self._rag: dict[str, dict[str, Any]] = {}
        self._bm25: BM25Okapi | None = None
        self._bm25_doc_ids: list[str] = []

    def _load_jsonl_indexed(self, path: Path, target: dict[str, dict[str, Any]]) -> None:
        assert_not_forbidden_path(path)
        with path.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                row = json.loads(line)
                target[row["document_id"]] = row

    def get_judgment(self, document_id: str, source_version: str = "clean_v1") -> dict[str, Any]:
        if source_version == "clean_v1":
            if document_id not in self.judgments:
                raise KeyError(f"Unknown judgment document_id: {document_id}")
            return self.judgments[document_id]
        if source_version in {"rag_plain", "rag_metadata"}:
            profile = "plain" if source_version == "rag_plain" else "metadata"
            rag = self._ensure_rag(profile)
            if document_id not in rag["docs"]:
                raise KeyError(f"Unknown {source_version} document_id: {document_id}")
            return rag["docs"][document_id]
        raise ValueError(f"Unsupported court source_version: {source_version!r}")

    def get_sentences(self, document_id: str) -> list[dict[str, Any]]:
        if self._sentences is None:
            self._sentences = {}
            self._load_jsonl_indexed(self.data_dir / "documents" / "sentences.jsonl", self._sentences)
        return self._sentences.get(document_id, {}).get("sentences", [])

    def call_unit(self, unit_id: str, document_id: str) -> dict[str, Any]:
        """Independently invoke one of the 8 read-only NLP units with required provenance."""
        if unit_id not in UNIT_IDS:
            raise ValueError(f"Unknown unit_id: {unit_id!r}. Valid: {UNIT_IDS}")
        cap_id = f"unit:{unit_id}"
        disabled_reason = self.registry.is_disabled(cap_id)
        if disabled_reason:
            raise CapabilityUnavailableError(f"Unit {unit_id} unavailable: {disabled_reason}")

        has_ovr, ovr_payload = self.registry.pop_override(cap_id)
        if has_ovr:
            return ovr_payload

        if unit_id not in self._units:
            loaded: dict[str, dict[str, Any]] = {}
            self._load_jsonl_indexed(self.data_dir / "annotations" / f"{unit_id}.jsonl", loaded)
            self._units[unit_id] = loaded

        rec = self._units[unit_id].get(document_id)
        if rec is None:
            raise KeyError(f"Document {document_id} not found in unit {unit_id}")
        self.registry.record_success(cap_id)
        return {
            "unit_id": unit_id,
            "document_id": rec["document_id"],
            "source_version": rec["source_version"],
            "source_text_sha256": rec["source_text_sha256"],
            "annotation_status": rec.get("annotation_status", "model_generated"),
            "data": rec["data"],
        }

    def _ensure_rag(self, profile: str) -> dict[str, Any]:
        if profile not in {"plain", "metadata"}:
            raise ValueError(f"Unknown RAG profile: {profile!r}")
        if profile in self._rag:
            return self._rag[profile]
        pdir = self.data_dir / "rag" / profile
        chunks_path = pdir / "chunks.jsonl"
        docs_path = pdir / "documents.jsonl"
        emb_path = pdir / "embeddings.npy"
        assert_not_forbidden_path(chunks_path)
        assert_not_forbidden_path(docs_path)
        chunks = [json.loads(l) for l in chunks_path.open(encoding="utf-8") if l.strip()]
        docs: dict[str, dict[str, Any]] = {}
        self._load_jsonl_indexed(docs_path, docs)
        vectors = np.load(emb_path, allow_pickle=False).astype(np.float32)
        # Normalize row vectors explicitly (metadata norms vary 0.999756..1.000501).
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)
        unit_vectors = vectors / norms
        self._rag[profile] = {"chunks": chunks, "docs": docs, "vectors": unit_vectors}
        return self._rag[profile]

    def search_rag_vector(
        self,
        profile: str,
        query_vector: np.ndarray,
        *,
        top_k: int = 5,
    ) -> list[dict[str, Any]]:
        cap_id = f"rag:{profile}"
        disabled_reason = self.registry.is_disabled(cap_id)
        if disabled_reason:
            raise CapabilityUnavailableError(f"RAG profile {profile} unavailable: {disabled_reason}")
        rag = self._ensure_rag(profile)
        q = query_vector.astype(np.float32)
        qnorm = float(np.linalg.norm(q))
        if qnorm > 0:
            q = q / qnorm
        scores = rag["vectors"] @ q
        k = min(top_k, len(scores))
        idx = np.argpartition(-scores, k - 1)[:k]
        idx = idx[np.argsort(-scores[idx])]
        results: list[dict[str, Any]] = []
        for i in idx:
            ch = rag["chunks"][int(i)]
            # Explicitly return `text` as citable source passage; `context_text` stays flagged non-evidence!
            results.append({
                "chunk_id": ch["chunk_id"],
                "document_id": ch["document_id"],
                "source_version": ch["source_version"],
                "source_start": ch["source_start"],
                "source_end": ch["source_end"],
                "source_text_sha256": ch["source_text_sha256"],
                "score": round(float(scores[int(i)]), 6),
                "text": ch["text"],
                "context_text": ch.get("context_text"),
                "metadata": ch.get("metadata") or {},
                "profile": profile,
                "is_generated_context": False,
            })
        self.registry.record_success(cap_id)
        return results

    def search_rag_query(
        self, profile: str, query: str, *, top_k: int = 5, allow_download: bool = True
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        vec, meta = self.encoder.encode(query, allow_download=allow_download)
        hits = self.search_rag_vector(profile, vec, top_k=top_k)
        return hits, meta

    def search_bm25(self, query: str, *, top_k: int = 5) -> list[dict[str, Any]]:
        cap_id = "bm25:judgments"
        disabled_reason = self.registry.is_disabled(cap_id)
        if disabled_reason:
            raise CapabilityUnavailableError(f"BM25 unavailable: {disabled_reason}")
        if self._bm25 is None:
            corpus: list[list[str]] = []
            ids: list[str] = []
            for did, rec in self.judgments.items():
                corpus.append(_tokenize(f"{rec.get('title', '')} {rec.get('text', '')}"))
                ids.append(did)
            self._bm25 = BM25Okapi(corpus)
            self._bm25_doc_ids = ids
        q_tokens = _tokenize(query)
        scores = self._bm25.get_scores(q_tokens)
        k = min(top_k, len(scores))
        idx = np.argpartition(-scores, k - 1)[:k]
        idx = idx[np.argsort(-scores[idx])]
        out: list[dict[str, Any]] = []
        for i in idx:
            did = self._bm25_doc_ids[int(i)]
            rec = self.judgments[did]
            out.append({
                "document_id": did,
                "title": rec.get("title", ""),
                "decision_date": rec.get("decision_date"),
                "source_version": "clean_v1",
                "source_text_sha256": rec["text_sha256"],
                "score": round(float(scores[int(i)]), 4),
            })
        self.registry.record_success(cap_id)
        return out
