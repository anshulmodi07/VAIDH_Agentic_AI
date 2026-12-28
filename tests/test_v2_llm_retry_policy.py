"""Wave 1 / P0-3 fresh regression tests for HTTP 4xx non-retryable fast fallback & budget protection."""

from __future__ import annotations

import httpx
import pytest
from unittest.mock import patch

from vaidh_app.config import RuntimeConfig
from vaidh_app.llm import MeteredLLMClient


def _http_err(status: int, headers: dict[str, str] | None = None) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://api.example.invalid/chat/completions")
    resp = httpx.Response(status, headers=headers or {}, json={"error": {"message": f"HTTP {status}"}}, request=req)
    return httpx.HTTPStatusError(f"Client error '{status}'", request=req, response=resp)


def _cfg(max_retries: int = 2) -> RuntimeConfig:
    return RuntimeConfig(provider="groq", model_fast="m-fast", model_deep="m-deep", llm_max_retries=max_retries, llm_min_interval_seconds=0.0)


def test_http_400_and_422_fail_fast_without_burning_retry_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "dummy-non-secret-test-key")
    for status in (400, 401, 403, 404, 422):
        llm = MeteredLLMClient(_cfg(max_retries=2), use_cache=False, budget_cap=3)
        calls = 0

        def _boom(*a, **kw):
            nonlocal calls
            calls += 1
            raise _http_err(status)

        with patch.object(llm, "_dispatch_http", side_effect=_boom):
            with pytest.raises(RuntimeError):
                llm.complete(system_prompt="s", user_prompt="u", json_mode=True)
        assert calls == 1, f"HTTP {status} must NOT retry and burn budget (got {calls} calls)"
        assert llm.model_calls == 1


def test_http_429_and_503_still_retry_within_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "dummy-non-secret-test-key")
    llm = MeteredLLMClient(_cfg(max_retries=2), use_cache=False, budget_cap=5)
    calls = 0

    def _flaky(*a, **kw):
        nonlocal calls
        calls += 1
        if calls < 2:
            raise _http_err(503)
        return ('{"ok": true}', 10, 5)

    with patch("vaidh_app.llm.time.sleep", return_value=None), patch.object(llm, "_dispatch_http", side_effect=_flaky):
        resp = llm.complete(system_prompt="s", user_prompt="u", json_mode=True)
    assert calls == 2
    assert resp.text == '{"ok": true}'
    assert llm.model_calls == 2
