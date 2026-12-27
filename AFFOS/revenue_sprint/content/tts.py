"""TTS adapter (offline). Swappable backend so a real Vietnamese voice can replace SAPI later.

Backends:
  * SapiTTS  — Windows System.Speech (offline, free). Inventory shows only en-US voices on this
    machine (David/Zira); there is NO Vietnamese SAPI voice, so narration is read by an English
    MALE voice (David) over ROMANIZED text for intelligibility. This is reported honestly — the
    on-screen text and subtitles keep full Vietnamese diacritics.
No network, no model download, no pip. If no SAPI voice exists, raise (never fake a voice).
"""
from __future__ import annotations

import os
import subprocess
import unicodedata
from dataclasses import dataclass
from typing import Dict, List, Optional

_PS_INVENTORY = (
    "Add-Type -AssemblyName System.Speech;"
    "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
    "$s.GetInstalledVoices()|%{ $v=$_.VoiceInfo; '{0}|{1}|{2}' -f $v.Name,$v.Gender,$v.Culture }"
)

_PS_SPEAK = r"""
param([string]$TextFile,[string]$OutWav,[string]$VoiceName,[int]$Rate,[int]$Volume)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try { if ($VoiceName) { $s.SelectVoice($VoiceName) } } catch {}
$s.Rate = $Rate; $s.Volume = $Volume
$s.SetOutputToWaveFile($OutWav)
$t = [System.IO.File]::ReadAllText($TextFile,[System.Text.Encoding]::UTF8)
$s.Speak($t); $s.Dispose()
"""

_DIA = {"đ": "d", "Đ": "D"}


def romanize(text: str) -> str:
    """Strip Vietnamese diacritics for an English TTS voice (intelligibility only; display keeps dấu)."""
    out = []
    for ch in text:
        if ch in _DIA:
            out.append(_DIA[ch]); continue
        d = unicodedata.normalize("NFD", ch)
        out.append("".join(c for c in d if unicodedata.category(c) != "Mn"))
    return unicodedata.normalize("NFC", "".join(out))


def list_voices() -> List[Dict]:
    cp = subprocess.run(["powershell", "-NoProfile", "-Command", _PS_INVENTORY],
                        capture_output=True, text=True)
    voices = []
    for line in (cp.stdout or "").splitlines():
        parts = [p.strip() for p in line.strip().split("|")]
        if len(parts) == 3 and parts[0]:
            voices.append({"name": parts[0], "gender": parts[1], "culture": parts[2]})
    return voices


def vietnamese_available() -> bool:
    return any(v["culture"].lower().startswith("vi") for v in list_voices())


@dataclass
class TTSAdapter:
    backend: str = "sapi"
    prefer_gender: str = "Male"
    prefer_culture: str = "vi"

    def select_voice(self) -> Dict:
        voices = list_voices()
        if not voices:
            raise RuntimeError("No SAPI voice installed — cannot synthesize (offline, no fallback faked).")
        vi = [v for v in voices if v["culture"].lower().startswith("vi")]
        pool = vi or voices
        male = [v for v in pool if v["gender"].lower() == self.prefer_gender.lower()]
        chosen = (male or pool)[0]
        return {"chosen": chosen, "vietnamese_available": bool(vi),
                "all_voices": voices,
                "note": ("Vietnamese SAPI voice present" if vi else
                         "NO Vietnamese SAPI voice — using English voice over romanized text (honest)")}

    def synth(self, text: str, out_wav: str, rate: int = 0, volume: int = 100) -> Dict:
        sel = self.select_voice()
        voice = sel["chosen"]["name"]
        speak_text = text if sel["vietnamese_available"] else romanize(text)
        work = os.path.dirname(os.path.abspath(out_wav)) or "."
        os.makedirs(work, exist_ok=True)
        txt = os.path.join(work, "_tts_in.txt"); ps1 = os.path.join(work, "_tts.ps1")
        with open(txt, "w", encoding="utf-8") as f:
            f.write(speak_text)
        with open(ps1, "w", encoding="utf-8") as f:
            f.write(_PS_SPEAK)
        cp = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1,
                             "-TextFile", txt, "-OutWav", os.path.abspath(out_wav),
                             "-VoiceName", voice, "-Rate", str(rate), "-Volume", str(volume)],
                            capture_output=True, text=True)
        if cp.returncode != 0 or not os.path.exists(out_wav):
            raise RuntimeError(f"SAPI synth failed: {cp.stderr.strip()[:300]}")
        return {"wav": out_wav, "voice": voice, "voice_meta": sel["chosen"],
                "vietnamese_available": sel["vietnamese_available"],
                "spoke_romanized": not sel["vietnamese_available"], "rate": rate, "volume": volume,
                "backend": self.backend, "note": sel["note"]}
