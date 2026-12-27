"""Per-platform field schema: AFFILIATE LINK slot + API credential slots + SEO slots (ADDITIVE).

Gives every one of the 30 platforms a declared place to attach its affiliate code / API credentials,
and an SEO utility that builds search-optimized metadata per product×platform. Reuses
libs/youtube.build_metadata. Offline, no real secrets stored — these are SLOTS (field descriptors +
env-var names). Honest: a slot being present ≠ a live credential; `is_configured` reports what is filled.
"""
from __future__ import annotations

import os
import re
import sys
import unicodedata
from typing import Dict, List, Optional

from . import platforms30 as P30

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, _ROOT)
from libs.youtube.runtime import build_metadata  # noqa: E402 (reuse metadata builder)


def _f(name: str, label: str, required: bool = False, secret: bool = False,
       env: str = "", kind: str = "text") -> Dict:
    return {"name": name, "label": label, "required": required, "secret": secret,
            "env": env, "kind": kind}


# ---- API credential slots per platform (env-var NAMES only; no values) ----
_UP = lambda pid: pid.upper()

# Platforms with a known public affiliate API → richer credential slots.
_API_EXTRA: Dict[str, List[Dict]] = {
    "amazon_us": [_f("partner_tag", "Partner Tag (?tag=)", True, env="AMAZON_US_PARTNER_TAG"),
                  _f("access_key", "PA-API Access Key", False, True, "AMAZON_US_ACCESS_KEY"),
                  _f("secret_key", "PA-API Secret Key", False, True, "AMAZON_US_SECRET_KEY")],
    "amazon_eu": [_f("partner_tag", "Partner Tag", True, env="AMAZON_EU_PARTNER_TAG"),
                  _f("access_key", "PA-API Access Key", False, True, "AMAZON_EU_ACCESS_KEY"),
                  _f("secret_key", "PA-API Secret Key", False, True, "AMAZON_EU_SECRET_KEY")],
    "amazon_ae": [_f("partner_tag", "Partner Tag", True, env="AMAZON_AE_PARTNER_TAG"),
                  _f("access_key", "PA-API Access Key", False, True, "AMAZON_AE_ACCESS_KEY"),
                  _f("secret_key", "PA-API Secret Key", False, True, "AMAZON_AE_SECRET_KEY")],
    "shopee": [_f("app_id", "Shopee App ID", False, env="SHOPEE_APP_ID"),
               _f("app_secret", "Shopee App Secret", False, True, "SHOPEE_APP_SECRET"),
               _f("af_siteid", "Affiliate Site ID (sub)", False, env="SHOPEE_AF_SITEID")],
    "lazada": [_f("app_key", "Lazada App Key", False, env="LAZADA_APP_KEY"),
               _f("app_secret", "Lazada App Secret", False, True, "LAZADA_APP_SECRET"),
               _f("sub_aff_id", "Sub Aff ID", False, env="LAZADA_SUB_AFF_ID")],
    "aliexpress": [_f("app_key", "AliExpress App Key", False, env="ALIEXPRESS_APP_KEY"),
                   _f("app_secret", "App Secret", False, True, "ALIEXPRESS_APP_SECRET"),
                   _f("tracking_id", "Tracking ID", False, env="ALIEXPRESS_TRACKING_ID")],
    "tiktokshop": [_f("aff_token", "TikTok Affiliate Token", False, True, "TIKTOKSHOP_AFF_TOKEN")],
    "cj": [_f("pat", "Personal Access Token", False, True, "CJ_PERSONAL_ACCESS_TOKEN"),
           _f("website_id", "Website ID", False, env="CJ_WEBSITE_ID")],
    "impact": [_f("account_sid", "Account SID", False, env="IMPACT_ACCOUNT_SID"),
               _f("auth_token", "Auth Token", False, True, "IMPACT_AUTH_TOKEN")],
    "awin": [_f("oauth_token", "OAuth Token", False, True, "AWIN_OAUTH_TOKEN"),
             _f("publisher_id", "Publisher ID", False, env="AWIN_PUBLISHER_ID")],
    "rakuten": [_f("token", "Rakuten Token", False, True, "RAKUTEN_TOKEN")],
    "ebay": [_f("campaign_id", "EPN Campaign ID", False, env="EBAY_CAMPAIGN_ID"),
             _f("token", "EPN Token", False, True, "EBAY_TOKEN")],
    "flipkart": [_f("affiliate_id", "Affiliate ID", False, env="FLIPKART_AFFILIATE_ID"),
                 _f("token", "Affiliate Token", False, True, "FLIPKART_TOKEN")],
    "clickbank": [_f("nickname", "ClickBank Nickname (hop)", True, env="CLICKBANK_NICKNAME")],
    "shareasale": [_f("affiliate_id", "ShareASale Affiliate ID", False, env="SHAREASALE_AFF_ID"),
                   _f("token", "API Token", False, True, "SHAREASALE_TOKEN")],
    # Platforms fulfilled via a network (Impact/Awin/AccessTrade/Admitad/Arabclicks): dashboard link.
    "walmart": [_f("via", "Qua mạng Impact", False, env="")],
    "target": [_f("via", "Qua mạng Impact", False, env="")],
}


