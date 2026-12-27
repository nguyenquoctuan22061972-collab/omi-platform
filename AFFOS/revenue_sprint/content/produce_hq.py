"""HQ dual-format producer: one input → video_9_16.mp4 + video_16_9.mp4 (distinct layouts),
two thumbnails, subtitles, voice, per-scene assets, QA (technical/visual/audio) + contact sheet,
and a manifest tracing input → assets → outputs. Offline, $0. Additive (keeps content/* modules).
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Dict, List, Optional

from . import script7 as SC
from . import assets as A
from . import tts as T
from . import profiles as PR
from . import composition as C
from . import visual_qa as QA


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for ch in iter(lambda: f.read(65536), b""):
            h.update(ch)
    return h.hexdigest()


def produce_hq(topic: str, product: Optional[Dict] = None, facts: Optional[List[str]] = None,
               offer: Optional[Dict] = None, outdir: str = "hq_output",
               affiliate_url: str = "") -> Dict:
    os.makedirs(outdir, exist_ok=True)
    work = os.path.abspath(outdir)

    # 1) SCRIPT (7-part, no fabrication)
    script = SC.build(topic, product=product, facts=facts, offer=offer)

    # 2) VOICE (SAPI adapter; honest about Vietnamese availability)
    tts = T.TTSAdapter(prefer_gender="Male", prefer_culture="vi")
    voice_info = tts.synth(script.narration, os.path.join(work, "voice.wav"), rate=0, volume=100)

    # 3) ASSETS per scene (placeholder provider — no local AI model). One set per profile resolution.
    ai = A.detect_local_ai_image_model()
    provider = A.get_provider()

    formats: Dict[str, Dict] = {}
    for profile in PR.both():
        pdir = os.path.join(work, profile.key.lower())
        os.makedirs(pdir, exist_ok=True)
        # copy voice into the profile workdir (composition runs with cwd=pdir)
        import shutil
        shutil.copyfile(os.path.join(work, "voice.wav"), os.path.join(pdir, "voice.wav"))
        a_list = A.build_assets(script.scenes, profile.width, profile.height, pdir, provider=provider)

        out_name = f"video_{'9_16' if profile.key.startswith('VERTICAL') else '16_9'}.mp4"
        thumb_name = f"thumb_{'9_16' if profile.key.startswith('VERTICAL') else '16_9'}.jpg"
        res = C.render_format(profile, script.scenes, a_list, os.path.join(pdir, "voice.wav"),
                              pdir, out_name, thumb_name)
        qa = QA.full_qa(res.mp4, profile.width, profile.height, a_list, len(script.scenes),
                        os.path.join(pdir, f"contact_{profile.key}.png"))
        formats[profile.key] = {
            "mp4": {"path": os.path.relpath(res.mp4, work), "sha256": _sha(res.mp4),
                    "bytes": os.path.getsize(res.mp4), "width": res.width, "height": res.height},
            "thumbnail": {"path": os.path.relpath(res.thumbnail, work), "sha256": _sha(res.thumbnail)},
            "subtitles": os.path.relpath(res.srt, work),
            "contact_sheet": qa["contact_sheet"],
            "qa": qa,
            "assets": [{"scene": a.scene_index, "path": os.path.relpath(a.path, work),
                        "role": a.role, "description": a.description, "position": a.position,
                        "source": a.source, "label": a.label, "provider": a.provider} for a in a_list],
            "durations": [round(d, 2) for d in res.durations],
        }

    # EXPORT script + subtitles copy at top level
    with open(os.path.join(work, "script.txt"), "w", encoding="utf-8") as f:
        f.write(script.title + "\n\n" + "\n".join(f"[{s.part}] {s.title} | {s.body} | VOICE: {s.voice}"
                                                  for s in script.scenes))

    manifest = {
        "topic": topic, "title": script.title, "script_source": script.source,
        "input": {"topic": topic, "product": product, "facts": facts or [], "offer": offer,
                  "affiliate_url": affiliate_url},
        "voice": {k: voice_info[k] for k in ("voice", "vietnamese_available", "spoke_romanized",
                                             "rate", "volume", "note")},
        "ai_image_model": ai,
        "scenes": [{"part": s.part, "title": s.title, "asset_role": s.asset_role} for s in script.scenes],
        "formats": formats,
        "cost_usd": 0.0,
        "cost_note": "SAPI5 voice + ffmpeg render, offline; no API/model-download/pip/network",
        "reproducible": True,
        "technical_pass_all": all(f["qa"]["all_technical_checks_pass"] for f in formats.values()),
        "content_quality": "NOT auto-judged — human/CTO review required",
    }
    with open(os.path.join(work, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest
