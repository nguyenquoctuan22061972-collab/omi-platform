"""AFFOS AI Gateway — AIUsageMeter + AIUsageLedger CONTRACTS (AIG-P1).

CONTRACT / ARCHITECTURE ONLY. This defines the token-aware USD metering + append-only usage ledger shape
the design requires (§R3). It follows the proven lifecycle of AFFOS/core/kalodata/metering.KalodataMeter
(reserve → commit / release / settle_uncertain, atomic ceiling, idempotent reconcile) but is an
INDEPENDENT re-implementation — nothing is imported from the Kalodata package.

AIG-P1 constraints honored here:
  * CostGuard (orchestrator/runtime/cost_guard.py) is NOT touched — this is a separate component.
  * NO persistence: the ledger is in-memory only. Durable persistence is AIG-P4 and needs its own CEO
    Build approval. No database, table, or migration is created or implied by P1.
"""
from __future__ import annotations

import math
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .errors import BudgetError, ConfigError

PERSISTENCE_IMPLEMENTED = False  # P1 is in-memory contract only; persistence = AIG-P4 (separate approval).


def _finite_nonneg(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x >= 0.0


def _finite_positive(x: Any) -> bool:
    return _finite_nonneg(x) and x > 0.0


@dataclass
class UsageRecord:
    """One append-only ledger row (in-memory in P1)."""
    call_id: str
    provider: str
    model: str
    phase: str                       # "reserve" | "reconcile"
    estimated_usd: Optional[float]
    actual_usd: Optional[float]
    usage_source: str                # RESERVED | PROVIDER_REPORTED | ESTIMATED | RELEASED | UNCERTAIN_BILLED
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cached_input_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    agent_id: Optional[str] = None
    workflow_id: Optional[str] = None
    run_id: Optional[str] = None


class AIUsageLedger:
    """Append-only usage ledger — IN-MEMORY ONLY in P1 (no persistence). Never UPDATE/DELETE a row."""

    def __init__(self) -> None:
        self._rows: List[UsageRecord] = []
        self._lock = threading.Lock()

    def record_call(self, *, provider: str, model: str, estimated_usd: Optional[float],
                    call_id: Optional[str] = None, usage_source: str = "RESERVED",
                    metadata: Optional[Dict[str, Any]] = None) -> str:
        md = metadata or {}
        cid = call_id or ("aig_" + uuid.uuid4().hex[:16])
        with self._lock:
            self._rows.append(UsageRecord(
                call_id=cid, provider=provider, model=model, phase="reserve",
                estimated_usd=estimated_usd, actual_usd=None, usage_source=usage_source,
                agent_id=md.get("agent_id"), workflow_id=md.get("workflow_id"), run_id=md.get("run_id")))
        return cid

    def confirm_cost(self, call_id: str, actual_usd: Optional[float], *, usage_source: str,
                     usage: Optional[Dict[str, Any]] = None) -> None:
        u = usage or {}
        with self._lock:
            self._rows.append(UsageRecord(
                call_id=call_id, provider="", model="", phase="reconcile",
                estimated_usd=None, actual_usd=actual_usd, usage_source=usage_source,
                input_tokens=u.get("input_tokens"), output_tokens=u.get("output_tokens"),
                cached_input_tokens=u.get("cached_input_tokens"), total_tokens=u.get("total_tokens")))

    def rows(self) -> List[UsageRecord]:
        with self._lock:
            return list(self._rows)


class _Reservation:
    __slots__ = ("token", "cost", "call_id", "state")

    def __init__(self, token: str, cost: float, call_id: Optional[str]):
        self.token = token
        self.cost = cost
        self.call_id = call_id
        self.state = "reserved"


class AIUsageMeter:
    """USD-reserving meter over an optional AIUsageLedger. Independent of CostGuard and Kalodata.

    ledger=None → in-memory accounting only. budget_usd must be finite and >= 0. In P1 this is a contract:
    it reserves/commits/settles in memory; no provider is ever actually called.
    """

    def __init__(self, ledger: Optional[AIUsageLedger] = None, *, budget_usd: float = 0.0,
                 actor: str = "wp-aig-001"):
        if not _finite_nonneg(budget_usd):
            raise ConfigError(f"invalid budget: {budget_usd!r} (must be a finite number >= 0)")
        self.ledger = ledger
        self.budget_usd = float(budget_usd)
        self.actor = actor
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

    def reserve(self, provider: str, model: str, cost: float, *,
                metadata: Optional[Dict[str, Any]] = None) -> str:
        """Atomically reserve `cost` (USD) against the ceiling. cost==0 is free (dry-run). Returns a token."""
        if cost != 0 and not _finite_positive(cost):
            raise ConfigError(f"invalid per-call price: {cost!r} (reject missing/zero/neg/NaN/inf)")
        with self._lock:
            if cost > 0:
                if self.budget_usd <= 0:
                    raise BudgetError("no approved AI budget — live calls are not funded")
                if self._outstanding() + cost > self.budget_usd + 1e-9:
                    raise BudgetError(
                        f"reservation would exceed budget: outstanding≈{round(self._outstanding(),6)} "
                        f"+ {cost} > {self.budget_usd}")
            token = "rsv_" + uuid.uuid4().hex[:16]
            call_id = None
            if self.ledger is not None:
                call_id = self.ledger.record_call(provider=provider, model=model,
                                                   estimated_usd=float(cost), call_id=token,
                                                   usage_source="RESERVED", metadata=metadata)
            self._reserved[token] = _Reservation(token, float(cost), call_id)
            return token

    def _pop(self, token: str) -> Optional[_Reservation]:
        return self._reserved.pop(token, None)

    def commit(self, token: str, *, actual_usd: Optional[float] = None,
               usage: Optional[Dict[str, Any]] = None) -> None:
        """Reconcile as BILLED (success). actual_usd defaults to the reserved estimate.

        P1.1 fix #4: when actual_usd is supplied it must be a finite number >= 0. It is validated BEFORE
        the reservation is popped, so an invalid value (negative / NaN / +/-Infinity / bool) is rejected
        WITHOUT losing the reservation — the caller can retry commit with a valid value or settle it.
        """
        with self._lock:
            if actual_usd is not None and not _finite_nonneg(actual_usd):
                raise ConfigError(
                    f"invalid actual_usd: {actual_usd!r} "
                    f"(reject negative/NaN/Infinity/bool; must be a finite number >= 0)")
            r = self._pop(token)
            if r is None:
                return
            billed = r.cost if actual_usd is None else float(actual_usd)
            self._committed += billed
            r.state = "committed"
            if self.ledger is not None and r.call_id is not None:
                self.ledger.confirm_cost(r.call_id, billed, usage_source="PROVIDER_REPORTED", usage=usage)

    def release(self, token: str) -> None:
        """Reconcile as NOT billed (certain no call was made)."""
        with self._lock:
            r = self._pop(token)
            if r is None:
                return
            r.state = "released"
            if self.ledger is not None and r.call_id is not None:
                self.ledger.confirm_cost(r.call_id, 0.0, usage_source="RELEASED")

    def settle_uncertain(self, token: str) -> None:
        """Reconcile conservatively: the call MAY have been billed despite an error/timeout — count it."""
        with self._lock:
            r = self._pop(token)
            if r is None:
                return
            self._committed += r.cost
            r.state = "settled_uncertain"
            if self.ledger is not None and r.call_id is not None:
                self.ledger.confirm_cost(r.call_id, float(r.cost), usage_source="UNCERTAIN_BILLED")
