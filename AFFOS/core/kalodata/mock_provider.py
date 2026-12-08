"""AFF-KD-001 — Deterministic offline mock provider (Phase 2).

Satisfies the KalodataProvider protocol with stable, synthetic rows for every capability. Fully
offline (no network, no cost), so the whole intelligence stack and its tests run with zero spend.

Rows use OUR normalized field names (see normalize.NORMALIZED_FIELDS), so normalize_response passes
them through unchanged. Values are SYNTHETIC and clearly marked as estimates by their field names.
These are NOT claims about Kalodata's real API shape — they exercise OUR contracts only.
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Dict, List

from . import contracts

_MARKET = "VN"


def _seed(*parts: str) -> int:
    h = hashlib.sha256("|".join(parts).encode()).hexdigest()
    return int(h[:8], 16)


def _rows_for(cap: str, query: contracts.Query, start: int, n: int) -> List[Dict]:
    out: List[Dict] = []
    for i in range(start, start + n):
        s = _seed(cap, query.market, query.period or "", query.category or "", str(i))
        rank = i + 1
        gmv = round(1_000_000 / rank + (s % 50_000), 2)          # VND, synthetic, decreasing by rank
        base = {"entity_id": f"{cap[:3].upper()}-{s % 100000:05d}", "rank": rank,
                "gmv_estimated": gmv, "sales_estimated": round(gmv / 150000, 2)}
        if cap in (contracts.PRODUCT_RANKING, contracts.PRODUCT_DETAIL):
            base.update(title=f"SP {s % 999}", category=query.category or "general",
                        commission_rate=round(5 + s % 25, 1), price=round(50_000 + s % 500_000, 2))
        elif cap in (contracts.SHOP_RANKING, contracts.SHOP_DETAIL):
            base.update(name=f"Shop {s % 999}", category=query.category or "general")
        elif cap == contracts.CREATOR_RANKING:
            base.update(name=f"Creator {s % 999}", followers=s % 2_000_000, videos=s % 500)
        elif cap == contracts.VIDEO_RANKING:
            base.update(title=f"Video {s % 999}", views=s % 5_000_000,
                        engagement_rate=round((s % 1000) / 100, 2))
        elif cap == contracts.LIVESTREAM_RANKING:
            base.update(title=f"Live {s % 999}", viewers=s % 100_000, duration_min=s % 240)
        elif cap == contracts.CATEGORY_RANKING:
            base.update(name=f"Category {s % 99}")
        out.append(base)
    return out


class MockKalodataProvider:
    """Offline KalodataProvider. Deterministic given the same query; supports simple page cursors."""

    is_mock = True

    def capabilities(self) -> List[str]:
        return list(contracts.CAPABILITIES)

    def fetch(self, query: contracts.Query) -> contracts.ProviderResponse:
        if not contracts.capability_supported(query.capability):
            raise ValueError(f"unsupported capability: {query.capability}")
        page = max(1, query.page)
        size = max(1, min(query.page_size, 100))
        start = (page - 1) * size
        # *_detail: return exactly one entity.
        if query.capability in (contracts.PRODUCT_DETAIL, contracts.SHOP_DETAIL):
            rows = _rows_for(query.capability, query, 0, 1)
            if query.entity_id:
                rows[0]["entity_id"] = query.entity_id
            next_cursor = None
        else:
            rows = _rows_for(query.capability, query, start, size)
            next_cursor = f"page:{page + 1}" if page < 5 else None   # 5 synthetic pages max
        return contracts.ProviderResponse(
            capability=query.capability, market=query.market or _MARKET, rows=rows,
            retrieved_at=datetime.now(timezone.utc).isoformat(),
            observation_period=query.period, next_cursor=next_cursor, page=page, is_mock=True)
