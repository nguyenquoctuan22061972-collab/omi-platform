"""End-to-end driver (ADDITIVE, offline, $0):

IDEA → PRODUCT → CONTENT → MP4 → DISTRIBUTION PACKAGE → TRACKING LINK → CLICK → CONVERSION →
COMMISSION → REVENUE REPORT.

All commerce/tracking data is SIMULATED (SEEDED/DRY_RUN) and labelled as such. Content (MP4) is REAL.
No network, no credentials, no cost. Re-running regenerates equivalent artifacts.

Usage:  python -I AFFOS/revenue_sprint/run_sprint.py <output_dir>
"""
from __future__ import annotations

import json
import os
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "AFFOS", "core"))

from AFFOS.revenue_sprint.commerce import shopee          # noqa: E402
from AFFOS.revenue_sprint.tracking import revenue          # noqa: E402
from AFFOS.revenue_sprint.content import produce           # noqa: E402
from data_access import Repo                                # noqa: E402 (AFFOS/core/data_access.py)


def run(outdir: str, clicks_per_link: int = 10, conv_rate: float = 0.2) -> dict:
    os.makedirs(outdir, exist_ok=True)

    # 1) COMMERCE: Shopee sample catalog → normalize → ingest (SEEDED)
    repo = Repo(data_state="DRY_RUN")
    normalized = shopee.ingest_catalog(repo, limit=5)
    catalog_by_offer = {n["offer"]["id"]: n for n in normalized}

    # 2) CAMPAIGN + TRACKING LINKS per product
    links = []
    for n in normalized:
        off = n["offer"]["id"]
        cid = shopee.create_campaign(repo, off, name=f"YT faceless · {n['product']['title']}")
        link = shopee.create_tracking_link(repo, cid, off, n["target_url"])
        links.append(link)

    # 3) CONTENT: real MP4 for the first product (promoting its SAMPLE affiliate link)
    first = normalized[0]
    content = produce.produce(
        topic=first["product"]["title"],
        facts=["San pham mau de minh hoa dry-run.", "Gia va hoa hong la gia tri mau.",
               "Khong phai chao hang that."],
        product={"title": first["product"]["title"]},
        outdir=os.path.join(outdir, "content"),
        affiliate_url=links[0]["utm_url"],
        tags=["review", "shopee", "faceless"],
    )

    # 4) TRACKING: simulate click→conversion→commission (DRY_RUN) + REVENUE REPORT
    store = revenue.new_store(repo)
    traffic = revenue.simulate_campaign_traffic(repo, store, links, catalog_by_offer,
                                                clicks_per_link=clicks_per_link, conv_rate=conv_rate)
    report = revenue.revenue_report(repo, content_cost=0.0, ai_cost=0.0)

    summary = {
        "pipeline": "IDEA→PRODUCT→CONTENT→MP4→DISTRIBUTION→TRACKING→CLICK→CONVERSION→COMMISSION→REVENUE",
        "commerce": {"network": shopee.NETWORK, "products_ingested": len(normalized),
                     "campaigns": len(links), "tracking_links": len(links)},
        "content": {"mp4": content["artifacts"]["mp4"], "qa_passed": content["qa_passed"],
                    "cost_usd": content["cost_usd"]},
        "traffic_simulated": traffic,
        "revenue_report": report,
        "cost_usd_total": 0.0,
        "verified_revenue": False,
        "note": "Content MP4 is REAL. Commerce/tracking/revenue are SIMULATED (DRY_RUN) — not real money.",
    }
    with open(os.path.join(outdir, "sprint_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    return summary


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    out = sys.argv[1] if len(sys.argv) > 1 else "revenue_sprint_output"
    s = run(out)
    print(json.dumps(s, ensure_ascii=False, indent=2))
