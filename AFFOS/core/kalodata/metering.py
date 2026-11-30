"""AFF-KD-001 — Cost metering interface (Phase 1). Reuses runtime.cost_ledger (no new table).

Every provider fetch is metered as an append-only `cost.call` row via the EXISTING CostLedger. The
mock provider meters at estimated_usd=0.0 (free, offline) so the ledger truthfully shows zero real
cost. A budget guard refuses a live call that would exceed the operator-approved ceiling (hard stop).
"""
from __future__ import annotations

from typing import Optional

from .errors import BudgetError

_MODULE = "kalodata"


class KalodataMeter:
    """Thin façade over an (optional) runtime.cost_ledger.CostLedger.

    ledger=None → metering is a no-op accounting of 0.0 (pure dry-run; tests may pass a real ledger).
    """

    def __init__(self, ledger=None, *, budget_usd: float = 0.0, actor: str = "aff-kd-001"):
        self.ledger = ledger
        self.budget_usd = float(budget_usd)
        self.actor = actor
        self._spent_estimate = 0.0

    @property
    def spent_estimate(self) -> float:
        return round(self._spent_estimate, 6)

    def check_budget(self, projected_usd: float) -> None:
        """Hard stop BEFORE a paid call. 0 estimated cost (mock) always passes."""
        if projected_usd <= 0:
            return
        if self.budget_usd <= 0:
            raise BudgetError("no approved budget — live Kalodata calls are not funded")
        if self._spent_estimate + projected_usd > self.budget_usd + 1e-9:
            raise BudgetError(
                f"call would exceed approved budget: spent≈{self.spent_estimate} + "
                f"{projected_usd} > {self.budget_usd}")

    def record_fetch(self, capability: str, *, estimated_usd: float = 0.0,
                     run_id: Optional[str] = None, is_mock: bool = True) -> Optional[str]:
        """Record one fetch as a cost.call row. Returns the call_id (or None if no ledger)."""
        self.check_budget(estimated_usd)
        self._spent_estimate += max(0.0, estimated_usd)
        if self.ledger is None:
            return None
        return self.ledger.record_call(
            step=capability, provider=_MODULE, estimated_usd=float(estimated_usd),
            run_id=run_id, usage_source="MOCK" if is_mock else "ESTIMATED",
            actor=self.actor, phase="kalodata")
