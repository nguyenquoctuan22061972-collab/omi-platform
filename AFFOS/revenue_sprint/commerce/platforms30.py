"""30-platform affiliate catalog ported into AFFOS (ADDITIVE; 5 → 30 network).

Data + honest link rules ported from TOOL-AFFILIATE-30-NEN-TANG (read-only source). NO server/UI/
content-pipeline is ported — AFFOS already has its own. Reuses AFFOS/core/data_access.Repo for
products/offers/campaigns/tracking_links and feeds the existing attribution/revenue path.

Honesty (preserved from the source tool):
  * type 'param'  → the affiliate code is appended to the product URL automatically (+ optional subid).
  * type 'portal' → a network platform; the REAL affiliate link must be created in that platform's
    dashboard and pasted in. We only attach a sub-id. With no pasted link → ready=False + a warning.
    We NEVER fabricate an affiliate link we don't have rights to.
No network, no credentials, no cost. libs/affiliate/registry.py (the 5-network module) is untouched.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
_CORE = os.path.join(_ROOT, "AFFOS", "core")
sys.path.insert(0, _CORE)
import provenance  # noqa: E402  (AFFOS/core/provenance.py)

REGIONS = {"A": "Á (Asia/SEA)", "EU": "Châu Âu", "US": "Mỹ/Bắc Mỹ", "MENA": "Trung Đông & Phi"}

# Ported verbatim (id, name, emoji, region, type, param, note) — 30 platforms. 'portal' = network sàn.
PLATFORMS: List[Dict] = [
    {"id": "shopee", "name": "Shopee", "emoji": "🛍️", "region": "A", "type": "portal", "param": "af_siteid", "note": "VN/SEA • Shopee Affiliate 1-20%"},
    {"id": "lazada", "name": "Lazada", "emoji": "🏬", "region": "A", "type": "portal", "param": "sub_aff_id", "note": "SEA • Lazada Affiliate"},
    {"id": "tiktokshop", "name": "TikTok Shop", "emoji": "🎵", "region": "A", "type": "portal", "param": "", "note": "SEA/Global • TikTok Affiliate"},
    {"id": "tiki", "name": "Tiki", "emoji": "📘", "region": "A", "type": "portal", "param": "", "note": "VN • Tiki (AccessTrade)"},
    {"id": "aliexpress", "name": "AliExpress", "emoji": "🧧", "region": "A", "type": "portal", "param": "aff_fcid", "note": "CN/Global • AliExpress Portals"},
    {"id": "taobao", "name": "Taobao / Tmall", "emoji": "🐱", "region": "A", "type": "portal", "param": "", "note": "CN • Taobao Alliance"},
    {"id": "rakuten", "name": "Rakuten", "emoji": "🇯🇵", "region": "A", "type": "portal", "param": "", "note": "JP • Rakuten Affiliate"},
    {"id": "coupang", "name": "Coupang", "emoji": "🇰🇷", "region": "A", "type": "portal", "param": "", "note": "KR • Coupang Partners"},
    {"id": "flipkart", "name": "Flipkart", "emoji": "🇮🇳", "region": "A", "type": "param", "param": "affid", "note": "IN • ?affid="},
    {"id": "qoo10", "name": "Qoo10", "emoji": "🔟", "region": "A", "type": "portal", "param": "", "note": "SG/JP • Qoo10"},
    {"id": "amazon_eu", "name": "Amazon EU", "emoji": "📦", "region": "EU", "type": "param", "param": "tag", "note": "DE/FR/IT/ES • ?tag="},
    {"id": "zalando", "name": "Zalando", "emoji": "👗", "region": "EU", "type": "portal", "param": "", "note": "EU • Zalando (Awin)"},
    {"id": "awin", "name": "Awin", "emoji": "🔷", "region": "EU", "type": "portal", "param": "clickref", "note": "Mạng EU/UK"},
    {"id": "tradedoubler", "name": "Tradedoubler", "emoji": "🔶", "region": "EU", "type": "portal", "param": "epi", "note": "Mạng EU"},
    {"id": "allegro", "name": "Allegro", "emoji": "🇵🇱", "region": "EU", "type": "portal", "param": "", "note": "PL • Allegro Affiliate"},
    {"id": "bol", "name": "Bol.com", "emoji": "🇳🇱", "region": "EU", "type": "portal", "param": "", "note": "NL/BE • Bol Partner"},
    {"id": "cdiscount", "name": "Cdiscount", "emoji": "🇫🇷", "region": "EU", "type": "portal", "param": "", "note": "FR • Awin/Kwanko"},
    {"id": "amazon_us", "name": "Amazon US", "emoji": "📦", "region": "US", "type": "param", "param": "tag", "note": "US • ?tag="},
    {"id": "walmart", "name": "Walmart", "emoji": "🔵", "region": "US", "type": "portal", "param": "", "note": "US • Impact"},
    {"id": "target", "name": "Target", "emoji": "🎯", "region": "US", "type": "portal", "param": "", "note": "US • Impact"},
    {"id": "ebay", "name": "eBay", "emoji": "🏷️", "region": "US", "type": "param", "param": "mkcid", "note": "US/Global • EPN"},
    {"id": "clickbank", "name": "ClickBank", "emoji": "💾", "region": "US", "type": "param", "param": "hop", "note": "SP số • hoplink"},
    {"id": "shareasale", "name": "ShareASale", "emoji": "🟢", "region": "US", "type": "portal", "param": "afftrack", "note": "Mạng US"},
    {"id": "cj", "name": "CJ Affiliate", "emoji": "🟣", "region": "US", "type": "portal", "param": "sid", "note": "Commission Junction"},
    {"id": "impact", "name": "Impact", "emoji": "⚫", "region": "US", "type": "portal", "param": "subId1", "note": "Mạng toàn cầu"},
    {"id": "noon", "name": "Noon", "emoji": "🟡", "region": "MENA", "type": "portal", "param": "", "note": "UAE/KSA • Noon Affiliate"},
    {"id": "amazon_ae", "name": "Amazon.ae", "emoji": "📦", "region": "MENA", "type": "param", "param": "tag", "note": "UAE • ?tag="},
    {"id": "namshi", "name": "Namshi", "emoji": "👚", "region": "MENA", "type": "portal", "param": "", "note": "MENA • Arabclicks/Admitad"},
    {"id": "jumia", "name": "Jumia", "emoji": "🟠", "region": "MENA", "type": "portal", "param": "", "note": "MENA/Africa • Jumia"},
    {"id": "sixthstreet", "name": "6thStreet", "emoji": "🛒", "region": "MENA", "type": "portal", "param": "", "note": "MENA • Arabclicks"},
]

_BY_ID = {p["id"]: p for p in PLATFORMS}


def all_platforms() -> List[Dict]:
    return [dict(p) for p in PLATFORMS]


def by_region(region: str) -> List[Dict]:
    return [dict(p) for p in PLATFORMS if p["region"] == region]


def get(platform_id: str) -> Dict:
    if platform_id not in _BY_ID:
        raise KeyError(f"unknown platform: {platform_id}")
    return dict(_BY_ID[platform_id])


def _set_param(url: str, key: str, value: str) -> str:
    parts = urlparse(url)
    q = dict(parse_qsl(parts.query))
    if key and value:
        q[key] = value
    return urlunparse(parts._replace(query=urlencode(q)))


def build_aff_link(url: str, platform_id: str, aff_id: str = "", subid: str = "") -> Dict:
    """Build an affiliate link honestly.

    * param platforms: append `param=aff_id` (+subid) to the product URL → ready when aff_id given.
    * portal/network platforms: REQUIRE a real dashboard link as `url`; we only add a sub-id. If no
      aff_id/paste indicator is supplied we flag ready=False with a warning — never fabricate a link.
    Returns {link, ready, type, warn}.
    """
    p = get(platform_id)
    try:
        urlparse(url)
    except Exception:
        return {"link": url, "ready": False, "type": p["type"], "warn": "URL không hợp lệ"}

    if p["type"] == "param":
        if not aff_id:
            return {"link": url, "ready": False, "type": "param",
                    "warn": f"{p['name']}: cần mã affiliate ({p['param'] or 'tag'}) để tự gắn."}
        link = _set_param(url, p["param"] or "tag", aff_id)
        if subid:
            link = _set_param(link, "subid", subid)
        return {"link": link, "ready": True, "type": "param", "warn": ""}

    # portal / network
    if not aff_id:
        return {"link": url, "ready": False, "type": "portal",
                "warn": f"⚠️ {p['name']} là sàn mạng: hãy tạo link trong dashboard của họ rồi dán vào. "
                        f"Tool chỉ gắn sub-id. KHÔNG bịa link chưa có quyền."}
    # aff_id here means the user pasted their real dashboard aff link into `url`; attach sub-id only.
    link = _set_param(url, p["param"] or "subid", subid) if subid else url
    return {"link": link, "ready": True, "type": "portal", "warn": ""}


@dataclass
class Platforms30:
    """Catalog facade. AFFOS commerce uses this as the authoritative 30-platform network list."""

    def ids(self) -> List[str]:
        return [p["id"] for p in PLATFORMS]

    def count(self) -> int:
        return len(PLATFORMS)

    def regions(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for p in PLATFORMS:
            out[p["region"]] = out.get(p["region"], 0) + 1
        return out

    def ready(self, platform_id: str, aff_id: str = "") -> bool:
        return build_aff_link("https://example.com/p", platform_id, aff_id=aff_id)["ready"]


def ingest_offer(repo, product: Dict, platform_id: str, commission_rate: float,
                 aff_url: str = "", aff_id: str = "", subid: str = "",
                 channel_id: str = "yt-faceless-001") -> Dict:
    """Normalize one product for one platform → products+offers (SEEDED) + campaign + tracking_link.

    product: {id, title, price, currency?, url?}. aff_url overrides product['url'] for portal pastes.
    Writes into AFFOS data_access.Repo (reuse). Link built honestly via build_aff_link.
    Returns a summary incl. ready/warn.
    """
    p = get(platform_id)
    pid = product["id"]
    repo.insert("products", {"id": pid, "merchant_id": platform_id, "sku": pid,
                             "title": product.get("title", pid),
                             "price": float(product.get("price", 0.0)),
                             "currency": product.get("currency", "VND")})
    off_id = f"OF-{platform_id}-{pid}"
    repo.insert("offers", {"id": off_id, "product_id": pid, "merchant_id": platform_id,
                           "commission_rate": float(commission_rate), "active": 1,
                           **provenance.provenance(f"{platform_id}_catalog", pid, "SEEDED",
                                                    currency=product.get("currency", "VND"))})
    cid = f"CMP-{off_id}"
    repo.insert("campaigns", {"id": cid, "offer_id": off_id, "channel_id": channel_id,
                              "name": f"{p['name']} · {product.get('title', pid)}",
                              "status": "active", "budget": 0.0})
    base_url = aff_url or product.get("url", "https://example.com/p")
    link = build_aff_link(base_url, platform_id, aff_id=aff_id, subid=subid)
    tlid = f"TL-{cid}"
    repo.insert("tracking_links", {"id": tlid, "campaign_id": cid, "offer_id": off_id,
                                   "slug": cid.lower(), "target_url": link["link"]})
    return {"platform": platform_id, "region": p["region"], "type": p["type"],
            "offer_id": off_id, "campaign_id": cid, "tracking_link_id": tlid,
            "link": link["link"], "ready": link["ready"], "warn": link["warn"]}
