"""Router integration seam for AIG-P5.

The router must resolve provider/model before calling execute_attempt. Every
retry or fallback attempt must call this method again with its selected route.
No network transport is constructed here; dispatch is injected by the caller.
"""
from __future__ import annotations

from typing import Callable, Optional

from .durable_cost_ledger import DurableCostLedger
from .errors import BudgetError, ConfigError, ProviderDisabledError


class CostGatedRouter:
    def __init__(self, ledger: DurableCostLedger, *, token_estimator: Callable):
        self.ledger = ledger
        self.token_estimator = token_estimator

    def execute_attempt(self, request, dispatch: Callable, *, metadata: Optional[dict] = None):
        """Guard one already-routed attempt; call again for every retry/fallback."""
        counts = self.token_estimator(request)
        if not isinstance(counts, dict) or not {"input_tokens", "max_output_tokens"}.issubset(counts):
            raise ValueError("token_estimator must return input_tokens and max_output_tokens")
        token = self.ledger.reserve(request.provider, request.model,
                                   input_tokens=counts["input_tokens"],
                                   max_output_tokens=counts["max_output_tokens"],
                                   metadata=metadata or getattr(request, "metadata", None))
        try:
            result = dispatch(request)
        except Exception:
            self.ledger.reconcile(token, outcome="uncertain")
            raise
        cost = getattr(result, "cost", None)
        actual = cost.get("actual_usd") if isinstance(cost, dict) else None
        usage = getattr(result, "usage", None)
        self.ledger.reconcile(token, actual_usd=actual, usage=usage if isinstance(usage, dict) else {})
        return result

    def execute_selected(self, request, selected_dispatch: Callable, *, metadata=None):
        """Named alias emphasizing that provider/model selection already happened."""
        return self.execute_attempt(request, selected_dispatch, metadata=metadata)


class CostGatedAIRouterAdapter(CostGatedRouter):
    """Additive adapter for the existing AIRouter dry-run plan.

    AIRouter.route() only supplies primary/fallback names; this adapter requires
    an explicit model map and injected dispatch callbacks. It never creates a
    provider client or turns the dry-run AIRouter into a live network client.
    Each retry/fallback attempt receives its own durable reservation.
    """
    def execute_plan(self, airouter, prompt: str, *, request_factory: Callable,
                     dispatch_by_provider: dict, models_by_provider: dict,
                     provider_aliases: Optional[dict] = None,
                     metadata: Optional[dict] = None):
        plan = airouter.route(prompt)
        if not plan.get("ready") or not plan.get("primary"):
            raise RuntimeError("AIRouter has no available provider")
        providers = [plan["primary"], *plan.get("fallback", [])]
        retries = max(0, int(plan.get("retries", 0)))
        failures = []
        aliases = provider_aliases or {"claude": "anthropic"}
        for route_provider in providers:
            if route_provider not in dispatch_by_provider or route_provider not in models_by_provider:
                failures.append((route_provider, "missing_dispatch_or_model"))
                continue
            ledger_provider = aliases.get(route_provider, route_provider)
            for _attempt in range(retries + 1):
                request = request_factory(ledger_provider, models_by_provider[route_provider])
                try:
                    return self.execute_attempt(request, dispatch_by_provider[route_provider], metadata=metadata)
                except (BudgetError, ConfigError, ProviderDisabledError):
                    # Policy/price/budget denials are terminal, never a reason to bypass the gate.
                    raise
                except Exception as exc:
                    failures.append((route_provider, type(exc).__name__))
                    # A provider attempt is already conservatively settled as uncertain.
                    # Continue only through the explicitly selected fallback plan.
        raise RuntimeError(f"all routed attempts failed: {failures}")
