"""7-part commercial script (Hook→Problem→Product→Benefits→Evidence→Offer→CTA).

NO FABRICATION: benefits/specs/price/offer appear ONLY if provided in `product`/`facts`/`offer`.
Missing parts are omitted (not invented). Offline + deterministic. Vietnamese WITH diacritics
(for on-screen text + subtitles); the TTS adapter handles romanization for an English voice.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class Scene:
    part: str          # HOOK/PROBLEM/PRODUCT/BENEFITS/EVIDENCE/OFFER/CTA
    title: str         # short on-screen headline
    body: str          # supporting on-screen line
    voice: str         # narration for this scene (what the voice reads)
    asset_role: str    # role of the scene's illustration


@dataclass
class Script7:
    topic: str
    title: str
    scenes: List[Scene] = field(default_factory=list)
    source: str = "offline_7part_v1"

    @property
    def narration(self) -> str:
        return " ".join(s.voice for s in self.scenes)

    def subtitles(self) -> List[str]:
        return [s.voice for s in self.scenes]


def build(topic: str, product: Optional[Dict] = None, facts: Optional[List[str]] = None,
          offer: Optional[Dict] = None) -> Script7:
    product = product or {}
    facts = list(facts or [])
    name = product.get("title") or topic
    sc: List[Scene] = []

    sc.append(Scene("HOOK", "Bạn đang tìm sản phẩm này?",
                    f"{topic}", f"Nếu bạn đang quan tâm {topic}, xem hết video nhé.", "attention"))
    sc.append(Scene("PROBLEM", "Vấn đề thường gặp",
                    "Chọn sai, tốn tiền.", "Mua nhầm sản phẩm kém khiến bạn tốn tiền và thời gian.",
                    "problem"))
    sc.append(Scene("PRODUCT", name, "Lựa chọn đáng cân nhắc",
                    f"Hôm nay mình giới thiệu: {name}.", "product"))

    # BENEFITS — only from provided facts (no fabrication)
    if facts:
        body = facts[0]
        sc.append(Scene("BENEFITS", "Lợi ích chính", body,
                        "Điểm nổi bật: " + "; ".join(facts[:3]) + ".", "benefit"))
        # EVIDENCE — remaining facts are the "evidence" the caller supplied/verified
        if len(facts) > 1:
            sc.append(Scene("EVIDENCE", "Thông tin cung cấp", facts[1],
                            "Theo thông tin được cung cấp: " + facts[1] + ".", "evidence"))

    # OFFER — only if a valid price/offer was supplied
    if product.get("price"):
        price = product["price"]
        offer_line = f"Giá tham khảo: {price:,.0f}đ".replace(",", ".") if isinstance(price, (int, float)) else f"Giá: {price}"
        extra = f" {offer['note']}" if offer and offer.get("note") else ""
        sc.append(Scene("OFFER", "Giá & ưu đãi", (offer_line + extra).strip(),
                        (offer_line + extra).strip() + ".", "offer"))

    sc.append(Scene("CTA", "Xem link bên dưới", "Bấm vào link để tìm hiểu thêm",
                    "Link ở phần mô tả. Cảm ơn bạn đã xem!", "cta"))

    return Script7(topic=topic, title=(name + " — Review nhanh")[:100], scenes=sc)
