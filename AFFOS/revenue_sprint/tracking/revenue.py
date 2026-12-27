"""SIMULATED attribution chain + revenue report. REUSES revenue_store + attribution (no rewrite).

Every click/conversion/commission written here carries data_state=DRY_RUN and is SIMULATED. The report
marks `simulated=True` / `verified=False`. Per CTO rule, simulated numbers prove the attribution
mechanics ONLY and MUST NOT be reported as real orders, commission or revenue.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
_CORE = os.path.join(_ROOT, "AFFOS", "core")
_RUNTIME = os.path.join(_ROOT, "AFFOS", "runtime")
for p in (_ROOT, _CORE, _RUNTIME, os.path.join(_CORE, "attribution")):
    sys.path.insert(0, p)
import revenue_store  # noqa: E402  (AFFOS/runtime/revenue_store.py)
import attribution    # noqa: E402  (AFFOS/core/attribution/attribution.py)
import provenance     # noqa: E402  (AFFOS/core/provenance.py)

DATA_STATE = "DRY_RUN"   # simulated — never PRODUCTION_VERIFIED here


def _click_only(repo, tracking_link_id: str, srid: str, currency: str = "VND") -> None:
    """A non-converting click: write a click_event ONLY (no conversion, no commission)."""
    repo.insert("click_events", {"id": f"CE-{srid}", "tracking_link_id": tracking_link_id,
                                 "ts": "", "event_subtype": "SEEDED_CLICK",
                                 **provenance.provenance("shopee_sim", srid, DATA_STATE, currency=currency)})


def new_store(repo):
    """RevenueStore over the repo's SQLite connection, with the commission unique index."""
    st = revenue_store.RevenueStore(repo.conn, "?")
    st.init_schema(with_commission_unique=True)
    return st


def simulate_chain(repo, store, tracking_link_id: str, offer_id: str, order_value: float,
                   commission_amount: float, srid: str, currency: str = "VND",
                   status: str = "confirmed") -> bool:
    """Write ONE simulated click→conversion→commission for a tracking link. status 'confirmed' so it
    counts as recognized (simulated) revenue in attribution (money_status: CONFIRMED={APPROVED,CONFIRMED})."""
    action = {"source": "shopee_sim", "source_record_id": srid, "tracking_link_id": tracking_link_id,
              "offer_id": offer_id, "order_value": float(order_value),
              "commission_amount": float(commission_amount), "currency": currency, "status": status}
    return store.write_conversion_chain(action, data_state=DATA_STATE, on_duplicate="skip")


def simulate_campaign_traffic(repo, store, links: List[Dict], catalog_by_offer: Dict[str, Dict],
                              clicks_per_link: int = 10, conv_rate: float = 0.2) -> Dict:
    """Simulate traffic: N clicks per link, a fraction convert. Deterministic (no RNG).

    A click with no conversion is written as a chain with commission 0 and status 'pending' (not
    recognized). A converting click gets a 'confirmed' commission = price * commission_rate.
    """
    clicks = conversions = 0
    for link in links:
        off = catalog_by_offer.get(link["offer_id"], {})
        price = float(off.get("product", {}).get("price", 0.0))
        rate = float(off.get("commission_rate", 0.0))
        n_conv = int(round(clicks_per_link * conv_rate))
        for i in range(clicks_per_link):
            srid = f"{link['tracking_link_id']}-{i}"
            if i < n_conv:
                simulate_chain(repo, store, link["tracking_link_id"], link["offer_id"],
                               order_value=price, commission_amount=round(price * rate, 2),
                               srid=srid, status="confirmed")
                conversions += 1
            else:
                _click_only(repo, link["tracking_link_id"], srid)   # click, no conversion
            clicks += 1
    return {"clicks": clicks, "conversions": conversions, "data_state": DATA_STATE, "simulated": True}


def revenue_report(repo, content_cost: float = 0.0, ai_cost: float = 0.0,
                   infra_cost: float = 0.0, ad_cost: float = 0.0) -> Dict:
    """Attribution per campaign + totals, REUSING attribution.py. Marked simulated/unverified."""
    per = attribution.per_campaign(repo)
    totals = attribution.totals(repo, ai_cost=ai_cost, content_cost=content_cost,
                                infrastructure_cost=infra_cost, advertising_cost=ad_cost)
    return {
        "simulated": True,
        "verified": False,
        "data_state": DATA_STATE,
        "per_campaign": per,
        "totals": totals,
        "cost_inputs": {"content": content_cost, "ai": ai_cost, "infra": infra_cost, "ad": ad_cost},
        "disclaimer": "SIMULATED dry-run data — proves attribution mechanics only; NOT real orders, "
                      "commission or revenue.",
    }
