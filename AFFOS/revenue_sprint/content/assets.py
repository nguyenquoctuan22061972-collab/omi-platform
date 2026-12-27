"""Visual Asset Engine — per-scene illustration assets via a SWAPPABLE provider.

Order of preference (CTO rule):
  1. Detect a LOCAL AI image model (no download). If present, a future adapter uses it.
  2. If none, DO NOT pretend a gradient/vector is an AI image. Generate a local illustrative asset
     with ffmpeg and mark it source="GENERATED_PLACEHOLDER".
  3. The AssetProvider interface lets a real AI image provider or real product photo drop in later
     WITHOUT rewriting the pipeline.

No online API, no model download, no pip, no cost. Each asset carries metadata + provenance.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from typing import Dict, List, Optional

FFMPEG = shutil.which("ffmpeg")
_WIN_FONTS = [r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf"]

# role → background gradient colors (consistent palette)
_ROLE_COLORS = {
    "attention": ("0x12263a", "0x24507a"),
    "problem":   ("0x3a1220", "0x7a2440"),
    "product":   ("0x10263b", "0x204060"),
    "benefit":   ("0x0f2e24", "0x1f6f52"),
    "evidence":  ("0x241a0f", "0x6f531f"),
    "offer":     ("0x2a1440", "0x5a2a9a"),
    "cta":       ("0x10263b", "0x3b5bff"),
    "default":   ("0x10263b", "0x204060"),
}


def detect_local_ai_image_model() -> Dict:
    """Detect a local AI image model WITHOUT downloading anything. Returns availability + markers."""
    markers = {
        "diffusers": importlib.util.find_spec("diffusers") is not None,
        "torch": importlib.util.find_spec("torch") is not None,
        "comfyui_dir": any(os.path.isdir(os.path.expanduser(p)) for p in
                           ("~/ComfyUI", "~/stable-diffusion", "~/automatic1111")),
        "ollama": shutil.which("ollama") is not None,
    }
    available = markers["diffusers"] and markers["torch"]
    return {"available": available, "markers": markers,
            "note": "no local AI image model found — using GENERATED_PLACEHOLDER"
                    if not available else "local AI image stack detected"}


def _font(workdir: str) -> str:
    src = next((f for f in _WIN_FONTS if os.path.exists(f)), None)
    if not src:
        raise RuntimeError("no Windows TTF font found")
    dst = os.path.join(workdir, "font.ttf")
    if not os.path.exists(dst):
        shutil.copyfile(src, dst)
    return "font.ttf"


@dataclass
class Asset:
    scene_index: int
    path: str
    width: int
    height: int
    role: str
    description: str          # what the illustration depicts
    position: str             # where it is shown (full-bleed background)
    source: str               # GENERATED_PLACEHOLDER | AI_IMAGE | PRODUCT_PHOTO
    provider: str
    label: str = "GENERATED_PLACEHOLDER"
    meta: Dict = field(default_factory=dict)


class AssetProvider:
    """Interface. generate(scene_index, role, label_text, w, h, outdir) -> Asset."""
    name = "base"
    source = "GENERATED_PLACEHOLDER"

    def available(self) -> bool:
        raise NotImplementedError

    def generate(self, scene_index: int, role: str, label_text: str, w: int, h: int,
                 outdir: str) -> Asset:
        raise NotImplementedError


class PlaceholderAssetProvider(AssetProvider):
    """ffmpeg-generated gradient card + role accent + scene label. Clearly GENERATED_PLACEHOLDER.

    NOT a product photo and NOT an AI image — never presented as either. A real provider implementing
    the same interface can replace it without touching composition/produce.
    """
    name = "ffmpeg_placeholder"
    source = "GENERATED_PLACEHOLDER"

    def available(self) -> bool:
        return bool(FFMPEG)

    def generate(self, scene_index: int, role: str, label_text: str, w: int, h: int,
                 outdir: str) -> Asset:
        if not FFMPEG:
            raise RuntimeError("ffmpeg required for placeholder assets")
        os.makedirs(outdir, exist_ok=True)
        font = _font(outdir)
        c0, c1 = _ROLE_COLORS.get(role, _ROLE_COLORS["default"])
        lbl = f"label_{scene_index}.txt"
        with open(os.path.join(outdir, lbl), "w", encoding="utf-8") as f:
            f.write(f"[{role.upper()}]")
        out = f"asset_{scene_index}.png"
        # gradient background + a translucent accent bar + a small role watermark (not the product).
        vf = (f"drawbox=x=0:y={int(h*0.80)}:w={w}:h={int(h*0.012)}:color=white@0.5:t=fill,"
              f"drawtext=fontfile={font}:textfile={lbl}:fontcolor=white@0.55:fontsize={max(22,h//40)}:"
              f"x={int(w*0.06)}:y={int(h*0.06)}")
        cmd = [FFMPEG, "-y", "-f", "lavfi",
               "-i", f"gradients=s={w}x{h}:c0={c0}:c1={c1}:x0=0:y0=0:x1={w}:y1={h}:d=1",
               "-frames:v", "1", "-vf", vf, out]
        cp = subprocess.run(cmd, cwd=outdir, capture_output=True, text=True)
        p = os.path.join(outdir, out)
        if cp.returncode != 0 or not os.path.exists(p):
            raise RuntimeError(f"placeholder asset {scene_index} failed: {cp.stderr.strip()[-300:]}")
        return Asset(scene_index=scene_index, path=p, width=w, height=h, role=role,
                     description=f"Placeholder illustration for scene '{role}': {label_text}",
                     position="full-bleed background", source=self.source, provider=self.name,
                     label="GENERATED_PLACEHOLDER",
                     meta={"colors": [c0, c1], "note": "NOT a product photo / NOT an AI image"})


def get_provider() -> AssetProvider:
    """Choose the best available provider. AI model detection first; else placeholder."""
    if detect_local_ai_image_model()["available"]:
        # A real local-AI provider would be returned here in a later sprint (same interface).
        return PlaceholderAssetProvider()   # not implemented yet → honest placeholder
    return PlaceholderAssetProvider()


def build_assets(scenes: List, w: int, h: int, outdir: str,
                 provider: Optional[AssetProvider] = None) -> List[Asset]:
    prov = provider or get_provider()
    assets = []
    for i, s in enumerate(scenes):
        role = getattr(s, "asset_role", "default")
        label = getattr(s, "title", role)
        assets.append(prov.generate(i, role, label, w, h, outdir))
    return assets
