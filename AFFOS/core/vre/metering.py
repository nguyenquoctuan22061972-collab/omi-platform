"""AFFOS-VRE-001 — Cost metering + budget reservation. Reuses AFFOS/runtime/cost_ledger.CostLedger.

Same hardened reservation semantics accepted for Kalodata (reserve → commit | release | settle_uncertain),
VRE-scoped (module="vre"):
  * Rejects missing/zero/negative/NaN/infinite per-render prices and invalid budgets.
  * Reserves estimated cost BEFORE the render call; an atomic (locked) ceiling check prevents concurrent
    renders both slipping under the budget.
  * Reconciles every reservation exactly once — commit (billed), release (certainly not billed), or
    settle_uncertain (possibly billed despite an error → counted conservatively).
  * Append-only audit evidence via the existing cost_ledger (cost.call + cost.confirm rows); no new table.
  * Never invents a provider price — the unit cost is supplied by the caller from pricing evidence.
"""
from __future__ import annotations

import math
import threading
import uuid
from typing import Dict, Optional

from .errors import BudgetError, ConfigError

_MODULE = "vre"


def _finite_nonneg(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x >= 0.0


def _finite_positive(x) -> bool:
    return _finite_nonneg(x) and x > 0.0


class _Reservation:
    __slots__ = ("token", "cost", "call_id", "state")

    def __init__(self, token: str, cost: float, call_id: Optional[str]):
        self.token = token
        self.cost = cost
        self.call_id = call_id
        self.state = "reserved"


class VreMeter:
    """Budget-reserving meter over an (optional) cost_ledger.CostLedger.

    ledger=None → in-memory accounting only (tests/dry-run). budget_usd must be finite and >= 0.
    """

    def __init__(self, ledger=None, *, budget_usd: float = 0.0, actor: str = "aff-vre-001",
                 provider: str = "creatomate"):
        if not _finite_nonneg(budget_usd):
            raise ConfigError(f"invalid budget: {budget_usd!r} (must be a finite number >= 0)")
        self.ledger = ledger
        self.budget_usd = float(budget_usd)
        self.actor = actor
        self.provider = provider
        self._committed = 0.0
        self._reserved: Dict[str, _Reservation] = {}
        self._lock = threading.Lock()

    @property
    def spent_estimate(self) -> float:
        with self._lock:
            return round(self._committed, 6)

    @property
    def reserved_estimate(self) -> float:
        with self._lock:
            return round(sum(r.cost for r in self._reserved.values()), 6)

    def _outstanding(self) -> float:
        return self._committed + sum(r.cost for r in self._reserved.values())

    def reserve(self, operation: str, cost: float, *, is_mock: bool = False,
                run_id: Optional[str] = None) -> str:
        """Atomically reserve `cost` against the ceiling. Returns a reservation token.

        A paid cost (>0) must be finite and positive, within budget, and funded. cost==0 (mock) is free.
        """
        if cost != 0 and not _finite_positive(cost):
            raise ConfigError(f"invalid per-render price: {cost!r} (reject missing/zero/neg/NaN/inf)")
        with self._lock:
            if cost > 0:
                if self.budget_usd <= 0:
                    raise BudgetError("no approved budget — live VRE renders are not funded")
                if self._outstanding() + cost > self.budget_usd + 1e-9:
                    raise BudgetError(
                        f"reservation would exceed budget: outstanding≈{round(self._outstanding(),6)} "
                        f"+ {cost} > {self.budget_usd}")
            token = "rsv_" + uuid.uuid4().hex[:16]
            call_id = None
            if self.ledger is not None:
                call_id = self.ledger.record_call(
                    step=operation, provider=self.provider, estimated_usd=float(cost),
                    run_id=run_id, call_id=token, status="pending", cost_state="RESERVED",
                    usage_source="MOCK" if is_mock else "RESERVED", actor=self.actor, phase="vre")
            self._reserved[token] = _Reservation(token, float(cost), call_id)
            return token

    def _pop(self, token: str) -> Optional[_Reservation]:
        return self._reserved.pop(token, None)

    def commit(self, token: str) -> None:
        """Reconcile a reservation as BILLED (render succeeded)."""
        with self._lock:
            r = self._pop(token)
            if r is None:
                return
            self._committed += r.cost
            r.state = "committed"
            if self.ledger is not None and r.call_id is not None:
                self.ledger.confirm_cost(r.call_id, float(r.cost), actor=self.actor,
                                         usage_source="LIVE_BILLED")

    def release(self, token: str) -> None:
        """Reconcile a reservation as NOT billed (certain no provider call was made)."""
        with self._lock:
            r = self._pop(token)
            if r is None:
                return
            r.state = "released"
            if self.ledger is not None and r.call_id is not None:
                self.ledger.confirm_cost(r.call_id, 0.0, actor=self.actor, usage_source="RELEASED")

    def settle_uncertain(self, token: str) -> None:
        """Reconcile conservatively: the render may have been billed despite an error, so the reserved
        cost is counted as spent (never under-counts the budget)."""
        with self._lock:
            r = self._pop(token)
            if r is None:
                return
            self._committed += r.cost
            r.state = "settled_uncertain"
            if self.ledger is not None and r.call_id is not None:
                self.ledger.confirm_cost(r.call_id, float(r.cost), actor=self.actor,
                                         usage_source="UNCERTAIN_BILLED")

    def record_render(self, operation: str, *, estimated_usd: float = 0.0,
                      run_id: Optional[str] = None, is_mock: bool = True) -> Optional[str]:
        """Record one render (reserve+commit). Returns the ledger call_id, or None when no ledger."""
        token = self.reserve(operation, float(estimated_usd), is_mock=is_mock, run_id=run_id)
        call_id = self._reserved.get(token).call_id if token in self._reserved else None
        self.commit(token)
        return call_id
