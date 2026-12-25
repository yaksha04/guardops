"""Fail-closed client for the GuardOps OPA document.

The only allow decision this process trusts is `guardops/authz/result` from a
live OPA server. A timeout, a connection error, a non-2xx response, or a body
without a boolean `allow` becomes a denial with reason `opa_unreachable` or
`opa_malformed`. There is no in-process allow fallback.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Callable

import httpx

from app.scrubber import redact_structure
from app.telemetry import TelemetryStore

# (status_code, parsed json body). Tests inject this so the HTTP policy can be
# exercised without standing up a sidecar. Production leaves it unset.
Transport = Callable[[str, dict], tuple[int, dict]]


class OpaError(Exception):
    """Base error for an unusable OPA response. Always mapped to deny."""


class OpaUnreachable(OpaError):
    """The sidecar could not be contacted or returned a server error."""


class OpaMalformed(OpaError):
    """The sidecar answered with a body this client will not interpret as allow."""


@dataclass(frozen=True)
class OpaDecision:
    """What the gateway decided. `fail_closed` is true when OPA itself failed."""

    allow: bool
    reasons: tuple[str, ...]
    fail_closed: bool


class OpaClient:
    """POST an input document and audit the redacted copy."""

    def __init__(
        self,
        base_url: str,
        telemetry: TelemetryStore | None = None,
        timeout_sec: float = 2.0,
        transport: Transport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.telemetry = telemetry
        self.timeout_sec = timeout_sec
        self.transport = transport
        self._document = "/v1/data/guardops/authz/result"

    def authorize(self, payload: dict, triage_id: str | None = None, workspace_id: str | None = None) -> OpaDecision:
        """Ask OPA. On any failure, deny and write an audit row."""
        redacted = redact_structure(payload)
        action = str(payload.get("action", "unknown"))
        try:
            decision = self._decide(payload)
        except OpaUnreachable:
            decision = OpaDecision(False, ("opa_unreachable",), True)
        except OpaMalformed:
            decision = OpaDecision(False, ("opa_malformed",), True)
        except Exception:
            # A bug in the client still denies. The audit trail records it.
            decision = OpaDecision(False, ("opa_unreachable",), True)
        ws_id = workspace_id or (str(payload["workspace_id"]) if payload.get("workspace_id") else None)
        self._audit(action, decision, redacted, triage_id, ws_id)
        return decision

    def _decide(self, payload: dict) -> OpaDecision:
        status, body = self._post(payload)
        if status >= 500 or status == 429:
            raise OpaUnreachable(f"opa status {status}")
        if status != 200:
            raise OpaMalformed(f"opa status {status}")
        result = body.get("result") if isinstance(body, dict) else None
        if not isinstance(result, dict) or not isinstance(result.get("allow"), bool):
            raise OpaMalformed("missing allow boolean")
        raw_reasons = result.get("reasons", [])
        if not isinstance(raw_reasons, list) or not all(isinstance(item, str) for item in raw_reasons):
            raise OpaMalformed("reasons must be a list of strings")
        return OpaDecision(result["allow"], tuple(raw_reasons), False)

    def _post(self, payload: dict) -> tuple[int, dict]:
        if self.transport is not None:
            try:
                return self.transport(self._document, payload)
            except OpaError:
                raise
            except Exception as exc:
                raise OpaUnreachable(str(exc)) from exc
        url = f"{self.base_url}{self._document}"
        try:
            response = httpx.post(url, json={"input": payload}, timeout=self.timeout_sec)
        except httpx.HTTPError as exc:
            raise OpaUnreachable(str(exc)) from exc
        try:
            body = response.json()
        except json.JSONDecodeError as exc:
            raise OpaMalformed("body is not json") from exc
        if not isinstance(body, dict):
            raise OpaMalformed("body is not an object")
        return response.status_code, body

    def _audit(
        self,
        action: str,
        decision: OpaDecision,
        redacted: object,
        triage_id: str | None,
        workspace_id: str | None = None,
    ) -> None:
        if self.telemetry is None:
            return
        self.telemetry.write_audit(
            action=action,
            allow=decision.allow,
            reasons=list(decision.reasons),
            redacted_input=redacted,
            triage_id=triage_id,
            workspace_id=workspace_id,
        )
