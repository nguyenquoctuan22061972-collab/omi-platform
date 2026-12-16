"""AIG-P4 offline Cost Gate: atomic reservations, hard limits, kill switch and audit.

No persistence, credentials, HTTP client, or network access. The caller must invoke
reserve() before constructing/invoking a transport. Production persistence is out of scope.
"""
from __future__ import annotations

import math
import threading
import uuid
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Tuple

from .errors import BudgetError, ConfigError, ProviderDisabledError


def _money(value: float, name: str, *, allow_zero: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ConfigError(f"{name} must be a finite USD amount")
    if value < 0 or (not allow_zero and value == 0):
        raise ConfigError(f"{name} must be {'positive' if not allow_zero else 'non-negative'}")
    return float(value)


@dataclass(frozen=True)
class ModelPrice:
    input_usd_per_million: float
    output_usd_per_million: float

    def __post_init__(self):
        _money(self.input_usd_per_million, "input price")
        _money(self.output_usd_per_million, "output price")
        if self.input_usd_per_million == 0 and self.output_usd_per_million == 0:
            raise ConfigError("model price cannot be all-zero; unknown prices must be rejected")

    def estimate(self, input_tokens: int, output_tokens: int) -> float:
        for name, count in (("input_tokens", input_tokens), ("output_tokens", output_tokens)):
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ConfigError(f"{name} must be a non-negative integer")
        return (input_tokens * self.input_usd_per_million + output_tokens * self.output_usd_per_million) / 1_000_000


@dataclass
class _Hold:
    token: str
    provider: str
    model: str
    reserved_usd: float
    state: str = "reserved"


class CostGate:
    """Thread-safe, fail-closed in-memory Cost Gate for offline/mock validation."""

    def __init__(self, *, total_budget_usd: float,
                 provider_budgets_usd: Optional[Mapping[str, float]] = None,
                 per_request_max_usd: float,
                 price_book: Mapping[Tuple[str, str], ModelPrice],
                 enabled: bool = True):
        self.total_budget_usd = _money(total_budget_usd, "total_budget_usd")
        self.per_request_max_usd = _money(per_request_max_usd, "per_request_max_usd", allow_zero=False)
        self.provider_budgets_usd = {k: _money(v, f"provider budget {k}") for k, v in (provider_budgets_usd or {}).items()}
        self.price_book = dict(price_book)
        self._enabled = bool(enabled)
        self._lock = threading.RLock()
        self._holds: Dict[str, _Hold] = {}
        self._committed_total = 0.0
        self._committed_provider: Dict[str, float] = {}
        self._audit = []

    def set_enabled(self, enabled: bool, *, reason: str = "operator") -> None:
        with self._lock:
            self._enabled = bool(enabled)
            self._audit.append({"event": "kill_switch", "enabled": self._enabled, "reason": str(reason)[:120]})

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def _reserved(self, provider: Optional[str] = None) -> float:
        return sum(h.reserved_usd for h in self._holds.values() if provider is None or h.provider == provider)

    def reserve(self, provider: str, model: str, *, input_tokens: int, max_output_tokens: int,
                metadata: Optional[dict] = None) -> str:
        key = (provider, model)
        price = self.price_book.get(key)
        if price is None:
            raise ConfigError(f"no approved price for {provider}/{model}; request refused")
        estimate = price.estimate(input_tokens, max_output_tokens)
        if estimate <= 0:
            raise ConfigError("computed reservation must be positive")
        if estimate > self.per_request_max_usd:
            raise BudgetError("request estimate exceeds per-request maximum")
        with self._lock:
            if not self._enabled:
                raise ProviderDisabledError("AI Gateway kill switch is disabled")
            total = self._committed_total + self._reserved()
            if total + estimate > self.total_budget_usd + 1e-12:
                raise BudgetError("total AI budget would be exceeded")
            cap = self.provider_budgets_usd.get(provider)
            provider_total = self._committed_provider.get(provider, 0.0) + self._reserved(provider)
            if cap is not None and provider_total + estimate > cap + 1e-12:
                raise BudgetError(f"provider budget would be exceeded: {provider}")
            token = "cgr_" + uuid.uuid4().hex
            self._holds[token] = _Hold(token, provider, model, estimate)
            md = metadata or {}
            self._audit.append({"event": "reserved", "token": token, "provider": provider,
                                "model": model, "estimated_usd": estimate,
                                "agent_id": md.get("agent_id"), "workflow_id": md.get("workflow_id"),
                                "run_id": md.get("run_id")})
            return token

    def reconcile(self, token: str, *, actual_usd: Optional[float] = None,
                  outcome: str = "success", usage: Optional[dict] = None) -> None:
        if outcome not in {"success", "not_sent", "uncertain"}:
            raise ConfigError("outcome must be success, not_sent, or uncertain")
        try:
            validated_actual = None if actual_usd is None else _money(actual_usd, "actual_usd")
        except ConfigError:
            # A malformed provider cost report arrives after transport may have billed us.
            # Settle conservatively at the reservation and fail closed for subsequent calls.
            with self._lock:
                hold = self._holds.pop(token, None)
                if hold is not None:
                    self._committed_total += hold.reserved_usd
                    self._committed_provider[hold.provider] = (
                        self._committed_provider.get(hold.provider, 0.0) + hold.reserved_usd
                    )
                    self._enabled = False
                    self._audit.append({
                        "event": "settlement_rejected",
                        "token": token,
                        "provider": hold.provider,
                        "model": hold.model,
                        "outcome": "uncertain",
                        "reserved_usd": hold.reserved_usd,
                        "reason": "invalid_actual_cost",
                        "kill_switch_tripped": True,
                    })
            raise
        with self._lock:
            hold = self._holds.get(token)
            if hold is None:
                return
            if outcome == "success":
                billed = hold.reserved_usd if validated_actual is None else validated_actual
            elif outcome == "uncertain":
                billed = hold.reserved_usd
            else:
                billed = 0.0
            # Reconciliation is conservative: record actual provider cost even if it exceeds estimate,
            # and fail closed for subsequent calls by tripping the kill switch.
            del self._holds[token]
            hold.state = outcome
            self._committed_total += billed
            self._committed_provider[hold.provider] = self._committed_provider.get(hold.provider, 0.0) + billed
            overrun = billed > hold.reserved_usd + 1e-12
            if overrun or self._committed_total > self.total_budget_usd + 1e-12:
                self._enabled = False
            self._audit.append({"event": "reconciled", "token": token, "provider": hold.provider,
                                "model": hold.model, "outcome": outcome, "actual_usd": billed,
                                "reserved_usd": hold.reserved_usd, "overrun": overrun,
                                "usage": dict(usage or {})})

    def audit(self):
        with self._lock:
            return tuple(dict(row) for row in self._audit)

    def snapshot(self):
        with self._lock:
            return {"enabled": self._enabled, "committed_usd": round(self._committed_total, 12),
                    "reserved_usd": round(self._reserved(), 12),
                    "provider_committed_usd": dict(self._committed_provider),
                    "provider_reserved_usd": {p: round(self._reserved(p), 12) for p in self.provider_budgets_usd}}


def execute_with_cost_gate(gate: CostGate, request, transport, *, input_tokens: int,
                           max_output_tokens: int, metadata: Optional[dict] = None):
    """Reserve first, then invoke injected transport. No transport call on any gate rejection.

    Transport exceptions are classified uncertain because the request may have reached the provider.
    This helper is for offline/mock contract tests; it does not create a network transport.
    """
    token = gate.reserve(request.provider, request.model, input_tokens=input_tokens,
                         max_output_tokens=max_output_tokens, metadata=metadata or request.metadata)
    try:
        result = transport(request)
    except Exception:
        gate.reconcile(token, outcome="uncertain")
        raise
    actual = None
    cost = getattr(result, "cost", None)
    if isinstance(cost, dict):
        actual = cost.get("actual_usd")
    usage = getattr(result, "usage", None)
    gate.reconcile(token, actual_usd=actual, usage=usage if isinstance(usage, dict) else {})
    return result
