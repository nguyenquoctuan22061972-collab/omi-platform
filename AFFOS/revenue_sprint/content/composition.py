"""Visual Composition Engine — per-profile scene composition with motion + transitions + typography.

Per scene: full-bleed asset → Ken Burns zoom/pan (zoompan) → title/body typography (hierarchy, box,
safe-area wrap) → dip-to-black fade transition at scene edges. Scenes concatenated (exact timeline so
subtitles sync), subtitles burned (libass, Vietnamese diacritics), voice muxed. One distinct thumbnail
per profile. All offline via ffmpeg; no resize-only shortcut (layout differs per profile).
"""
from __future__ import annotations

import os
import subprocess
import textwrap
from dataclasses import dataclass, field
from typing import Dict, List

from . import engine as E           # reuse FFMPEG/FFPROBE + probe/duration
from . import subtitles as SUB

FFMPEG = E.FFMPEG
FFPROBE = E.FFPROBE


def _run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def _tf(workdir: str, name: str, text: str) -> str:
    with open(os.path.join(workdir, name), "w", encoding="utf-8") as f:
        f.write(text)
    return name


def _wrap(s: str, n: int) -> str:
    return "\n".join(textwrap.wrap(s, width=n)) or s


def _font(workdir: str) -> str:
    import shutil
    src = r"C:\Windows\Fonts\segoeui.ttf"
    dst = os.path.join(workdir, "font.ttf")
    if not os.path.exists(dst):
        shutil.copyfile(src, dst)
    return "font.ttf"


def scene_clip(profile, asset, scene, duration: float, workdir: str, idx: int,
               fade: float = 0.4) -> str:
    """Render one scene clip (silent) with zoom/pan + title/body typography + edge fades."""
    w, h = profile.dims()
    font = _font(workdir)
    big_w, big_h = int(w * 1.12), int(h * 1.12)     # scale up so zoompan can pan without black edges
    frames = max(1, int(round(duration * 30)))
    title_tf = _tf(workdir, f"t_title_{idx}.txt", _wrap(scene.title, profile.wrap_chars_title))
    body_tf = _tf(workdir, f"t_body_{idx}.txt", _wrap(scene.body, profile.wrap_chars_body))
    ty = int(h * profile.title_y); by = int(h * profile.body_y)
    fo = max(0.0, duration - fade)
    vf = (
        f"scale={big_w}x{big_h},"
        f"zoompan=z='min(zoom+0.0008,1.12)':d={frames}:s={w}x{h}:fps=30:"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)',"
        f"drawtext=fontfile={font}:textfile={title_tf}:fontcolor=white:fontsize={profile.title_size}:"
        f"box=1:boxcolor=black@0.45:boxborderw=24:line_spacing=10:x=(w-text_w)/2:y={ty},"
        f"drawtext=fontfile={font}:textfile={body_tf}:fontcolor=0xE9F0FF:fontsize={profile.body_size}:"
        f"line_spacing=10:x=(w-text_w)/2:y={by},"
        f"fade=t=in:st=0:d={fade:.2f},fade=t=out:st={fo:.2f}:d={fade:.2f},format=yuv420p"
    )
    out = f"scene_{profile.key}_{idx}.mp4"
    cmd = [FFMPEG, "-y", "-loop", "1", "-i", os.path.basename(asset.path), "-t", f"{duration:.3f}",
           "-r", "30", "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", out]
    cp = _run(cmd, workdir)
    if cp.returncode != 0 or not os.path.exists(os.path.join(workdir, out)):
        raise RuntimeError(f"scene {idx} ({profile.key}) failed: {cp.stderr.strip()[-400:]}")
    return out


def assemble(clips: List[str], workdir: str, profile) -> str:
    """Concatenate scene clips (exact timeline). Re-encode to guarantee uniform stream for concat."""
    listf = f"concat_{profile.key}.txt"
    with open(os.path.join(workdir, listf), "w", encoding="utf-8") as f:
        for c in clips:
            f.write(f"file '{c}'\n")
    out = f"silent_{profile.key}.mp4"
    cp = _run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", listf, "-c", "copy", out], workdir)
    if cp.returncode != 0:
        # fallback: re-encode concat
        cp = _run([FFMPEG, "-y", "-f", "concat", "-safe", "0", "-i", listf,
                   "-c:v", "libx264", "-pix_fmt", "yuv420p", out], workdir)
    if cp.returncode != 0 or not os.path.exists(os.path.join(workdir, out)):
        raise RuntimeError(f"assemble {profile.key} failed: {cp.stderr.strip()[-400:]}")
    return out


