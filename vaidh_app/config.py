"""Runtime configuration, paths, and secret-safe LLM settings.

Secrets are loaded from `.env` via python-dotenv and are NEVER printed or logged.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "VAIDH_Agentic_AI_Data_230"
RUNS_DIR = REPO_ROOT / "runs"
RESULTS_DIR = REPO_ROOT / "results"
EMBEDDING_CACHE_DIR = REPO_ROOT / ".cache" / "query_embeddings"

BGE_M3_MODEL_ID = "BAAI/bge-m3"
BGE_M3_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"

# Hard safety rule: evaluation-only files are NEVER accessed by Zone A (agent) or Zone B (dev opt).
FORBIDDEN_EVAL_FILES = frozenset({
    (DATA_DIR / "common" / "expected.json").resolve(),
    (DATA_DIR / "research" / "reference_evidence.json").resolve(),
})

load_dotenv(REPO_ROOT / ".env", override=False)


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class ModelTierConfig:
    """Inference settings for an adaptive routing tier."""
    tier: str  # "T0_det" | "T1_fast" | "T2_deep"
    model: str
    temperature: float
    max_output_tokens: int
    context_token_cap: int
    cost_per_1k_input_usd: float | None = None
    cost_per_1k_output_usd: float | None = None


@dataclass(frozen=True)
class RuntimeConfig:
    provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "").strip().lower())
    model_fast: str = field(default_factory=lambda: os.getenv("LLM_MODEL_FAST", "").strip())
    model_deep: str = field(default_factory=lambda: os.getenv("LLM_MODEL_DEEP", "").strip())
    ollama_base_url: str = field(default_factory=lambda: os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").strip())
    llm_timeout_seconds: float = field(default_factory=lambda: float(os.getenv("LLM_TIMEOUT_SECONDS", "60")))
    llm_max_retries: int = field(default_factory=lambda: int(os.getenv("LLM_MAX_RETRIES", "2")))
    llm_min_interval_seconds: float = field(default_factory=lambda: float(os.getenv("LLM_MIN_INTERVAL_SECONDS", "0.5")))
    llm_max_429_wait_seconds: float = field(default_factory=lambda: float(os.getenv("LLM_MAX_429_WAIT_SECONDS", "60")))
    llm_allow_tier_spillover: bool = field(default_factory=lambda: _bool_env("LLM_ALLOW_TIER_SPILLOVER", False))
    llm_response_cache_enabled: bool = field(default_factory=lambda: _bool_env("LLM_RESPONSE_CACHE_ENABLED", False))
    bge_m3_device: str = field(default_factory=lambda: os.getenv("BGE_M3_DEVICE", "cpu").strip())
    bge_m3_local_dir: Path | None = field(
        default_factory=lambda: Path(os.getenv("BGE_M3_LOCAL_DIR", "").strip()) if os.getenv("BGE_M3_LOCAL_DIR", "").strip() else Path("D:/hf_cache/local_bge_m3")
    )
    embedding_cache_dir: Path = field(
        default_factory=lambda: Path(os.getenv("EMBEDDING_CACHE_DIR", str(EMBEDDING_CACHE_DIR)))
    )
    enable_dev_inspector: bool = field(
        default_factory=lambda: _bool_env("VAIDH_ENABLE_DEV_INSPECTOR", False)
    )
    temperature_override: float | None = None

    def get_api_key(self) -> str | None:
        """Return API key for the active provider without exposing it in repr/logs."""
        key_map = {
            "gemini": "GEMINI_API_KEY",
            "groq": "GROQ_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
            "openai": "OPENAI_API_KEY",
        }
        env_var = key_map.get(self.provider)
        if not env_var:
            return None
        val = os.getenv(env_var, "").strip()
        return val or None

    def is_llm_configured(self) -> bool:
        if not self.provider:
            return False
        if self.provider == "ollama":
            return bool(self.model_fast or self.model_deep)
        return self.get_api_key() is not None and bool(self.model_fast or self.model_deep)

    def tier_config(self, tier: str) -> ModelTierConfig:
        if tier == "T0_det":
            return ModelTierConfig("T0_det", "deterministic", 0.0, 0, 0, 0.0, 0.0)
        if tier == "T1_fast":
            return ModelTierConfig(
                "T1_fast",
                self.model_fast or self.model_deep or "unconfigured",
                temperature=0.0 if self.temperature_override is None else self.temperature_override,
                max_output_tokens=1024,
                context_token_cap=6000,
            )
        return ModelTierConfig(
            "T2_deep",
            self.model_deep or self.model_fast or "unconfigured",
            temperature=0.1 if self.temperature_override is None else self.temperature_override,
            max_output_tokens=2048,
            context_token_cap=12000,
        )

    def safe_summary(self) -> dict:
        """Secret-free configuration snapshot suitable for traces and manifests."""
        return {
            "provider": self.provider or None,
            "api_key_present": self.get_api_key() is not None,
            "model_fast": self.model_fast or None,
            "model_deep": self.model_deep or None,
            "llm_timeout_seconds": self.llm_timeout_seconds,
            "llm_max_retries": self.llm_max_retries,
            "llm_min_interval_seconds": self.llm_min_interval_seconds,
            "llm_response_cache_enabled": self.llm_response_cache_enabled,
            "bge_m3_device": self.bge_m3_device,
            "bge_m3_model_id": BGE_M3_MODEL_ID,
            "bge_m3_revision": BGE_M3_REVISION,
            "enable_dev_inspector": self.enable_dev_inspector,
        }


def assert_not_forbidden_path(path: Path) -> None:
    """Guard preventing runtime code from opening evaluation-only files."""
    resolved = path.resolve()
    if resolved in FORBIDDEN_EVAL_FILES:
        raise PermissionError(
            f"BLOCKED: runtime/dev code must never read evaluation-only file: {resolved.name}"
        )
