"""Unified metered LLM client + adaptive computation/model router.

Security & measurement rules:
- API keys come solely from `.env` via RuntimeConfig and are NEVER logged or printed.
- Response caching is OFF by default for independent measured trials and repeated runs.
- Every call (including retries and failures) is counted and persisted in SQLite `usage_events`.
- Cost is `null` unless verified per-token pricing is explicitly supplied — never fabricated.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from .config import ModelTierConfig, RuntimeConfig


@dataclass
class LLMResponse:
    text: str
    model: str
    tier: str
    input_tokens: int
    output_tokens: int
    elapsed_seconds: float
    cache_hit: bool = False
    cost: float | None = None
    raw_meta: dict[str, Any] | None = None


class LLMNotConfiguredError(RuntimeError):
    """Raised when live LLM inference is requested without a configured provider/key."""


class BudgetExhaustedError(RuntimeError):
    """Raised when a call would exceed the run's model-call cap or wall-clock deadline."""


class AdaptiveModelRouter:
    """Signal-driven compute & model tier router (`T0_det` / `T1_fast` / `T2_deep`).

    Never bypasses ACL, approval, or integrity checks to save tokens.
    """

    def choose_tier(
        self,
        *,
        task_kind: str,
        complexity: float = 0.3,
        unresolved_deps: int = 0,
        conflicting_evidence: bool = False,
        uncertainty: float = 0.2,
        remaining_model_calls: int = 20,
        capability_degraded: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        if task_kind in {"acl_check", "offset_verify", "idempotency_check", "blast_radius", "hash_check"}:
            return "T0_det", {"reason": "deterministic_invariant_check"}

        # Hard budget floor: never exceed remaining budget; stay lean when <= 2 calls left.
        if remaining_model_calls <= 0:
            return "T0_det", {"reason": "budget_exhausted_no_llm_call_remaining"}

        score = (
            0.35 * min(max(complexity, 0.0), 1.0)
            + 0.25 * min(unresolved_deps / 4.0, 1.0)
            + 0.20 * (1.0 if conflicting_evidence else 0.0)
            + 0.15 * min(max(uncertainty, 0.0), 1.0)
            + 0.05 * (1.0 if capability_degraded else 0.0)
        )
        if remaining_model_calls <= 2:
            return "T1_fast", {"reason": "tight_budget_clamp", "score": round(score, 3), "remaining": remaining_model_calls}
        if score >= 0.55 or conflicting_evidence:
            return "T2_deep", {"reason": "high_complexity_or_conflict", "score": round(score, 3), "remaining": remaining_model_calls}
        return "T1_fast", {"reason": "standard_complexity", "score": round(score, 3), "remaining": remaining_model_calls}


class MeteredLLMClient:
    """Provider-agnostic REST LLM client with strict metering, retries, and opt-in cache."""

    def __init__(
        self,
        config: RuntimeConfig | None = None,
        *,
        use_cache: bool = False,
        cache_dir: Path | None = None,
        usage_sink: Any = None,
        budget_cap: int | None = None,
        deadline_ts: float | None = None,
    ) -> None:
        self.config = config or RuntimeConfig()
        self.use_cache = use_cache
        self.cache_dir = cache_dir
        self.usage_sink = usage_sink  # optional SQLiteStore
        self.budget_cap = budget_cap
        self.deadline_ts = deadline_ts
        self.router = AdaptiveModelRouter()
        self._last_call_ts: float = 0.0

        # Cumulative run metrics
        self.model_calls: int = 0
        self.input_tokens: int = 0
        self.output_tokens: int = 0
        self.cache_hits: int = 0
        self.total_elapsed_seconds: float = 0.0
        self.total_cost: float | None = None
        self.last_model: str = self.config.model_fast or self.config.model_deep or "unconfigured"

    def _estimate_cost(self, tier_cfg: ModelTierConfig, in_tok: int, out_tok: int) -> float | None:
        if tier_cfg.cost_per_1k_input_usd is None or tier_cfg.cost_per_1k_output_usd is None:
            return None
        return round((in_tok / 1000.0) * tier_cfg.cost_per_1k_input_usd + (out_tok / 1000.0) * tier_cfg.cost_per_1k_output_usd, 6)

    def _cache_key(self, tier_cfg: ModelTierConfig, system_prompt: str, user_prompt: str, json_mode: bool) -> str:
        raw = json.dumps(
            {
                "provider": self.config.provider,
                "model": tier_cfg.model,
                "temp": tier_cfg.temperature,
                "system": system_prompt,
                "user": user_prompt,
                "json_mode": json_mode,
            },
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _record_usage(self, kind: str, resp: LLMResponse) -> None:
        if resp.cache_hit:
            self.cache_hits += 1
        else:
            self.model_calls += 1
            self.input_tokens += resp.input_tokens
            self.output_tokens += resp.output_tokens
            self.total_elapsed_seconds += resp.elapsed_seconds
            self.last_model = resp.model
            if resp.cost is not None:
                self.total_cost = round((self.total_cost or 0.0) + resp.cost, 6)
        if self.usage_sink is not None:
            self.usage_sink.conn.execute(
                "INSERT INTO usage_events (ts, kind, model, tier, input_tokens, output_tokens, cache_hit, elapsed_seconds, cost) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    kind,
                    resp.model,
                    resp.tier,
                    resp.input_tokens,
                    resp.output_tokens,
                    int(resp.cache_hit),
                    resp.elapsed_seconds,
                    resp.cost,
                ),
            )

    def remaining_budget(self) -> int:
        if self.budget_cap is None:
            return 999
        return max(0, self.budget_cap - self.model_calls)

    def remaining_seconds(self) -> float | None:
        if self.deadline_ts is None:
            return None
        return max(0.0, self.deadline_ts - time.monotonic())

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: str = "T1_fast",
        json_mode: bool = False,
        kind: str = "inference",
    ) -> LLMResponse:
        if not self.config.is_llm_configured():
            raise LLMNotConfiguredError(
                "LLM provider/API key not configured. Copy `.env.example` to `.env`, set LLM_PROVIDER, model name(s), and API key."
            )
        if self.budget_cap is not None and self.model_calls >= self.budget_cap:
            raise BudgetExhaustedError(f"Model call budget exhausted ({self.model_calls}/{self.budget_cap}).")
        rem_s = self.remaining_seconds()
        if rem_s is not None and rem_s < 2.0:
            raise BudgetExhaustedError(f"Wall-clock deadline nearly reached ({rem_s:.1f}s remaining).")

        tier_cfg = self.config.tier_config(tier)
        cache_path: Path | None = None
        if self.use_cache and self.cache_dir is not None:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            cache_path = self.cache_dir / f"{self._cache_key(tier_cfg, system_prompt, user_prompt, json_mode)}.json"
            if cache_path.exists():
                cached = json.loads(cache_path.read_text(encoding="utf-8"))
                resp = LLMResponse(
                    text=cached["text"],
                    model=cached["model"],
                    tier=tier,
                    input_tokens=cached["input_tokens"],
                    output_tokens=cached["output_tokens"],
                    elapsed_seconds=0.0,
                    cache_hit=True,
                    cost=0.0,
                )
                self._record_usage(kind, resp)
                return resp

        # Respect rate-limit pacing between fresh calls (clamped to remaining deadline!)
        since = time.monotonic() - self._last_call_ts
        if since < self.config.llm_min_interval_seconds:
            sleep_for = self.config.llm_min_interval_seconds - since
            rem_p = self.remaining_seconds()
            if rem_p is not None:
                sleep_for = min(sleep_for, max(0.0, rem_p - 3.0))
            if sleep_for > 0:
                time.sleep(sleep_for)

        last_err: Exception | None = None
        for attempt in range(self.config.llm_max_retries + 1):
            if self.budget_cap is not None and self.model_calls >= self.budget_cap:
                raise BudgetExhaustedError(f"Model call budget exhausted during retry ({self.model_calls}/{self.budget_cap}).")
            t0 = time.monotonic()
            try:
                text, in_tok, out_tok = self._dispatch_http(tier_cfg, system_prompt, user_prompt, json_mode)
                elapsed = round(time.monotonic() - t0, 4)
                self._last_call_ts = time.monotonic()
                cost = self._estimate_cost(tier_cfg, in_tok, out_tok)
                resp = LLMResponse(
                    text=text,
                    model=tier_cfg.model,
                    tier=tier,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    elapsed_seconds=elapsed,
                    cache_hit=False,
                    cost=cost,
                )
                self._record_usage(kind, resp)
                if cache_path is not None:
                    cache_path.write_text(
                        json.dumps({"text": text, "model": tier_cfg.model, "input_tokens": in_tok, "output_tokens": out_tok}),
                        encoding="utf-8",
                    )
                return resp
            except Exception as exc:
                elapsed = round(time.monotonic() - t0, 4)
                self._last_call_ts = time.monotonic()
                # Failed calls MUST be counted per EVALUATION_GUIDE.md
                http_status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                non_retryable_http = http_status in {400, 401, 403, 404, 413, 414, 422}
                err_tag = f"{kind}_http_{http_status}" if http_status is not None else f"{kind}_error"
                self._record_usage(
                    err_tag,
                    LLMResponse(text="", model=tier_cfg.model, tier=tier, input_tokens=0, output_tokens=0, elapsed_seconds=elapsed, cache_hit=False, cost=None),
                )
                last_err = exc
                if non_retryable_http:
                    # Fail fast on deterministic 4xx errors instead of burning retry/synthesis budget!
                    break
                if attempt < self.config.llm_max_retries:
                    wait_s = min(2.0 ** attempt, 8.0)
                    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 429:
                        ra = exc.response.headers.get("retry-after")
                        if ra:
                            try:
                                wait_s = min(float(ra) + 0.5, 60.0)
                            except ValueError:
                                pass
                        else:
                            wait_s = 12.0
                    rem_r = self.remaining_seconds()
                    if rem_r is not None:
                        if rem_r < 5.0:
                            break
                        wait_s = min(wait_s, max(0.0, rem_r - 5.0))
                    if wait_s > 0:
                        time.sleep(wait_s)
        raise RuntimeError(f"LLM call failed after {self.config.llm_max_retries + 1} attempts: {type(last_err).__name__}: {last_err}")

    def _dispatch_http(
        self, tier_cfg: ModelTierConfig, system_prompt: str, user_prompt: str, json_mode: bool
    ) -> tuple[str, int, int]:
        prov = self.config.provider
        timeout = self.config.llm_timeout_seconds

        if prov == "gemini":
            key = self.config.get_api_key()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{tier_cfg.model}:generateContent"
            body: dict[str, Any] = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {
                    "temperature": tier_cfg.temperature,
                    "maxOutputTokens": tier_cfg.max_output_tokens,
                },
            }
            if json_mode:
                body["generationConfig"]["responseMimeType"] = "application/json"
            with httpx.Client(timeout=timeout) as client:
                r = client.post(url, params={"key": key}, json=body)
                r.raise_for_status()
                data = r.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            meta = data.get("usageMetadata", {})
            return text, int(meta.get("promptTokenCount", 0)), int(meta.get("candidatesTokenCount", 0))

        if prov in {"groq", "openrouter", "openai"}:
            key = self.config.get_api_key()
            base = {
                "groq": "https://api.groq.com/openai/v1/chat/completions",
                "openrouter": "https://openrouter.ai/api/v1/chat/completions",
                "openai": "https://api.openai.com/v1/chat/completions",
            }[prov]
            body = {
                "model": tier_cfg.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": tier_cfg.temperature,
                "max_tokens": tier_cfg.max_output_tokens,
            }
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            with httpx.Client(timeout=timeout) as client:
                r = client.post(base, headers=headers, json=body)
                r.raise_for_status()
                data = r.json()
            msg = data["choices"][0]["message"]
            text = msg.get("content") or ""
            usage = data.get("usage", {})
            return text, int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))

        if prov == "ollama":
            url = f"{self.config.ollama_base_url.rstrip('/')}/api/chat"
            body = {
                "model": tier_cfg.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
                "options": {"temperature": tier_cfg.temperature, "num_predict": tier_cfg.max_output_tokens},
            }
            if json_mode:
                body["format"] = "json"
            with httpx.Client(timeout=timeout) as client:
                r = client.post(url, json=body)
                r.raise_for_status()
                data = r.json()
            text = data["message"]["content"]
            return text, int(data.get("prompt_eval_count", 0)), int(data.get("eval_count", 0))

        raise ValueError(f"Unsupported LLM_PROVIDER: {prov!r}")
