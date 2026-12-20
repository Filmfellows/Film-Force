"""Dual-provider LLM layer (Google Gemini + Anthropic Claude).

Features:
- Swappable provider interface (`LLMProvider` protocol)
- Model tiering (`deep` | `standard` | `fast`) with env-var overrides
- Forced structured output validated into Pydantic schemas
- Thread-safe RPM pacing (essential for Gemini free tier with concurrent agents)
- Exponential backoff with jitter for transient 429 / 5xx / timeout errors
- Hard per-run call and token budget caps
- Token usage, latency, and approximate USD cost tracking + optional JSON logging
"""
from __future__ import annotations

import os
import random
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol, TypeVar

from pydantic import BaseModel

from filmforce.core.logging_utils import emit_event

T = TypeVar("T", bound=BaseModel)

# Default model tiers (override via environment variables without code changes)
ANTHROPIC_DEFAULTS = {
    "deep": "claude-opus-5-5",
    "standard": "claude-sonnet-5-5",
    "fast": "claude-haiku-5-5",
}

GEMINI_DEFAULTS = {
    "deep": "gemini-3.5-flash-lite",
    "standard": "gemini-3.5-flash-lite",
    "fast": "gemini-3.5-flash-lite",
}

# Approximate USD per 1M tokens (input, output) for cost estimates
MODEL_PRICING_USD_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.10, 0.40),
    "gemini-2.5-flash": (0.30, 2.50),
    "gemini-2.5-pro": (1.25, 10.00),
    "claude-haiku-5-5": (0.80, 4.00),
    "claude-sonnet-5-5": (3.00, 15.00),
    "claude-opus-5-5": (15.00, 75.00),
}


class BudgetExceededError(RuntimeError):
    """Raised when a run hits its configured max-call or max-token safety cap."""


@dataclass
class ProviderResponse:
    parsed: BaseModel
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMProvider(Protocol):
    name: str

    def model_for(self, tier: str) -> str: ...

    def structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        tool_name: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> ProviderResponse: ...


def _is_retryable(exc: Exception) -> bool:
    """Detect rate-limit (429), transient server (5xx), or network timeout errors."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status, int) and status in (408, 429, 500, 502, 503, 504):
        return True
    name = type(exc).__name__.lower()
    if any(k in name for k in ("ratelimit", "resourceexhausted", "overloaded", "timeout", "apiconnection")):
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "quota", "rate limit", "resource_exhausted", "503", "unavailable", "timed out"))


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    in_price, out_price = MODEL_PRICING_USD_PER_1M.get(model, (0.0, 0.0))
    return (input_tokens * in_price + output_tokens * out_price) / 1_000_000.0


class _RateLimiter:
    """Thread-safe minimum-interval request pacer."""

    def __init__(self, rpm: float, clock: Callable[[], float] = time.monotonic,
                 sleeper: Callable[[float], None] = time.sleep) -> None:
        self.rpm = float(rpm)
        self._clock = clock
        self._sleeper = sleeper
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait(self) -> None:
        if self.rpm <= 0:
            return
        interval = 60.0 / self.rpm
        with self._lock:
            now = self._clock()
            delay = self._next_allowed - now
            if delay > 0:
                self._next_allowed = self._next_allowed + interval
            else:
                delay = 0.0
                self._next_allowed = now + interval
        if delay > 0:
            self._sleeper(delay)


class GeminiProvider:
    """Google Gemini adapter built on the official `google-genai` SDK."""

    name = "gemini"

    def __init__(self, client: Any = None, api_key: str | None = None) -> None:
        self._client = client
        self._api_key = api_key

    def model_for(self, tier: str) -> str:
        base = os.environ.get("FILMFORCE_GEMINI_MODEL") or GEMINI_DEFAULTS.get(tier, "gemini-3.5-flash-lite")
        if tier == "deep":
            return os.environ.get("FILMFORCE_GEMINI_MODEL_DEEP") or base
        if tier == "fast":
            return os.environ.get("FILMFORCE_GEMINI_MODEL_FAST") or base
        return base

    @property
    def client(self) -> Any:
        if self._client is None:
            key = self._api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
            if not key:
                raise RuntimeError("GEMINI_API_KEY is not set (or run with --offline).")
            from google import genai

            self._client = genai.Client(api_key=key)
        return self._client

    def structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        tool_name: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> ProviderResponse:
        try:
            from google.genai import types
        except ImportError as exc:
            raise RuntimeError(
                "Gemini provider requires 'google-genai'. Install with: python -m pip install google-genai"
            ) from exc

        cfg = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            max_output_tokens=max_tokens,
            temperature=0.2,
        )
        # Apply HTTP timeout if supported by the installed SDK version
        try:
            cfg.http_options = types.HttpOptions(timeout=int(timeout_seconds * 1000))
        except Exception:
            pass

        resp = self.client.models.generate_content(
            model=model,
            contents=user,
            config=cfg,
        )
        text = getattr(resp, "text", None)
        if text:
            parsed = schema.model_validate_json(text)
        elif getattr(resp, "parsed", None) is not None:
            raw_parsed = resp.parsed
            parsed = raw_parsed if isinstance(raw_parsed, schema) else schema.model_validate(raw_parsed)
        else:
            raise RuntimeError("Gemini returned no structured output.")

        meta = getattr(resp, "usage_metadata", None)
        in_tok = int(getattr(meta, "prompt_token_count", 0) or 0)
        out_tok = int(getattr(meta, "candidates_token_count", 0) or 0)
        return ProviderResponse(parsed=parsed, model=model, input_tokens=in_tok, output_tokens=out_tok)


class AnthropicProvider:
    """Anthropic Claude adapter using forced tool-use structured output."""

    name = "anthropic"

    def __init__(self, client: Any = None, api_key: str | None = None) -> None:
        self._client = client
        self._api_key = api_key

    def model_for(self, tier: str) -> str:
        env_key = f"FILMFORCE_ANTHROPIC_MODEL_{tier.upper()}"
        return os.environ.get(env_key) or ANTHROPIC_DEFAULTS[tier]

    @property
    def client(self) -> Any:
        if self._client is None:
            key = self._api_key or os.environ.get("ANTHROPIC_API_KEY")
            if not key:
                raise RuntimeError("ANTHROPIC_API_KEY is not set (or run with --offline).")
            import anthropic

            self._client = anthropic.Anthropic(api_key=key, max_retries=0)
        return self._client

    def structured(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        tool_name: str,
        max_tokens: int,
        timeout_seconds: float,
    ) -> ProviderResponse:
        resp = self.client.messages.create(
            model=model,
            max_tokens=max_tokens,
            timeout=timeout_seconds,
            system=system,
            messages=[{"role": "user", "content": user}],
            tools=[{
                "name": tool_name,
                "description": f"Submit the final {schema.__name__}.",
                "input_schema": schema.model_json_schema(),
            }],
            tool_choice={"type": "tool", "name": tool_name},
        )
        in_tok = int(getattr(resp.usage, "input_tokens", 0) or 0)
        out_tok = int(getattr(resp.usage, "output_tokens", 0) or 0)
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use":
                return ProviderResponse(
                    parsed=schema.model_validate(block.input),
                    model=model,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                )
        raise RuntimeError("Anthropic returned no structured output.")


def make_provider(name: str) -> LLMProvider:
    norm = name.strip().lower()
    if norm == "gemini":
        return GeminiProvider()
    if norm == "anthropic":
        return AnthropicProvider()
    raise ValueError(f"Unsupported LLM provider '{name}'. Expected 'gemini' or 'anthropic'.")


class LLM:
    """Unified facade over an LLMProvider with pacing, retries, caps, and telemetry."""

    def __init__(
        self,
        provider: str | LLMProvider | None = None,
        *,
        rpm: float | None = None,
        max_retries: int | None = None,
        timeout_seconds: float | None = None,
        max_calls: int | None = None,
        max_tokens: int | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if provider is None:
            provider_name = os.environ.get("FILMFORCE_PROVIDER", "gemini")
            self._provider: LLMProvider = make_provider(provider_name)
        elif isinstance(provider, str):
            self._provider = make_provider(provider)
        else:
            self._provider = provider

        if rpm is None:
            default_rpm = float(os.environ.get("FILMFORCE_GEMINI_RPM", "4")) if self._provider.name == "gemini" else 0.0
            rpm = default_rpm
        self.rpm = float(rpm)
        self.max_retries = int(
            max_retries if max_retries is not None else os.environ.get("FILMFORCE_MAX_RETRIES", "3")
        )
        self.timeout_seconds = float(
            timeout_seconds if timeout_seconds is not None else os.environ.get("FILMFORCE_TIMEOUT_SECONDS", "60")
        )
        self.max_calls = int(
            max_calls if max_calls is not None else os.environ.get("FILMFORCE_MAX_CALLS", "100")
        )
        self.max_tokens = int(
            max_tokens if max_tokens is not None else os.environ.get("FILMFORCE_MAX_TOKENS", "500000")
        )

        self._sleeper = sleeper
        self._clock = clock
        self._limiter = _RateLimiter(self.rpm, clock=clock, sleeper=sleeper)
        self._lock = threading.Lock()

        self.calls = 0
        self.retries = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.total_latency_ms = 0.0
        self.estimated_cost_usd = 0.0

    @property
    def provider_name(self) -> str:
        return self._provider.name

    def usage_summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "provider": self._provider.name,
                "calls": self.calls,
                "retries": self.retries,
                "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "total_tokens": self.input_tokens + self.output_tokens,
                "estimated_cost_usd": round(self.estimated_cost_usd, 6),
                "total_latency_ms": round(self.total_latency_ms, 1),
            }

    def structured(
        self,
        *,
        tier: str,
        system: str,
        user: str,
        schema: type[T],
        tool_name: str = "submit",
        max_tokens: int = 2000,
    ) -> T:
        if tier not in ("deep", "standard", "fast"):
            raise ValueError(f"Unknown model tier '{tier}'. Expected deep | standard | fast.")
        model = self._provider.model_for(tier)

        with self._lock:
            if self.calls >= self.max_calls:
                raise BudgetExceededError(f"Call budget exceeded ({self.calls}/{self.max_calls}).")
            total_used = self.input_tokens + self.output_tokens
            if total_used >= self.max_tokens:
                raise BudgetExceededError(f"Token budget exceeded ({total_used}/{self.max_tokens}).")
            self.calls += 1

        last_exc: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._limiter.wait()
            t0 = self._clock()
            try:
                resp = self._provider.structured(
                    model=model,
                    system=system,
                    user=user,
                    schema=schema,
                    tool_name=tool_name,
                    max_tokens=max_tokens,
                    timeout_seconds=self.timeout_seconds,
                )
                latency_ms = (self._clock() - t0) * 1000.0
                cost = estimate_cost_usd(resp.model, resp.input_tokens, resp.output_tokens)
                with self._lock:
                    self.input_tokens += resp.input_tokens
                    self.output_tokens += resp.output_tokens
                    self.total_latency_ms += latency_ms
                    self.estimated_cost_usd += cost
                emit_event(
                    "llm_call",
                    provider=self._provider.name,
                    model=resp.model,
                    tier=tier,
                    schema=schema.__name__,
                    attempt=attempt + 1,
                    latency_ms=round(latency_ms, 1),
                    input_tokens=resp.input_tokens,
                    output_tokens=resp.output_tokens,
                    estimated_cost_usd=round(cost, 6),
                    status="ok",
                )
                return resp.parsed  # type: ignore[return-value]
            except Exception as exc:
                last_exc = exc
                latency_ms = (self._clock() - t0) * 1000.0
                retryable = _is_retryable(exc) and attempt < self.max_retries
                emit_event(
                    "llm_call",
                    provider=self._provider.name,
                    model=model,
                    tier=tier,
                    schema=schema.__name__,
                    attempt=attempt + 1,
                    latency_ms=round(latency_ms, 1),
                    error_type=type(exc).__name__,
                    retryable=retryable,
                    status="retry" if retryable else "error",
                )
                if not retryable:
                    raise
                with self._lock:
                    self.retries += 1
                backoff = min(30.0, (2 ** attempt) * 1.5) + random.uniform(0.0, 0.5)
                self._sleeper(backoff)

        assert last_exc is not None
        raise last_exc