def burn_and_mux(silent: str, srt: str, wav: str, profile, workdir: str, out_name: str) -> str:
    """Burn Vietnamese subtitles (libass) then mux the voice track → final H.264/AAC MP4."""
    style = SUB.force_style(profile)
    subbed = f"subbed_{profile.key}.mp4"
    cp = _run([FFMPEG, "-y", "-i", silent, "-vf",
               f"subtitles={os.path.basename(srt)}:force_style='{style}'",
               "-c:v", "libx264", "-pix_fmt", "yuv420p", subbed], workdir)
    if cp.returncode != 0 or not os.path.exists(os.path.join(workdir, subbed)):
        raise RuntimeError(f"subtitle burn {profile.key} failed: {cp.stderr.strip()[-400:]}")
    cp = _run([FFMPEG, "-y", "-i", subbed, "-i", os.path.basename(wav),
               "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-shortest", out_name], workdir)
    if cp.returncode != 0 or not os.path.exists(os.path.join(workdir, out_name)):
        raise RuntimeError(f"mux {profile.key} failed: {cp.stderr.strip()[-400:]}")
    return os.path.join(workdir, out_name)


def thumbnail(profile, title: str, asset, workdir: str, out_name: str) -> str:
    """One distinct thumbnail per profile (its own dims + layout)."""
    w, h = profile.dims()
    font = _font(workdir)
    tf = _tf(workdir, f"thumb_{profile.key}.txt", _wrap(title, profile.wrap_chars_title))
    ty = int(h * 0.38)
    vf = (f"scale={w}x{h},"
          f"drawtext=fontfile={font}:textfile={tf}:fontcolor=white:fontsize={int(profile.title_size*1.2)}:"
          f"box=1:boxcolor=black@0.5:boxborderw=28:line_spacing=12:x=(w-text_w)/2:y={ty}")
    cp = _run([FFMPEG, "-y", "-i", os.path.basename(asset.path), "-frames:v", "1", "-vf", vf, out_name],
              workdir)
    if cp.returncode != 0 or not os.path.exists(os.path.join(workdir, out_name)):
        raise RuntimeError(f"thumbnail {profile.key} failed: {cp.stderr.strip()[-300:]}")
    return os.path.join(workdir, out_name)


@dataclass
class FormatResult:
    profile_key: str
    mp4: str
    thumbnail: str
    srt: str
    width: int
    height: int
    scenes: int
    durations: List[float] = field(default_factory=list)


def split_durations(scenes, total: float, min_each: float = 2.2) -> List[float]:
    """Proportional to narration length so subtitles roughly align with the continuous voice track."""
    weights = [max(1, len(s.voice)) for s in scenes]
    sw = sum(weights)
    raw = [max(min_each, total * (wt / sw)) for wt in weights]
    return raw


def render_format(profile, scenes, assets, wav: str, workdir: str, out_name: str,
                  thumb_name: str) -> FormatResult:
    w, h = profile.dims()
    total = max(E.duration_seconds(wav), min(60.0, 2.2 * len(scenes)))
    durations = split_durations(scenes, total)
    clips = [scene_clip(profile, assets[i], scenes[i], durations[i], workdir, i)
             for i in range(len(scenes))]
    silent = assemble(clips, workdir, profile)
    srt = f"subs_{profile.key}.srt"
    SUB.build_srt([s.voice for s in scenes], durations, os.path.join(workdir, srt))
    mp4 = burn_and_mux(silent, srt, wav, profile, workdir, out_name)
    thumb = thumbnail(profile, scenes[2].title if len(scenes) > 2 else scenes[0].title,
                      assets[0], workdir, thumb_name)
    return FormatResult(profile_key=profile.key, mp4=mp4, thumbnail=thumb,
                        srt=os.path.join(workdir, srt), width=w, height=h,
                        scenes=len(scenes), durations=durations)
