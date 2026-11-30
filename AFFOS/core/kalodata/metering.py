"""AFF-KD-001 — Cost metering + budget reservation (Phase 1; hardened R2). Reuses runtime.cost_ledger.

KD-R2-02 hardening:
  * Rejects missing/zero/negative/NaN/infinite per-request prices and invalid budgets.
  * Reserves estimated cost BEFORE transport execution; a thread lock makes the ceiling check atomic so
    concurrent requests cannot both slip under the ceiling.
  * Reconciles every reservation exactly once — commit (billed), release (certainly not billed), or
    settle_uncertain (possibly billed despite a transport error → counted conservatively).
  * Append-only audit evidence: when a ledger is present, a reservation writes a `cost.call` row and its
    reconciliation writes a separate `cost.confirm` row (no UPDATE/DELETE).
  * Never invents a provider price — the unit cost is supplied by the caller from pricing evidence.
"""
from __future__ import annotations

import math
import threading
import uuid
from typing import Dict, Optional

from .errors import BudgetError, ConfigError

_MODULE = "kalodata"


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


class KalodataMeter:
    """Budget-reserving meter over an (optional) runtime.cost_ledger.CostLedger.

    ledger=None → in-memory accounting only (tests/dry-run). budget_usd must be finite and >= 0.
    """

    def __init__(self, ledger=None, *, budget_usd: float = 0.0, actor: str = "aff-kd-001"):
        if not _finite_nonneg(budget_usd):
            raise ConfigError(f"invalid budget: {budget_usd!r} (must be a finite number >= 0)")
        self.ledger = ledger
        self.budget_usd = float(budget_usd)
        self.actor = actor
        self._committed = 0.0
        self._reserved: Dict[str, _Reservation] = {}
        self._lock = threading.Lock()

    # ---- read ----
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

    # ---- guard (kept for back-compat; reserve() is the enforcing path) ----
    def check_budget(self, projected_usd: float) -> None:
        """Hard stop BEFORE a paid call. 0 estimated cost (mock) always passes."""
        if projected_usd == 0:
            return
        if not _finite_positive(projected_usd):
            raise ConfigError(f"invalid per-request price: {projected_usd!r}")
        with self._lock:
            if self.budget_usd <= 0:
                raise BudgetError("no approved budget — live Kalodata calls are not funded")
            if self._outstanding() + projected_usd > self.budget_usd + 1e-9:
                raise BudgetError(
                    f"call would exceed approved budget: outstanding≈{round(self._outstanding(),6)} + "
                    f"{projected_usd} > {self.budget_usd}")

    # ---- reservation lifecycle ----
    def reserve(self, capability: str, cost: float, *, is_mock: bool = False,
                run_id: Optional[str] = None) -> str:
        """Atomically reserve `cost` against the ceiling. Returns a reservation token.

        A paid cost (>0) must be finite and positive, within budget, and funded. cost==0 (mock) is free.
        """
        if cost != 0 and not _finite_positive(cost):
            raise ConfigError(f"invalid per-request price: {cost!r} (reject missing/zero/neg/NaN/inf)")
        with self._lock:
            if cost > 0:
                if self.budget_usd <= 0:
                    raise BudgetError("no approved budget — live Kalodata calls are not funded")
                if self._outstanding() + cost > self.budget_usd + 1e-9:
                    raise BudgetError(
                        f"reservation would exceed budget: outstanding≈{round(self._outstanding(),6)} "
                        f"+ {cost} > {self.budget_usd}")
            token = "rsv_" + uuid.uuid4().hex[:16]
            call_id = None
            if self.ledger is not None:
                call_id = self.ledger.record_call(
                    step=capability, provider=_MODULE, estimated_usd=float(cost),
                    run_id=run_id, call_id=token, status="pending", cost_state="RESERVED",
                    usage_source="MOCK" if is_mock else "RESERVED", actor=self.actor, phase="kalodata")
            self._reserved[token] = _Reservation(token, float(cost), call_id)
            return token

    def _pop(self, token: str) -> Optional[_Reservation]:
        return self._reserved.pop(token, None)

    def commit(self, token: str) -> None:
        """Reconcile a reservation as BILLED (request succeeded)."""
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
        """Reconcile a reservation as NOT billed (we are certain no provider call was made)."""
        with self._lock:
            r = self._pop(token)
            if r is None:
                return
            r.state = "released"
            if self.ledger is not None and r.call_id is not None:
                self.ledger.confirm_cost(r.call_id, 0.0, actor=self.actor, usage_source="RELEASED")

    def settle_uncertain(self, token: str) -> None:
        """Reconcile conservatively: the request may have been billed despite a transport error, so the
        reserved cost is counted as spent (never under-counts the budget)."""
        with self._lock:
            r = self._pop(token)
            if r is None:
                return
            self._committed += r.cost
            r.state = "settled_uncertain"
            if self.ledger is not None and r.call_id is not None:
                self.ledger.confirm_cost(r.call_id, float(r.cost), actor=self.actor,
                                         usage_source="UNCERTAIN_BILLED")

    # ---- convenience (mock path): reserve + commit in one shot ----
    def record_fetch(self, capability: str, *, estimated_usd: float = 0.0,
                     run_id: Optional[str] = None, is_mock: bool = True) -> Optional[str]:
        """Record one fetch (reserve+commit). Returns the ledger call_id, or None when no ledger."""
        token = self.reserve(capability, float(estimated_usd), is_mock=is_mock, run_id=run_id)
        call_id = self._reserved.get(token).call_id if token in self._reserved else None
        self.commit(token)
        return call_id
