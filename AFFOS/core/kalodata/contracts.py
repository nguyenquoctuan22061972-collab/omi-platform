"""AFF-KD-001 — Core contracts: capabilities, data classification, provider protocol (Phase 1 + 5).

Pure declarations. No DB, no network, no mutation. This module is the single source of truth for:
  * CAPABILITIES — the functional domains the provider may legitimately offer (PHASE 2 required list).
  * DATA CLASSIFICATION — the mandatory PHASE 5 labels, with their relationship to core.provenance.
  * Provider protocol — the duck-typed interface both the mock and the (inert) live provider satisfy.

It asserts, at import time, that the Kalodata ESTIMATED labels can NEVER be a core.provenance
production source — i.e. a Kalodata estimate can never be is_real(). This is a drift guard.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol, runtime_checkable

# Reuse canonical provenance vocabulary (read-only) — never redefine it here.
_CORE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)
import provenance  # noqa: E402  (AFFOS/core/provenance.py)

# --------------------------------------------------------------------------------------
# CAPABILITIES — the six provider-ranking domains AFF-KD-001 PHASE 2 requires.
# These are OUR names for the capabilities; the live endpoint each maps to is operator-supplied
# config (see config.EndpointSpec), NOT hardcoded here — the real API is not invented.
# --------------------------------------------------------------------------------------
PRODUCT_RANKING = "product_ranking"
PRODUCT_DETAIL = "product_detail"
SHOP_RANKING = "shop_ranking"
SHOP_DETAIL = "shop_detail"
CREATOR_RANKING = "creator_ranking"
VIDEO_RANKING = "video_ranking"
LIVESTREAM_RANKING = "livestream_ranking"
CATEGORY_RANKING = "category_ranking"

CAPABILITIES: List[str] = [
    PRODUCT_RANKING, PRODUCT_DETAIL, SHOP_RANKING, SHOP_DETAIL,
    CREATOR_RANKING, VIDEO_RANKING, LIVESTREAM_RANKING, CATEGORY_RANKING,
]

# --------------------------------------------------------------------------------------
# DATA CLASSIFICATION (PHASE 5) — mandatory labels.
#   The three KALODATA_ESTIMATED_* labels are THIRD-PARTY ESTIMATES. They are NOT revenue and must
#   never be recognized. The two VERIFIED_ACTUAL_* labels are reserved for AFFOS's OWN verified
#   financials (produced by the revenue plane, not by Kalodata import) — the Kalodata module never
#   emits them. They are declared here so the boundary is explicit and testable.
# --------------------------------------------------------------------------------------
KALODATA_ESTIMATED_GMV = "KALODATA_ESTIMATED_GMV"
KALODATA_ESTIMATED_SALES = "KALODATA_ESTIMATED_SALES"
KALODATA_ESTIMATED_COMMISSION = "KALODATA_ESTIMATED_COMMISSION"
VERIFIED_ACTUAL_REVENUE = "VERIFIED_ACTUAL_REVENUE"
VERIFIED_ACTUAL_PAYOUT = "VERIFIED_ACTUAL_PAYOUT"

ESTIMATED_LABELS = frozenset(
    {KALODATA_ESTIMATED_GMV, KALODATA_ESTIMATED_SALES, KALODATA_ESTIMATED_COMMISSION})
VERIFIED_ACTUAL_LABELS = frozenset({VERIFIED_ACTUAL_REVENUE, VERIFIED_ACTUAL_PAYOUT})
DATA_CLASSIFICATIONS = frozenset(ESTIMATED_LABELS | VERIFIED_ACTUAL_LABELS)

# A Kalodata estimate always lands on a NON-real data_state. SEEDED is the closest existing
# non-real state (external, not AFFOS-verified, never is_real). We do NOT add a new data_state.
ESTIMATE_DATA_STATE = "SEEDED"

# Kalodata is NOT a production source — guard against anyone ever flipping an estimate to real.
assert "kalodata" not in provenance.PRODUCTION_SOURCES, (
    "kalodata must never be a provenance PRODUCTION_SOURCE — estimates are not real revenue")
assert ESTIMATE_DATA_STATE in provenance.NON_REAL_STATES, (
    "Kalodata estimate data_state must be a NON_REAL state")


def is_estimate(label: str) -> bool:
    return label in ESTIMATED_LABELS


def is_recognizable_revenue(label: str) -> bool:
    """Only AFFOS's own VERIFIED_ACTUAL_* financials are recognizable — never a Kalodata estimate."""
    return label in VERIFIED_ACTUAL_LABELS


# --------------------------------------------------------------------------------------
# Provider protocol — the duck-typed interface the mock and (inert) live providers both satisfy.
# A capability call takes a typed query and returns a ProviderResponse (raw rows + provider meta).
# --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Query:
    """A capability request. `cursor`/`page` drive pagination; `period` is the observation window."""
    capability: str
    market: str = "VN"
    period: Optional[str] = None            # e.g. "2026-11" or "last_7d" — operator/caller supplied
    category: Optional[str] = None
    entity_id: Optional[str] = None         # for *_detail capabilities
    page: int = 1
    page_size: int = 20
    cursor: Optional[str] = None
    filters: Dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ProviderResponse:
    """Raw provider payload plus the metadata every imported record must preserve (PHASE 5)."""
    capability: str
    market: str
    rows: List[Dict]                        # raw provider rows (pre-normalization)
    retrieved_at: str                       # ISO8601 UTC — retrieval timestamp
    observation_period: Optional[str]       # the window the data describes
    source: str = "kalodata"                # provider identifier
    next_cursor: Optional[str] = None       # pagination continuation, if any
    page: int = 1
    is_mock: bool = True                    # True for the offline mock provider; False only for live


@runtime_checkable
class KalodataProvider(Protocol):
    """Both MockKalodataProvider and the live client satisfy this. `fetch` never raises for a
    disabled live provider WITHOUT first being explicitly enabled — see adapter guard."""
    def capabilities(self) -> List[str]: ...
    def fetch(self, query: "Query") -> "ProviderResponse": ...


def capability_supported(cap: str) -> bool:
    return cap in CAPABILITIES
