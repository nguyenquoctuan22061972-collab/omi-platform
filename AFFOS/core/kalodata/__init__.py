"""AFFOS Kalodata Intelligence Module (AFF-KD-001) — additive, feature-flagged, dry-run-safe.

Connects to the Kalodata Open API (commerce intelligence) for the Vietnam market and exposes
product / shop / creator / video / livestream / category / market / opportunity intelligence.

GOVERNANCE INVARIANTS (enforced throughout this package):
  * ADDITIVE ONLY — no existing engine, schema, enum, or migration is modified. Reuses (read-only):
    libs.integrations.base.Adapter, runtime.provider_runner (ProvidersDisabled pattern),
    runtime.cost_ledger (metering), core.provenance (data-state / is_real).
  * DISABLED BY DEFAULT — nothing calls the live API until an operator sets KALODATA_ENABLED=1,
    supplies a verified EndpointSpec (from official docs), a credential, and an approved budget.
  * NEVER FABRICATES THE PROVIDER API — the live wire-contract is operator-supplied config, not
    hardcoded guesses (official Kalodata docs are not reachable from the build environment).
  * ESTIMATES ARE NOT REVENUE — Kalodata GMV/Sales/Commission are third-party ESTIMATES; they can
    never be classified as recognized/real revenue (core.provenance.is_real stays false for them).
"""
from __future__ import annotations

__all__ = ["__version__"]
__version__ = "0.1.0"
