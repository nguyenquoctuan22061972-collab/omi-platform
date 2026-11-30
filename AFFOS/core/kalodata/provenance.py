"""AFF-KD-001 — Kalodata provenance & data classification (Phase 1 + 5).

Composes with core.provenance (does NOT fork it). Every imported Kalodata record is stamped with the
mandatory metadata (provider, market, source identifier, retrieval timestamp, observation period,
data classification, provenance block) and a core.provenance block whose data_state is a NON-real
state — so core.provenance.is_real() is ALWAYS False for Kalodata estimates.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, Optional

_CORE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)
import provenance as core_provenance  # noqa: E402

from . import contracts


def classify_metric(metric: str) -> str:
    """Map a Kalodata metric name to its mandatory data classification label.

    Kalodata exposes ESTIMATES only; gmv/sales/commission → the corresponding ESTIMATED_* label.
    """
    m = (metric or "").lower()
    if "gmv" in m:
        return contracts.KALODATA_ESTIMATED_GMV
    if "commission" in m:
        return contracts.KALODATA_ESTIMATED_COMMISSION
    if "sale" in m or "revenue" in m:
        return contracts.KALODATA_ESTIMATED_SALES
    # Unknown metric → still an estimate (never recognized); default to GMV-class estimate label.
    return contracts.KALODATA_ESTIMATED_GMV


def stamp(record: Dict, *, market: str, source_record_id: str,
          observation_period: Optional[str], retrieved_at: str,
          classification: str, currency: str = "VND") -> Dict:
    """Return `record` augmented with the mandatory provenance envelope. Never mutates in place."""
    if classification not in contracts.DATA_CLASSIFICATIONS:
        raise ValueError(f"unknown data classification: {classification}")
    # Kalodata estimates must never be recognized as real revenue.
    if classification in contracts.ESTIMATED_LABELS:
        data_state = contracts.ESTIMATE_DATA_STATE          # SEEDED (non-real)
    else:
        # VERIFIED_ACTUAL_* are not produced by this module; refuse to stamp them here.
        raise ValueError(
            "Kalodata module must not emit VERIFIED_ACTUAL_* records — those belong to the "
            "AFFOS revenue plane, not to third-party estimates")

    prov = core_provenance.provenance(
        source="kalodata",                 # NOT in PRODUCTION_SOURCES → is_real() stays False
        source_record_id=str(source_record_id),
        data_state=data_state,
        currency=currency,
        fetched_at=retrieved_at,
        is_verified=False,
    )
    out = dict(record)
    out["_provenance"] = {
        "provider": "kalodata",
        "market": market,
        "source_record_id": str(source_record_id),
        "retrieved_at": retrieved_at,
        "observation_period": observation_period,
        "data_classification": classification,
        "is_estimate": True,
        "core_provenance": prov,
    }
    return out


def assert_not_real(stamped_record: Dict) -> None:
    """Defense-in-depth: a stamped Kalodata record can never be is_real()."""
    cp = stamped_record.get("_provenance", {}).get("core_provenance", {})
    if core_provenance.is_real(cp):
        raise AssertionError("invariant violated: a Kalodata record was marked real")
