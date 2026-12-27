"""Orchestrate the content pipeline into an EXPORT package with full input→output traceability.

IDEA→RESEARCH→SCRIPT (script.py) → VOICE→EDIT→MP4 (engine.py) → QA (engine.qa_report) →
EXPORT (mp4 + script.txt + captions.srt + metadata.json + qa.json + manifest.json).

Reuses libs/youtube.build_metadata for title/description/tags. Offline, free, no network.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from typing import Dict, List, Optional

from . import script as S
from . import engine as E

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, _ROOT)
from libs.youtube.runtime import build_metadata  # noqa: E402 (reuse, dry-run metadata builder)


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def produce(topic: str, facts: Optional[List[str]] = None, product: Optional[Dict] = None,
            outdir: str = "output", voice_name: str = "Microsoft Zira Desktop",
            tags: Optional[List[str]] = None, affiliate_url: str = "") -> Dict:
    """Produce one real MP4 + export package. Returns a manifest dict (also written to manifest.json)."""
    os.makedirs(outdir, exist_ok=True)
    sc = S.build_script(topic, facts=facts, product=product)

    # VOICE → EDIT → MP4
    r = E.render_video(S.slides_text(sc), sc.narration, outdir, voice_name=voice_name)
    qa = E.qa_report(r)

    # Metadata (reuse youtube builder) — description carries the affiliate link line if provided
    desc_lines = [sc.narration]
    if affiliate_url:
        desc_lines.append("")
        desc_lines.append(f"Link san pham (SAMPLE): {affiliate_url}")
    metadata = build_metadata(title=sc.title, description="\n".join(desc_lines),
                              tags=(tags or [topic.split()[0], "review", "shopee"]), privacy="private")

    # EXPORT package files
    with open(os.path.join(outdir, "script.txt"), "w", encoding="utf-8") as f:
        f.write(sc.title + "\n\n" + "\n".join(sc.segments))
    with open(os.path.join(outdir, "metadata.json"), "w", encoding="utf-8") as f:
        json.dump(metadata, f, ensure_ascii=False, indent=2)
    with open(os.path.join(outdir, "qa.json"), "w", encoding="utf-8") as f:
        json.dump(qa, f, ensure_ascii=False, indent=2)

    manifest = {
        "topic": topic,
        "script_source": sc.source,
        "input": {"topic": topic, "facts": sc.facts, "product": product, "affiliate_url": affiliate_url},
        "artifacts": {
            "mp4": {"path": os.path.basename(r.mp4), "sha256": _sha256(r.mp4),
                    "bytes": os.path.getsize(r.mp4), "duration_s": round(r.duration, 3),
                    "video_codec": qa.get("video_codec"), "audio_codec": qa.get("audio_codec")},
            "voice_wav": {"path": os.path.basename(r.wav), "sha256": _sha256(r.wav)},
            "captions_srt": {"path": os.path.basename(r.srt)},
            "script_txt": {"path": "script.txt"},
            "metadata_json": {"path": "metadata.json"},
            "qa_json": {"path": "qa.json"},
        },
        "qa_passed": qa["passed"],
        "cost_usd": 0.0,
        "cost_note": "local SAPI5 voice + ffmpeg render — no API, no network, no paid service",
        "reproducible": True,
    }
    with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest
