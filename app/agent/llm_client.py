"""OpenAI-compatible chat client.

The same client talks to Groq, Gemini's OpenAI endpoint, or a local server.
Token counts and cost are recorded only when the provider and the operator
actually supplied them. A missing price or a missing usage object stays NULL.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable

from app.config import Settings
from app.telemetry import TelemetryStore, compute_cost_usd


class LLMNotConfigured(RuntimeError):
    """LLM_API_KEY or LLM_API_BASE is empty. The actor should use the heuristic."""


@dataclass(frozen=True)
class LLMResponse:
    """One completion. Token fields are None when the provider omitted usage."""

    text: str
    tokens_in: int | None
    tokens_out: int | None
    latency_ms: int
    model: str


class LLMClient:
    """Thin wrapper. `client_factory` exists so tests can avoid the network."""

    def __init__(
        self,
        settings: Settings,
        telemetry: TelemetryStore | None = None,
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.settings = settings
        self.telemetry = telemetry
        self.client_factory = client_factory

    def chat(self, messages: list[dict[str, str]], *, model_slot: str = "v2") -> LLMResponse:
        """Send one chat completion. `model_slot` selects LLM_MODEL_V1 or LLM_MODEL_V2."""
        if not self.settings.llm_configured:
            raise LLMNotConfigured("LLM_API_KEY or LLM_API_BASE is empty")
        model = self.settings.llm_model_v2 if model_slot == "v2" else self.settings.llm_model_v1
        started = time.perf_counter()
        try:
            client = (self.client_factory or self._default_client)()
            response = client.chat.completions.create(model=model, temperature=0, messages=messages)
            text = response.choices[0].message.content or ""
            usage = getattr(response, "usage", None)
            tokens_in = _as_int(getattr(usage, "prompt_tokens", None)) if usage is not None else None
            tokens_out = _as_int(getattr(usage, "completion_tokens", None)) if usage is not None else None
        except Exception:
            latency_ms = int((time.perf_counter() - started) * 1000)
            self._record("llm_error", latency_ms, None, None, None, error_count=1, detail=model)
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        cost = compute_cost_usd(
            tokens_in,
            tokens_out,
            self.settings.price_input_per_mtok,
            self.settings.price_output_per_mtok,
        )
        self._record("llm", latency_ms, tokens_in, tokens_out, cost, error_count=0, detail=model)
        return LLMResponse(text=text, tokens_in=tokens_in, tokens_out=tokens_out, latency_ms=latency_ms, model=model)

    def _default_client(self) -> Any:
        from openai import OpenAI

        return OpenAI(base_url=self.settings.llm_api_base, api_key=self.settings.llm_api_key)

    def _record(
        self,
        kind: str,
        latency_ms: int,
        tokens_in: int | None,
        tokens_out: int | None,
        cost: float | None,
        *,
        error_count: int,
        detail: str,
    ) -> None:
        if self.telemetry is None:
            return
        self.telemetry.record_event(
            kind,
            latency_ms=latency_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost,
            error_count=error_count,
            detail=detail,
        )


def _as_int(value: object) -> int | None:
    if value is None:
        return None
    return int(value)
