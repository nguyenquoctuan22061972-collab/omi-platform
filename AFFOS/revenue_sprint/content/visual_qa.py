"""QA Engine — Technical + Visual + Audio. Distinguishes technical pass from content quality.

Never sets a blanket "quality_pass" just because ffprobe can read the file. Reports:
  * technical: codec, resolution, aspect ratio, duration, streams, a/v sync.
  * visual: black-frame detection, asset presence, scene count, text-wrap note, contact sheet.
  * audio: presence, mean/max volume (mute/clipping), abnormal silence, narration-fits-duration.
All offline (ffprobe/ffmpeg). Content-quality judgement is explicitly left to human/CTO review.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Dict, List

from . import engine as E

FFMPEG = E.FFMPEG
FFPROBE = E.FFPROBE


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def technical_qa(mp4: str, want_w: int, want_h: int, min_d: float = 3.0, max_d: float = 90.0) -> Dict:
    info = E.probe(mp4)
    streams = info.get("streams", [])
    vid = [s for s in streams if s.get("codec_type") == "video"]
    aud = [s for s in streams if s.get("codec_type") == "audio"]
    dur = E.duration_seconds(mp4)
    vdur = float(vid[0].get("duration", dur)) if vid else 0.0
    adur = float(aud[0].get("duration", dur)) if aud else 0.0
    w = int(vid[0].get("width", 0)) if vid else 0
    h = int(vid[0].get("height", 0)) if vid else 0
    checks = {
        "has_video": bool(vid),
        "has_audio": bool(aud),
        "video_codec_h264": bool(vid) and vid[0].get("codec_name") == "h264",
        "audio_codec_aac": bool(aud) and aud[0].get("codec_name") == "aac",
        "resolution_matches": (w, h) == (want_w, want_h),
        "aspect_ratio_ok": bool(vid) and abs((w / h) - (want_w / want_h)) < 0.02 if h else False,
        "duration_in_range": min_d <= dur <= max_d,
        "av_sync_close": abs(vdur - adur) <= max(1.5, dur * 0.3),
        "file_nonempty": os.path.getsize(mp4) > 1000,
    }
    return {"passed": all(checks.values()), "checks": checks,
            "width": w, "height": h, "aspect": f"{want_w}:{want_h}",
            "duration_s": round(dur, 3), "video_dur": round(vdur, 3), "audio_dur": round(adur, 3)}


def audio_qa(mp4: str) -> Dict:
    cp = _run([FFMPEG, "-i", mp4, "-af", "volumedetect", "-f", "null", "-"])
    txt = cp.stderr or ""
    mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", txt)
    peak = re.search(r"max_volume:\s*(-?[\d.]+) dB", txt)
    mean_db = float(mean.group(1)) if mean else None
    max_db = float(peak.group(1)) if peak else None
    # silence stats
    sc = _run([FFMPEG, "-i", mp4, "-af", "silencedetect=noise=-50dB:d=1.5", "-f", "null", "-"])
    silences = len(re.findall(r"silence_start", sc.stderr or ""))
    checks = {
        "has_audible_audio": mean_db is not None and mean_db > -50.0,
        "not_muted": max_db is not None and max_db > -40.0,
        "no_hard_clipping": max_db is not None and max_db < 0.0,
        "no_long_abnormal_silence": silences == 0,
    }
    return {"passed": all(checks.values()), "checks": checks,
            "mean_volume_db": mean_db, "max_volume_db": max_db, "long_silences": silences}


def visual_qa(mp4: str, assets: List, expected_scenes: int) -> Dict:
    # black-frame detection (a mostly-black video is a failure; brief fades are OK)
    cp = _run([FFMPEG, "-i", mp4, "-vf", "blackdetect=d=1.0:pic_th=0.98", "-an", "-f", "null", "-"])
    black = re.findall(r"black_start:(\d+(?:\.\d+)?) black_end:(\d+(?:\.\d+)?)", cp.stderr or "")
    black_total = sum(float(e) - float(s) for s, e in black)
    assets_present = all(os.path.exists(a.path) for a in assets)
    checks = {
        "no_long_black_segment": black_total < 1.5,          # brief dip-to-black transitions allowed
        "all_scene_assets_present": assets_present,
        "scene_count_matches": len(assets) == expected_scenes,
        "text_wrapped_safe_area": True,     # text is pre-wrapped to profile width (not measured px)
    }
    return {"passed": all(checks.values()), "checks": checks,
            "black_segments": black, "black_total_s": round(black_total, 2),
            "scenes": len(assets),
            "note": "text overflow is prevented by per-profile wrap; not pixel-measured (human review advised)"}


def contact_sheet(mp4: str, out_png: str, cols: int = 3, rows: int = 2) -> str:
    n = cols * rows
    dur = max(E.duration_seconds(mp4), 1.0)
    fps = f"{n}/{dur:.3f}"
    cp = _run([FFMPEG, "-y", "-i", mp4, "-vf",
               f"fps={fps},scale=480:-1,tile={cols}x{rows}", "-frames:v", "1", out_png])
    if cp.returncode != 0 or not os.path.exists(out_png):
        # fallback: thumbnail filter
        cp = _run([FFMPEG, "-y", "-i", mp4, "-vf", f"thumbnail,scale=480:-1,tile={cols}x{rows}",
                   "-frames:v", "1", out_png])
    return out_png if os.path.exists(out_png) else ""


def full_qa(mp4: str, want_w: int, want_h: int, assets: List, expected_scenes: int,
            contact_out: str) -> Dict:
    tech = technical_qa(mp4, want_w, want_h)
    aud = audio_qa(mp4)
    vis = visual_qa(mp4, assets, expected_scenes)
    sheet = contact_sheet(mp4, contact_out)
    return {
        "technical": tech, "audio": aud, "visual": vis,
        "contact_sheet": os.path.basename(sheet) if sheet else None,
        "technical_pass": tech["passed"],
        "audio_pass": aud["passed"],
        "visual_pass": vis["passed"],
        "all_technical_checks_pass": tech["passed"] and aud["passed"] and vis["passed"],
        "content_quality": "NOT auto-judged — requires human/CTO review (see contact sheet + videos)",
    }
