"""Shopee (Affiliate Network #001) — OFFLINE SAMPLE catalog → normalize → ingest → campaign + tracking.

ALL DATA IS SAMPLE/SEEDED (offline). No Shopee API, no credentials, no network, no cost. Products,
prices and commission rates below are illustrative sample values for a technical dry-run — they are
NOT a live Shopee catalog and must never be reported as real offers.

Reuses:
  * AFFOS/core/data_access.Repo         — the 27-table financial model (products/offers/campaigns/...).
  * AFFOS/core/provenance               — provenance stamps (data_state=SEEDED).
  * libs/affiliate.registry             — UTM + deep-link building (SHOPEE already a known network).
Adds only: the Shopee sample catalog + a thin normalizer + campaign/tracking-link creation.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
_CORE = os.path.join(_ROOT, "AFFOS", "core")
sys.path.insert(0, _ROOT)
sys.path.insert(0, _CORE)
import provenance  # noqa: E402  (AFFOS/core/provenance.py)
from libs.affiliate.registry import AffiliateRegistry  # noqa: E402

NETWORK = "shopee"          # Affiliate Network #001 (do NOT add other networks — CTO limit)
MERCHANT_ID = "SHOPEE-SAMPLE"

# --- OFFLINE SAMPLE catalog (illustrative; NOT a live Shopee feed) ---
SAMPLE_CATALOG: List[Dict] = [
    {"product_id": "SHP-1001", "title": "Binh giu nhiet inox 500ml", "price": 189000,
     "commission_rate": 0.12, "url": "https://shopee.vn/sample-product/1001"},
    {"product_id": "SHP-1002", "title": "Tai nghe Bluetooth the thao", "price": 349000,
     "commission_rate": 0.10, "url": "https://shopee.vn/sample-product/1002"},
    {"product_id": "SHP-1003", "title": "Den LED kep ban hoc", "price": 159000,
     "commission_rate": 0.15, "url": "https://shopee.vn/sample-product/1003"},
    {"product_id": "SHP-1004", "title": "Balo chong nuoc 25L", "price": 279000,
     "commission_rate": 0.11, "url": "https://shopee.vn/sample-product/1004"},
    {"product_id": "SHP-1005", "title": "Chuot khong day im lang", "price": 129000,
     "commission_rate": 0.09, "url": "https://shopee.vn/sample-product/1005"},
]


def normalize(raw: Dict) -> Dict:
    """Normalize a raw sample product into canonical product+offer+commission shape."""
    return {
        "product": {"id": raw["product_id"], "merchant_id": MERCHANT_ID,
                    "sku": raw["product_id"], "title": raw["title"],
                    "price": float(raw["price"]), "currency": "VND"},
        "offer": {"id": "OF-" + raw["product_id"], "product_id": raw["product_id"],
                  "merchant_id": MERCHANT_ID, "commission_rate": float(raw["commission_rate"]),
                  "active": 1},
        "commission_rate": float(raw["commission_rate"]),
        "target_url": raw["url"],
    }


def ingest_catalog(repo, catalog: Optional[List[Dict]] = None, limit: int = 5) -> List[Dict]:
    """Insert sample products + offers into the repo with SEEDED provenance. Returns normalized rows."""
    catalog = (catalog or SAMPLE_CATALOG)[:limit]
    out: List[Dict] = []
    for raw in catalog:
        nz = normalize(raw)
        repo.insert("products", nz["product"])
        repo.insert("offers", {**nz["offer"],
                               **provenance.provenance("shopee_sample", nz["product"]["id"],
                                                        "SEEDED", currency="VND")})
        out.append(nz)
    return out


def create_campaign(repo, offer_id: str, name: str, channel_id: str = "yt-faceless-001",
                    budget: float = 0.0) -> str:
    """Create a campaign row for one offer. Returns campaign_id."""
    cid = "CMP-" + offer_id
    repo.insert("campaigns", {"id": cid, "offer_id": offer_id, "channel_id": channel_id,
                              "name": name, "status": "active", "budget": budget})
    return cid


def create_tracking_link(repo, campaign_id: str, offer_id: str, target_url: str,
                         env: Optional[Dict] = None) -> Dict:
    """Create a tracking_link for a campaign, building the UTM/deep-link via libs/affiliate.registry.

    tracking_id comes from SHOPEE_TRACKING_ID env if present; in this offline sprint it is normally
    absent → the link is a SAMPLE deep-link (ready=False), never a live monetizable link.
    """
    reg = AffiliateRegistry(env or {})
    link = reg.campaign_link(NETWORK, target_url, campaign=campaign_id)  # UTM + deep-link abstraction
    slug = f"{campaign_id.lower()}"
    tlid = "TL-" + campaign_id
    repo.insert("tracking_links", {"id": tlid, "campaign_id": campaign_id, "offer_id": offer_id,
                                   "slug": slug, "target_url": link["utm_url"]})
    return {"tracking_link_id": tlid, "campaign_id": campaign_id, "offer_id": offer_id,
            "utm_url": link["utm_url"], "tracking_id_present": bool(link.get("tracking_id")),
            "ready_for_monetization": bool(link.get("ready")), "note": "SAMPLE link (offline, simulated)"}
