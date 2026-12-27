"""Voice (Windows SAPI5) + Video (ffmpeg) + QA (ffprobe) — all LOCAL, FREE, OFFLINE.

No network, no API, no credentials, no paid service. Voice uses the Windows built-in
System.Speech synthesizer via PowerShell (offline). Video is built with ffmpeg drawtext slides
muxed with the voice WAV into a real H.264/AAC MP4. QA reads the MP4 back with ffprobe.

Everything is deterministic given the same script + voice. Re-running overwrites the same output
folder with equivalent artifacts.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional

# ---- local tool discovery (no install, no network) ----
FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
_WIN_FONTS = [r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\segoeui.ttf"]


class ToolMissing(RuntimeError):
    pass


def tools_status() -> Dict[str, Optional[str]]:
    return {"ffmpeg": FFMPEG, "ffprobe": FFPROBE,
            "font": next((f for f in _WIN_FONTS if os.path.exists(f)), None)}


def _run(cmd: List[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


# ---------------------------------------------------------------- VOICE (SAPI5)
_PS_SPEAK = r"""
param([string]$TextFile, [string]$OutWav, [string]$VoiceName, [int]$Rate)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try { if ($VoiceName) { $s.SelectVoice($VoiceName) } } catch {}
$s.Rate = $Rate
$s.SetOutputToWaveFile($OutWav)
$text = [System.IO.File]::ReadAllText($TextFile, [System.Text.Encoding]::UTF8)
$s.Speak($text)
$s.Dispose()
"""


def synth_voice(text: str, out_wav: str, voice_name: str = "Microsoft Zira Desktop",
                rate: int = 0) -> str:
    """Synthesize `text` to a WAV using the offline Windows SAPI5 voice. Returns out_wav path."""
    workdir = os.path.dirname(os.path.abspath(out_wav)) or "."
    os.makedirs(workdir, exist_ok=True)
    txt = os.path.join(workdir, "_voice_in.txt")
    ps1 = os.path.join(workdir, "_speak.ps1")
    with open(txt, "w", encoding="utf-8") as f:
        f.write(text)
    with open(ps1, "w", encoding="utf-8") as f:
        f.write(_PS_SPEAK)
    cp = _run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1,
               "-TextFile", txt, "-OutWav", os.path.abspath(out_wav),
               "-VoiceName", voice_name, "-Rate", str(rate)])
    if cp.returncode != 0 or not os.path.exists(out_wav):
        raise ToolMissing(f"SAPI synth failed: {cp.stderr.strip()[:300]}")
    return out_wav


# ---------------------------------------------------------------- PROBE / DURATION
def probe(path: str) -> Dict:
    if not FFPROBE:
        raise ToolMissing("ffprobe not found")
    cp = _run([FFPROBE, "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", path])
    if cp.returncode != 0:
        raise ToolMissing(f"ffprobe failed: {cp.stderr.strip()[:200]}")
    return json.loads(cp.stdout or "{}")


def duration_seconds(path: str) -> float:
    info = probe(path)
    try:
        return float(info.get("format", {}).get("duration") or 0.0)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------- VIDEO (ffmpeg)
def _font(workdir: str) -> str:
    src = next((f for f in _WIN_FONTS if os.path.exists(f)), None)
    if not src:
        raise ToolMissing("no Windows TTF font found")
    dst = os.path.join(workdir, "font.ttf")
    if not os.path.exists(dst):
        shutil.copyfile(src, dst)
    return "font.ttf"  # relative; ffmpeg runs with cwd=workdir (avoids C: colon escaping)


def _slide(workdir: str, idx: int, text: str, seconds: float, font_rel: str,
           w: int = 1280, h: int = 720) -> str:
    """One slide clip: solid background + centered wrapped text (text via textfile → no escaping)."""
    if not FFMPEG:
        raise ToolMissing("ffmpeg not found")
    txtfile = f"slide_{idx}.txt"
    with open(os.path.join(workdir, txtfile), "w", encoding="utf-8") as f:
        f.write(text)
    out = f"slide_{idx}.mp4"
    vf = (f"drawtext=fontfile={font_rel}:textfile={txtfile}:fontcolor=white:fontsize=46:"
          f"line_spacing=14:x=(w-text_w)/2:y=(h-text_h)/2")
    cmd = [FFMPEG, "-y", "-f", "lavfi", "-i", f"color=c=0x0E1A2B:s={w}x{h}:d={seconds:.3f}:r=30",
           "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-t", f"{seconds:.3f}", out]
    cp = _run(cmd, cwd=workdir)
    if cp.returncode != 0 or not os.path.exists(os.path.join(workdir, out)):
        raise ToolMissing(f"slide {idx} render failed: {cp.stderr.strip()[-400:]}")
    return out


def _srt_time(t: float) -> str:
    h = int(t // 3600); m = int((t % 3600) // 60); s = int(t % 60); ms = int((t - int(t)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(segments: List[str], per: List[float], srt_path: str) -> str:
    lines, t = [], 0.0
    for i, (seg, d) in enumerate(zip(segments, per), 1):
        lines.append(str(i)); lines.append(f"{_srt_time(t)} --> {_srt_time(t + d)}")
        lines.append(seg); lines.append(""); t += d
    with open(srt_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return srt_path


@dataclass
class RenderResult:
    mp4: str
    wav: str
    srt: str
    slides: int
    duration: float
    probe: Dict = field(default_factory=dict)


def render_video(slide_texts: List[str], narration: str, outdir: str,
                 voice_name: str = "Microsoft Zira Desktop", min_slide: float = 2.0) -> RenderResult:
    """Full EDIT→MP4: voice (SAPI) → slides (ffmpeg) → concat → mux → MP4. Returns artifact paths."""
    if not FFMPEG or not FFPROBE:
        raise ToolMissing(f"ffmpeg/ffprobe required: {tools_status()}")
    os.makedirs(outdir, exist_ok=True)
    work = os.path.abspath(outdir)

    # 1) VOICE
    wav = os.path.join(work, "voice.wav")
    synth_voice(narration, wav, voice_name=voice_name)
    total = max(duration_seconds(wav), min_slide * len(slide_texts))

    # 2) per-slide durations (equal split, >= min_slide)
    n = max(1, len(slide_texts))
    per = [max(min_slide, total / n)] * n

    # 3) SLIDES
    font_rel = _font(work)
    slide_files = [_slide(work, i, t, d, font_rel) for i, (t, d) in enumerate(zip(slide_texts, per))]

    # 4) CONCAT slides (same codec params → stream copy)
    listf = os.path.join(work, "concat.txt")
    with open(listf, "w", encoding="utf-8") as f:
        for sf in slide_files:
            f.write(f"file '{sf}'\n")
    slides_mp4 = "slides.mp4"
    cp = _run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", "concat.txt",
               "-c", "copy", slides_mp4], cwd=work)
    if cp.returncode != 0:
        raise ToolMissing(f"concat failed: {cp.stderr.strip()[-400:]}")

    # 5) MUX video + voice → final MP4 (H.264 + AAC)
    mp4 = os.path.join(work, "video.mp4")
    cp = _run([FFMPEG, "-y", "-i", slides_mp4, "-i", "voice.wav",
               "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest",
               os.path.basename(mp4)], cwd=work)
    if cp.returncode != 0 or not os.path.exists(mp4):
        raise ToolMissing(f"mux failed: {cp.stderr.strip()[-400:]}")

    # 6) CAPTIONS
    srt = write_srt(slide_texts, per, os.path.join(work, "captions.srt"))
    info = probe(mp4)
    return RenderResult(mp4=mp4, wav=wav, srt=srt, slides=len(slide_files),
                        duration=duration_seconds(mp4), probe=info)


# ---------------------------------------------------------------- QA
def qa_report(r: RenderResult, min_duration: float = 3.0, max_duration: float = 600.0,
              min_slides: int = 3) -> Dict:
    """Verify audio, video, duration, format. Returns a PASS/FAIL report (criteria B)."""
    streams = r.probe.get("streams", [])
    vid = [s for s in streams if s.get("codec_type") == "video"]
    aud = [s for s in streams if s.get("codec_type") == "audio"]
    checks = {
        "playable_container": bool(r.probe.get("format")),
        "has_video_stream": len(vid) >= 1,
        "has_audio_stream": len(aud) >= 1,
        "duration_in_range": min_duration <= r.duration <= max_duration,
        "audio_matches_video": bool(aud) and abs(
            float(aud[0].get("duration", r.duration)) - r.duration) <= max(1.5, r.duration * 0.25),
        "min_slides_met": r.slides >= min_slides,
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "duration_s": round(r.duration, 3),
        "video_codec": vid[0].get("codec_name") if vid else None,
        "audio_codec": aud[0].get("codec_name") if aud else None,
        "slides": r.slides,
        "verified": "local-offline-ffprobe",  # structural QA; NOT a claim about content quality
    }
