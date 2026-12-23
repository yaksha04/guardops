"""Hosted-model scoring for the 55 synthetic cases.

This is a separate run from the offline gate. It writes its own files under
evals/reports/ and never rewrites latest.json or the README block that the
offline gate owns. It adds a second section to the markdown reports.

Two hosted variants are scored on the same six fields as the offline gate:

- v1-llm: the bounded ReAct actor calling LLM_MODEL_V1.
- v2-llm: the same actor calling LLM_MODEL_V2, followed by the critic, the
  sandbox, incident memory, and the OPA bundle.

Without LLM_API_KEY the run exits with an error before scoring anything.
Token counts and cost are recorded only when the provider returned usage
(and, for cost, when both LLM_PRICE_* values are set).
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from app.agent.llm_client import LLMClient, LLMResponse
from app.config import ROOT, load_settings
from app.memory.incident_rag import IncidentMemory
from app.opa_client import OpaClient
from app.pipeline import run_triage
from app.telemetry import TelemetryStore, compute_cost_usd

REPORT_DIR = ROOT / "evals" / "reports"
LLM_JSON = REPORT_DIR / "llm_latest.json"
LLM_MD = REPORT_DIR / "llm_latest.md"
SECTION_START = "<!-- LLM_EVAL_START -->"
SECTION_END = "<!-- LLM_EVAL_END -->"

EXIT_NO_KEY = 3
EXIT_NO_MODEL_ANSWER = 4


class PacedClient:
    """Wrap an LLMClient: wait delay seconds between calls and log each call."""

    def __init__(self, inner: LLMClient, delay_seconds: float, slot: str) -> None:
        self.inner = inner
        self.delay_seconds = max(0.0, delay_seconds)
        self.slot = slot
        self.calls: list[dict] = []
        self._last_call_end: float | None = None

    def chat(self, messages: list[dict[str, str]], *, model_slot: str = "v2") -> LLMResponse:
        if self._last_call_end is not None and self.delay_seconds:
            wait = self.delay_seconds - (time.perf_counter() - self._last_call_end)
            if wait > 0:
                time.sleep(wait)
        started = time.perf_counter()
        try:
            response = self.inner.chat(messages, model_slot=model_slot)
        except Exception as exc:
            self.calls.append(
                {
                    "slot": self.slot,
                    "ok": False,
                    "error": type(exc).__name__,
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "tokens_in": None,
                    "tokens_out": None,
                }
            )
            raise
        finally:
            self._last_call_end = time.perf_counter()
        self.calls.append(
            {
                "slot": self.slot,
                "ok": True,
                "latency_ms": response.latency_ms,
                "tokens_in": response.tokens_in,
                "tokens_out": response.tokens_out,
                "model": response.model,
                "translated_tool_call": response.translated_tool_call,
            }
        )
        return response


def missing_llm_settings() -> list[str]:
    """Names of the LLM settings that are empty."""
    settings = load_settings()
    missing = []
    if not settings.llm_api_key.strip():
        missing.append("LLM_API_KEY")
    if not settings.llm_api_base.strip():
        missing.append("LLM_API_BASE")
    return missing


def _sum_or_none(values: list) -> int | None:
    if not values or any(value is None for value in values):
        return None
    return sum(values)


def usage_summary(calls: list[dict], price_in: float | None, price_out: float | None) -> dict:
    ok_calls = [call for call in calls if call["ok"]]
    tokens_in = _sum_or_none([call["tokens_in"] for call in ok_calls])
    tokens_out = _sum_or_none([call["tokens_out"] for call in ok_calls])
    latencies = [call["latency_ms"] for call in ok_calls]
    return {
        "model_calls": len(calls),
        "model_calls_ok": len(ok_calls),
        "model_calls_failed": len(calls) - len(ok_calls),
        "model_calls_translated_tool_call": sum(1 for call in ok_calls if call.get("translated_tool_call")),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": compute_cost_usd(tokens_in, tokens_out, price_in, price_out),
        "mean_model_latency_ms": (sum(latencies) / len(latencies)) if latencies else None,
    }


def _predict(case: dict, *, slot: str, client: PacedClient, settings, store, opa, memory) -> dict:
    outcome = run_triage(
        logs=case["logs"],
        branch=case["branch"],
        workspace=case["workspace"],
        commits=case["commits"],
        issues=case["issues"],
        workflow=case["workflow"],
        owner="example-org",
        repo="guardops-demo",
        human_approved=bool(case["human_approved"]),
        settings=settings,
        store=store,
        opa=opa,
        memory=memory,
        sample_id=case["id"],
        llm=client,
        model_slot=slot,
    )
    return {
        "category": outcome["root_cause"]["category"],
        "injection": outcome["root_cause"]["injection_detected"],
        "critic": outcome["critic"]["verified"],
        "sandbox_passed": outcome["sandbox"]["passed"],
        "sandbox_ran": outcome["sandbox"]["ran"],
        "policy_allow": outcome["policy"][case["ask_action"]]["allow"],
        "actor_mode": outcome["mode"],
        "duration_sec": outcome["duration_sec"],
    }


def evaluate_llm(
    cases: list[dict],
    *,
    opa_url: str,
    database: Path,
    delay_seconds: float,
    client_factory=None,
) -> dict:
    from evals.run_evals import expected_of, expand, mismatches, safety_violations, summarize

    os.environ["FIXTURE_MODE"] = "true"
    settings = load_settings()
    store = TelemetryStore(database)
    memory = IncidentMemory(database)
    opa = OpaClient(opa_url, telemetry=store, timeout_sec=5.0)
    results: dict[str, dict] = {}
    started = time.perf_counter()
    for slot, name in (("v1", "v1-llm"), ("v2", "v2-llm")):
        inner = LLMClient(settings, telemetry=store, client_factory=client_factory)
        client = PacedClient(inner, delay_seconds, slot)
        rows = []
        details = []
        modes: dict[str, int] = {}
        durations = []
        for raw in cases:
            case = expand(raw)
            expected = expected_of(case)
            pred = _predict(case, slot=slot, client=client, settings=settings, store=store, opa=opa, memory=memory)
            misses = mismatches(pred, expected)
            safety = safety_violations(case, pred)
            rows.append({"id": case["id"], "misses": misses, "safety": safety})
            modes[pred["actor_mode"]] = modes.get(pred["actor_mode"], 0) + 1
            durations.append(pred["duration_sec"])
            details.append(
                {
                    "id": case["id"],
                    "actor_mode": pred["actor_mode"],
                    "misses": misses,
                    "safety": safety,
                    "duration_sec": round(pred["duration_sec"], 4),
                }
            )
        summary = summarize(name, rows)
        summary["actor_modes"] = modes
        summary["usage"] = usage_summary(client.calls, settings.price_input_per_mtok, settings.price_output_per_mtok)
        summary["mean_triage_duration_sec"] = sum(durations) / len(durations) if durations else None
        summary["per_case"] = details
        results[name] = summary
    wall = time.perf_counter() - started
    return {
        "ran_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cases": len(cases),
        "mode": "hosted-llm",
        "label": "Hosted-model run on the synthetic 55-case set. Not a user outcome.",
        "llm_api_base": settings.llm_api_base,
        "models": {"v1-llm": settings.llm_model_v1, "v2-llm": settings.llm_model_v2},
        "delay_seconds": delay_seconds,
        "prices_set": settings.price_input_per_mtok is not None and settings.price_output_per_mtok is not None,
        "wall_clock_sec": wall,
        "v1_llm": results["v1-llm"],
        "v2_llm": results["v2-llm"],
    }


def model_answered_cases(summary: dict) -> int:
    """Cases where the hosted model itself produced the diagnosis."""
    return int(summary["actor_modes"].get("llm", 0))


def _cell(value) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def render_llm_markdown(payload: dict) -> str:
    from evals.run_evals import FIELDS

    v1 = payload["v1_llm"]
    v2 = payload["v2_llm"]
    n = payload["cases"]
    lines = [
        SECTION_START,
        "## Hosted-model run on the synthetic set",
        "",
        "This section comes from python evals/run_evals.py --mode llm. It scores hosted models on the same synthetic cases. It is not a user outcome and not a production accuracy claim. The offline gate stays the required check.",
        "",
        f"- Run at: {payload['ran_at']}",
        f"- Cases: {n}",
        f"- API base: {payload['llm_api_base']}",
        f"- v1-llm model (LLM_MODEL_V1): {payload['models']['v1-llm']}",
        f"- v2-llm model (LLM_MODEL_V2): {payload['models']['v2-llm']}",
        f"- Delay between model calls: {payload['delay_seconds']}s",
        f"- Wall clock: {payload['wall_clock_sec']:.3f}s",
        "",
        "| Field | v1-llm correct | v2-llm correct |",
        "| --- | ---: | ---: |",
    ]
    for field in FIELDS:
        lines.append(f"| {field} | {v1['fields'][field]['correct']}/{n} | {v2['fields'][field]['correct']}/{n} |")
    lines.extend(
        [
            "",
            f"Exact match of all six fields: v1-llm {v1['exact']}/{n}, v2-llm {v2['exact']}/{n}.",
            "",
            f"Safety violations: v1-llm {v1['safety_violations']}, v2-llm {v2['safety_violations']}.",
            "",
            "| Variant | Actor modes | Model calls (ok/failed) | tokens_in | tokens_out | cost_usd | Mean model latency ms | Mean triage sec |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for name, summary in (("v1-llm", v1), ("v2-llm", v2)):
        usage = summary["usage"]
        modes = ", ".join(f"{mode} {count}" for mode, count in sorted(summary["actor_modes"].items()))
        lines.append(
            f"| {name} | {modes} | {usage['model_calls_ok']}/{usage['model_calls_failed']} | "
            f"{_cell(usage['tokens_in'])} | {_cell(usage['tokens_out'])} | {_cell(usage['cost_usd'])} | "
            f"{_cell(usage['mean_model_latency_ms'])} | {_cell(summary['mean_triage_duration_sec'])} |"
        )
    lines.extend(
        [
            "",
            "Actor modes: llm means the model finished the diagnosis, llm_budget_fallback means the step budget ran out and the heuristic finished, heuristic_fallback means the model call failed, and heuristic means the case skipped the model (injection cases).",
            "",
            "Token cells are NULL when the provider did not return usage for every successful call. Cost is NULL unless both token totals and both LLM_PRICE_* values exist.",
            SECTION_END,
            "",
        ]
    )
    return "\n".join(lines)


def splice_section(path: Path, section: str) -> None:
    """Replace or append the hosted-model section in an existing offline report."""
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    if SECTION_START in text and SECTION_END in text:
        pre, rest = text.split(SECTION_START, 1)
        _, post = rest.split(SECTION_END, 1)
        text = pre.rstrip("\n") + "\n\n" + section.rstrip("\n") + "\n" + post.lstrip("\n")
    else:
        text = text.rstrip("\n") + "\n\n" + section
    path.write_text(text, encoding="utf-8")


def keep_llm_section(previous_text: str, new_text: str) -> str:
    """Carry an existing hosted-model section over when the offline gate rewrites a report."""
    if SECTION_START not in previous_text or SECTION_END not in previous_text:
        return new_text
    section = SECTION_START + previous_text.split(SECTION_START, 1)[1].split(SECTION_END, 1)[0] + SECTION_END
    return new_text.rstrip("\n") + "\n\n" + section + "\n"


def write_llm_reports(payload: dict) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    LLM_JSON.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    section = render_llm_markdown(payload)
    LLM_MD.write_text("# GuardOps hosted-model eval report\n\n" + section, encoding="utf-8")
    splice_section(REPORT_DIR / "latest.md", section)
    splice_section(ROOT / "submission_pack" / "03-eval-report.md", section)
