"""AFF-KD-001 — Intelligence layer (Phase 3). Transparent, configurable scoring over normalized rows.

Operates ONLY on AFFOS-normalized, estimate-stamped records (see normalize.py). Every number derived
here inherits the ESTIMATE classification — nothing produced here is recognized/actual revenue. Scores
are transparent: each returns its component contributions and the weights used, so a human can audit
exactly why a product/opportunity ranked where it did. No network, no cost, no mutation of inputs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from . import contracts


# --------------------------------------------------------------------------------------
# Configurable weights (CEO/operator tunable). Documented, not magic.
# --------------------------------------------------------------------------------------
@dataclass(frozen=True)
class ScoreWeights:
    demand: float = 0.40          # estimated GMV / sales volume
    margin: float = 0.30          # commission rate (affiliate attractiveness)
    momentum: float = 0.20        # period-over-period GMV growth (0 if no history)
    competition: float = 0.10     # inverse rank proxy (higher rank position = less saturated top slot)

    def as_dict(self) -> Dict[str, float]:
        return {"demand": self.demand, "margin": self.margin,
                "momentum": self.momentum, "competition": self.competition}


def _minmax(values: Sequence[float]) -> Dict[str, float]:
    xs = [float(v) for v in values if v is not None]
    lo = min(xs) if xs else 0.0
    hi = max(xs) if xs else 0.0
    return {"lo": lo, "hi": hi}


def _scale(v: Optional[float], bounds: Dict[str, float]) -> float:
    """Min-max scale to 0..1; flat batch -> 0.5 (neutral). Transparent and reproducible."""
    if v is None:
        return 0.0
    lo, hi = bounds["lo"], bounds["hi"]
    if hi <= lo:
        return 0.5
    return max(0.0, min(1.0, (float(v) - lo) / (hi - lo)))


def _is_estimate_record(rec: Dict) -> bool:
    return rec.get("_provenance", {}).get("is_estimate", False)


def score_products(records: List[Dict], weights: Optional[ScoreWeights] = None,
                   momentum_by_id: Optional[Dict[str, float]] = None) -> List[Dict]:
    """Return records annotated with a transparent opportunity score (sorted desc).

    `momentum_by_id` maps entity_id -> period-over-period GMV growth ratio (e.g. 0.2 = +20%);
    absent -> momentum component is 0 (honest: no history, no momentum credit).
    """
    w = weights or ScoreWeights()
    momentum_by_id = momentum_by_id or {}
    gmv_b = _minmax([r.get("gmv_estimated") for r in records])
    comm_b = _minmax([r.get("commission_rate") for r in records])
    mom_b = _minmax(list(momentum_by_id.values()) or [0.0])
    ranks = [r.get("rank") for r in records if r.get("rank") is not None]
    rank_hi = max(ranks) if ranks else 1

    out: List[Dict] = []
    for r in records:
        # defense-in-depth: scoring only consumes estimate-stamped records
        if not _is_estimate_record(r):
            raise ValueError("score_products requires provenance-stamped estimate records")
        eid = r.get("entity_id")
        demand = _scale(r.get("gmv_estimated"), gmv_b)
        margin = _scale(r.get("commission_rate"), comm_b)
        momentum = _scale(momentum_by_id.get(eid), mom_b) if eid in momentum_by_id else 0.0
        # competition proxy: a better (smaller) rank => closer to the contested top => scale by position
        rank = r.get("rank") or rank_hi
        competition = 1.0 - _scale(rank, {"lo": 1, "hi": max(rank_hi, 1)})
        components = {
            "demand": round(w.demand * demand, 6),
            "margin": round(w.margin * margin, 6),
            "momentum": round(w.momentum * momentum, 6),
            "competition": round(w.competition * competition, 6),
        }
        score = round(sum(components.values()), 6)
        annotated = dict(r)
        annotated["_opportunity"] = {
            "score": score, "components": components, "weights": w.as_dict(),
            "inputs": {"demand": demand, "margin": margin, "momentum": momentum,
                       "competition": competition},
            "classification": "ESTIMATE_DERIVED — not recognized revenue",
        }
        out.append(annotated)
    out.sort(key=lambda x: x["_opportunity"]["score"], reverse=True)
    return out


def market_trend(gmv_by_period: Dict[str, float]) -> Dict:
    """Period-over-period trend on ESTIMATED GMV. Returns growth ratios + direction. Honest on gaps."""
    periods = sorted(gmv_by_period)
    series = [(p, gmv_by_period[p]) for p in periods]
    deltas = []
    for (p0, v0), (p1, v1) in zip(series, series[1:]):
        growth = None if (v0 in (None, 0)) else round((v1 - v0) / v0, 4)
        deltas.append({"from": p0, "to": p1, "growth": growth})
    latest = deltas[-1]["growth"] if deltas else None
    direction = "flat"
    if latest is not None:
        direction = "up" if latest > 0.02 else ("down" if latest < -0.02 else "flat")
    return {"series": series, "deltas": deltas, "latest_growth": latest, "direction": direction,
            "classification": "ESTIMATE_DERIVED — not recognized revenue"}


def creator_performance(records: List[Dict]) -> List[Dict]:
    """Rank creators by estimated GMV-per-video efficiency (transparent, estimate-derived)."""
    out = []
    for r in records:
        videos = r.get("videos") or 0
        gmv = r.get("gmv_estimated") or 0.0
        eff = round(gmv / videos, 2) if videos else None
        a = dict(r)
        a["_performance"] = {"gmv_per_video_estimated": eff,
                             "classification": "ESTIMATE_DERIVED — not recognized revenue"}
        out.append(a)
    out.sort(key=lambda x: (x["_performance"]["gmv_per_video_estimated"] or -1), reverse=True)
    return out


def content_performance(records: List[Dict]) -> List[Dict]:
    """Rank videos by engagement × estimated GMV (transparent)."""
    out = []
    for r in records:
        eng = r.get("engagement_rate") or 0.0
        gmv = r.get("gmv_estimated") or 0.0
        a = dict(r)
        a["_performance"] = {"content_index_estimated": round(eng * gmv, 2),
                             "classification": "ESTIMATE_DERIVED — not recognized revenue"}
        out.append(a)
    out.sort(key=lambda x: x["_performance"]["content_index_estimated"], reverse=True)
    return out


def affiliate_opportunity_estimate(product: Dict, *, assumed_conversion: float = 0.01,
                                   assumed_traffic: int = 1000) -> Dict:
    """PROJECT a potential affiliate commission from a product's ESTIMATED metrics + explicit assumptions.

    This is a projection built on assumptions, NOT a forecast of actual revenue and NEVER recognized.
    Returns the full arithmetic so it is auditable.
    """
    price = product.get("price") or 0.0
    commission_rate = (product.get("commission_rate") or 0.0) / 100.0
    est_orders = assumed_traffic * assumed_conversion
    projected = round(est_orders * price * commission_rate, 2)
    return {
        "entity_id": product.get("entity_id"),
        "assumptions": {"conversion": assumed_conversion, "traffic": assumed_traffic},
        "inputs": {"price": price, "commission_rate_pct": product.get("commission_rate")},
        "projected_commission_estimated": projected,
        "classification": "PROJECTION — assumption-based estimate, NOT recognized revenue",
    }
