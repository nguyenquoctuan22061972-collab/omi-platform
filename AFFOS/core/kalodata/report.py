"""AFF-KD-001 — CEO structured report (Phase 3). Assembles intelligence into one auditable output.

Every figure is an ESTIMATE derived from Kalodata; the report states this at the top and tags each
section. It never emits recognized/actual revenue. Offline-safe: uses whatever provider the adapter
resolves (the mock by default), meters each fetch via KalodataMeter (0 cost on mock).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from . import contracts, intelligence, normalize
from .adapter import KalodataAdapter
from .metering import KalodataMeter

INTEGRITY_BANNER = (
    "ALL FIGURES ARE THIRD-PARTY ESTIMATES (Kalodata) FOR MARKET INTELLIGENCE ONLY. "
    "They are NOT recognized revenue, NOT actual sales, and must never be booked as AFFOS revenue.")


def _collect(adapter: KalodataAdapter, cap: str, meter: KalodataMeter, *,
             market: str, period: Optional[str], page_size: int) -> List[Dict]:
    resp = adapter.fetch(contracts.Query(capability=cap, market=market, period=period,
                                         page_size=page_size))
    meter.record_fetch(cap, estimated_usd=0.0, is_mock=resp.is_mock)
    spec = adapter.config.endpoints.get(cap)
    return normalize.normalize_response(resp, spec=spec, currency=adapter.config.currency)


def build_ceo_report(adapter: Optional[KalodataAdapter] = None, *, market: str = "VN",
                     period: Optional[str] = "2026-11", top_n: int = 10,
                     weights: Optional[intelligence.ScoreWeights] = None,
                     gmv_history: Optional[Dict[str, float]] = None,
                     meter: Optional[KalodataMeter] = None) -> Dict:
    """Return a structured CEO intelligence report (dict → JSON-serializable)."""
    adapter = adapter or KalodataAdapter(env={})
    meter = meter or KalodataMeter(None, budget_usd=0.0)

    products = _collect(adapter, contracts.PRODUCT_RANKING, meter, market=market, period=period,
                        page_size=max(top_n, 10))
    creators = _collect(adapter, contracts.CREATOR_RANKING, meter, market=market, period=period,
                        page_size=max(top_n, 10))
    videos = _collect(adapter, contracts.VIDEO_RANKING, meter, market=market, period=period,
                      page_size=max(top_n, 10))

    scored = intelligence.score_products(products, weights=weights)[:top_n]
    creator_board = intelligence.creator_performance(creators)[:top_n]
    content_board = intelligence.content_performance(videos)[:top_n]
    trend = intelligence.market_trend(gmv_history) if gmv_history else None
    opportunities = [intelligence.affiliate_opportunity_estimate(p) for p in scored[:min(5, top_n)]]

    return {
        "report": "AFF-KD-001 Market Intelligence (ESTIMATES)",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "market": market, "currency": adapter.config.currency, "period": period,
        "integrity": INTEGRITY_BANNER,
        "data_source": {"provider": "kalodata", "mode": adapter.health()["mode"],
                        "all_estimates": True},
        "product_opportunities": [
            {"entity_id": r.get("entity_id"), "title": r.get("title"),
             "gmv_estimated": r.get("gmv_estimated"), "score": r["_opportunity"]["score"],
             "score_components": r["_opportunity"]["components"]} for r in scored],
        "affiliate_projections": opportunities,
        "creator_leaderboard": [
            {"entity_id": r.get("entity_id"), "name": r.get("name"),
             "gmv_per_video_estimated": r["_performance"]["gmv_per_video_estimated"]}
            for r in creator_board],
        "content_leaderboard": [
            {"entity_id": r.get("entity_id"), "title": r.get("title"),
             "content_index_estimated": r["_performance"]["content_index_estimated"]}
            for r in content_board],
        "market_trend": trend,
        "cost": {"estimated_usd_spent": meter.spent_estimate, "note": "mock provider = 0 real cost"},
    }
