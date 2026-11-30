"""AFF-KD-001 — Data normalization contract (Phase 1).

Turns raw provider rows (mock, or live via an operator-supplied field_map) into OUR normalized
entities. Normalized shapes are AFFOS-owned (not invented claims about Kalodata's API). Every
normalized record carries the mandatory provenance envelope and marks its estimated metrics.

All monetary estimate fields are suffixed `_estimated` to make it impossible to mistake a Kalodata
estimate for recognized revenue in downstream code.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from . import contracts, provenance as kd_provenance
from .config import EndpointSpec


def _num(v) -> Optional[float]:
    try:
        if v is None or v == "":
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


def _map_row(raw: Dict, spec: Optional[EndpointSpec]) -> Dict:
    """Apply an operator-supplied field_map (live) or pass through (mock rows already use our keys)."""
    if spec and spec.field_map:
        return {ours: raw.get(theirs) for ours, theirs in spec.field_map.items()}
    return dict(raw)


# Canonical normalized field sets per capability (AFFOS-owned contract).
NORMALIZED_FIELDS: Dict[str, List[str]] = {
    contracts.PRODUCT_RANKING: ["entity_id", "title", "category", "gmv_estimated", "sales_estimated",
                                "commission_rate", "price", "rank"],
    contracts.SHOP_RANKING: ["entity_id", "name", "category", "gmv_estimated", "sales_estimated", "rank"],
    contracts.CREATOR_RANKING: ["entity_id", "name", "followers", "gmv_estimated", "videos", "rank"],
    contracts.VIDEO_RANKING: ["entity_id", "title", "views", "gmv_estimated", "engagement_rate", "rank"],
    contracts.LIVESTREAM_RANKING: ["entity_id", "title", "viewers", "gmv_estimated", "duration_min", "rank"],
    contracts.CATEGORY_RANKING: ["entity_id", "name", "gmv_estimated", "sales_estimated", "rank"],
}
NORMALIZED_FIELDS[contracts.PRODUCT_DETAIL] = NORMALIZED_FIELDS[contracts.PRODUCT_RANKING]
NORMALIZED_FIELDS[contracts.SHOP_DETAIL] = NORMALIZED_FIELDS[contracts.SHOP_RANKING]

# Which estimate metric each capability's money fields represent (for classification).
_MONEY_FIELDS = {"gmv_estimated": "gmv", "sales_estimated": "sales", "commission_estimated": "commission"}


def normalize_response(resp: contracts.ProviderResponse,
                       spec: Optional[EndpointSpec] = None,
                       currency: str = "VND") -> List[Dict]:
    """Normalize + provenance-stamp every row of a ProviderResponse. Returns a list of records."""
    cap = resp.capability
    fields = NORMALIZED_FIELDS.get(cap, [])
    out: List[Dict] = []
    for i, raw in enumerate(resp.rows):
        mapped = _map_row(raw, spec)
        record = {f: mapped.get(f) for f in fields} if fields else dict(mapped)
        # Coerce known numeric estimate fields.
        for mf in _MONEY_FIELDS:
            if mf in record:
                record[mf] = _num(record[mf])
        srid = str(record.get("entity_id") or mapped.get("entity_id") or f"{cap}:{resp.page}:{i}")
        # Primary classification: GMV estimate is the headline money metric for ranking rows.
        classification = contracts.KALODATA_ESTIMATED_GMV
        stamped = kd_provenance.stamp(
            record, market=resp.market, source_record_id=srid,
            observation_period=resp.observation_period, retrieved_at=resp.retrieved_at,
            classification=classification, currency=currency)
        kd_provenance.assert_not_real(stamped)   # invariant: never real
        out.append(stamped)
    return out