def link_fields(platform_id: str) -> List[Dict]:
    """Slot(s) to attach the affiliate link/code (depends on param vs portal)."""
    p = P30.get(platform_id)
    if p["type"] == "param":
        return [_f("aff_code", f"Mã affiliate ({p['param'] or 'tag'})", True, env=f"{_UP(platform_id)}_AFF_CODE"),
                _f("subid", "Sub-ID (tùy chọn)", False, env=f"{_UP(platform_id)}_SUBID")]
    return [_f("dashboard_link", f"Link affiliate tạo trong dashboard {p['name']}", True,
              env=f"{_UP(platform_id)}_AFF_LINK", kind="url"),
            _f("subid", "Sub-ID (tùy chọn)", False, env=f"{_UP(platform_id)}_SUBID")]


def api_fields(platform_id: str) -> List[Dict]:
    """API credential slots for the platform (env-var names only; no real values here).

    Platforms with a known affiliate API get rich slots (_API_EXTRA). Every OTHER platform still gets
    one generic credential slot — a place to paste the network/dashboard API token IF the network
    provides one — so all 30 platforms have an API slot (honest: empty until the user fills it)."""
    p = P30.get(platform_id)
    extra = _API_EXTRA.get(platform_id)
    if extra:
        return list(extra)
    return [_f("api_token", f"API/Token mạng ({p['name']}) — nếu có",
               False, True, f"{_UP(platform_id)}_API_TOKEN")]


# ---- SEO slots + generator ----
SEO_FIELDS: List[Dict] = [
    _f("seo_title", "SEO Title (≤60)", True),
    _f("meta_description", "Meta Description (≤160)", True),
    _f("slug", "URL slug", True),
    _f("keywords", "Keywords", False, kind="list"),
    _f("hashtags", "Hashtags", False, kind="list"),
    _f("og_title", "Open Graph Title", False),
    _f("og_description", "Open Graph Description", False),
    _f("canonical", "Canonical URL", False, kind="url"),
]


def _slugify(s: str) -> str:
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").replace("đ", "d").replace("Đ", "D")
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower()
    return s[:60] or "san-pham"


def build_seo(product: Dict, platform_id: str, keywords: Optional[List[str]] = None,
              canonical: str = "") -> Dict:
    """Build SEO metadata for a product on a platform. Derived ONLY from given data (no fabrication).

    Reuses libs/youtube.build_metadata for the base title/description/tags, then adds slug/hashtags/OG.
    """
    p = P30.get(platform_id)
    title = str(product.get("title", "")).strip() or "San pham"
    seo_title = f"{title} | {p['name']}"
    if len(seo_title) > 60:
        seo_title = seo_title[:57].rstrip() + "..."
    price = product.get("price")
    price_txt = f" Giá tham khảo {int(price):,}đ.".replace(",", ".") if isinstance(price, (int, float)) and price else ""
    meta = (f"{title} trên {p['name']}.{price_txt} Xem đánh giá & link mua.").strip()
    if len(meta) > 160:
        meta = meta[:157].rstrip() + "..."
    kws = list(keywords or [])
    base_kws = [title.lower(), p["name"].lower(), "review", "mua", "giá"]
    for k in base_kws:
        if k not in kws:
            kws.append(k)
    kws = kws[:12]
    meta_obj = build_metadata(title=seo_title, description=meta, tags=kws, privacy="private")
    return {
        "seo_title": seo_title,
        "meta_description": meta,
        "slug": _slugify(title),
        "keywords": kws,
        "hashtags": ["#" + re.sub(r"[^a-z0-9]", "", k.replace(" ", "")) for k in kws[:6] if k],
        "og_title": seo_title,
        "og_description": meta,
        "canonical": canonical,
        "youtube_metadata": meta_obj,   # reused builder output (title≤100/desc/tags)
        "platform": platform_id,
    }


def fields_for(platform_id: str) -> Dict:
    """Full field set for a platform: link slot + API slots + SEO slots."""
    return {"platform": platform_id, "link": link_fields(platform_id),
            "api": api_fields(platform_id), "seo": SEO_FIELDS}


def is_configured(platform_id: str, config: Dict) -> Dict:
    """Report which REQUIRED link fields are filled by `config` (dict of name->value). No secrets logged."""
    link = link_fields(platform_id)
    required = [f["name"] for f in link if f["required"]]
    filled = [n for n in required if config.get(n)]
    return {"platform": platform_id, "required": required, "filled": filled,
            "ready": len(filled) == len(required)}


def audit_fields() -> List[Dict]:
    """Coverage over all 30 platforms: does each have link slot + API slot + SEO slot?"""
    out = []
    for p in P30.all_platforms():
        pid = p["id"]
        lf, af = link_fields(pid), api_fields(pid)
        out.append({"id": pid, "name": p["name"], "region": p["region"], "type": p["type"],
                    "has_link_slot": len(lf) > 0, "link_fields": len(lf),
                    "has_api_slot": True, "api_fields": len(af),
                    "has_seo_slot": len(SEO_FIELDS) > 0, "seo_fields": len(SEO_FIELDS)})
    return out
