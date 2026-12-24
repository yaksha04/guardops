"""OpenAI-compatible chat client.

The same client talks to Groq, Gemini's OpenAI endpoint, or a local server.
Token counts and cost are recorded only when the provider and the operator
actually supplied them. A missing price or a missing usage object stays NULL.
"""

from __future__ import annotations

import json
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
    # True when the text was rebuilt from a refused native tool call. That failed
    # request returned no usage, so its token counts are unknown.
    translated_tool_call: bool = False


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
            try:
                response = self._create_with_backoff(client, model, messages)
            except Exception as exc:
                translated = tool_call_from_error(exc)
                if translated is None:
                    raise
                # The provider refused a native tool call. Count the failed request,
                # whose usage it did not return, and hand the actor the same action
                # as the JSON text it expects.
                latency_ms = int((time.perf_counter() - started) * 1000)
                self._record("llm_tool_call_translated", latency_ms, None, None, None, error_count=1, detail=model)
                return LLMResponse(
                    text=translated,
                    tokens_in=None,
                    tokens_out=None,
                    latency_ms=latency_ms,
                    model=model,
                    translated_tool_call=True,
                )
            text = response.choices[0].message.content or ""
            if not text.strip():
                text = tool_call_from_message(response.choices[0].message) or ""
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

    def _create_with_backoff(self, client: Any, model: str, messages: list[dict[str, str]]) -> Any:
        """Call the provider. On 429, wait (Retry-After when given) and try again."""
        attempt = 0
        while True:
            try:
                return client.chat.completions.create(model=model, temperature=0, messages=messages)
            except Exception as exc:
                if getattr(exc, "status_code", None) != 429 or attempt >= MAX_RATE_LIMIT_RETRIES:
                    raise
                wait = retry_after_seconds(exc, attempt + 1)
                if wait is None:
                    # The provider asks for a longer wait than this run allows
                    # (for example a daily limit). Stop instead of retrying.
                    raise
                attempt += 1
                time.sleep(wait)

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


MAX_RATE_LIMIT_RETRIES = 8
MAX_RATE_LIMIT_WAIT_SEC = 1200.0


def retry_after_seconds(exc: Exception, attempt: int) -> float:
    """Seconds to wait after a 429. Uses Retry-After when the provider sends it."""
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is not None:
        raw = headers.get("retry-after")
        if raw:
            try:
                value = max(1.0, float(raw))
                return value if value <= MAX_RATE_LIMIT_WAIT_SEC else None
            except ValueError:
                pass
    return min(60.0, 5.0 * attempt)


def _action_json(name: object, arguments: object) -> str | None:
    if not isinstance(name, str) or not name:
        return None
    action = name.split(".")[-1]
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            arguments = {}
    if not isinstance(arguments, dict):
        arguments = {}
    return json.dumps({"thought": "native tool call", "action": action, "action_input": arguments})


def tool_call_from_error(exc: Exception) -> str | None:
    """Translate a provider 'tool_use_failed' error into the actor's JSON action text."""
    if getattr(exc, "status_code", None) != 400:
        return None
    body = getattr(exc, "body", None)
    error = body.get("error") if isinstance(body, dict) and isinstance(body.get("error"), dict) else body
    if not isinstance(error, dict) or error.get("code") != "tool_use_failed":
        return None
    failed = error.get("failed_generation")
    if not isinstance(failed, str):
        return None
    try:
        data = json.loads(failed)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    return _action_json(data.get("name"), data.get("arguments"))


def tool_call_from_message(message: object) -> str | None:
    """Translate native tool_calls on an empty message into the actor's JSON action text."""
    calls = getattr(message, "tool_calls", None) or []
    for call in calls:
        function = getattr(call, "function", None)
        if function is None:
            continue
        translated = _action_json(getattr(function, "name", None), getattr(function, "arguments", None))
        if translated:
            return translated
    return None
