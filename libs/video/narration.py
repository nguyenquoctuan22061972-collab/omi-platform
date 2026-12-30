"""Lồng tiếng (voiceover) — lớp provider cắm được, để pipeline không phụ thuộc 1 nhà TTS.

Mặc định `SilentNarration` (không voice) để pipeline chạy offline/CI an toàn. Khi có file
narration sẵn → `FileNarration`. Khi có ELEVENLABS_API_KEY + voice → `ElevenLabsNarration`
gọi REST thật. Renderer nhận wav narration và trộn (có ducking) dưới nhạc nền.

Không nhà TTS nào được gọi khi chỉ import module; mọi call mạng là lazy và chỉ chạy khi
provider được chọn tường minh.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from typing import Optional


@dataclass
class NarrationSpec:
    text: str
    lang: str = "vi"
    voice_hint: str = "warm, calm"


@dataclass
class NarrationResult:
    path: str
    duration: float
    provider: str
    chars: int


def _ffmpeg(args) -> None:
    proc = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg (narration) lỗi:\n" + proc.stderr[-1200:])


def probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True,
    )
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def to_wav(src: str, dest_wav: str, sr: int = 44100) -> str:
    """Chuẩn hoá audio bất kỳ → wav stereo 44.1k để trộn ổn định."""
    _ffmpeg(["-i", src, "-ac", "2", "-ar", str(sr), dest_wav])
    return dest_wav


class NarrationProvider:
    name = "base"

    def synthesize(self, spec: NarrationSpec, out_wav: str) -> Optional[NarrationResult]:
        raise NotImplementedError


class SilentNarration(NarrationProvider):
    """Không lồng tiếng — trả None (pipeline dùng nhạc nền như cũ)."""

    name = "silent"

    def synthesize(self, spec, out_wav):
        return None


class FileNarration(NarrationProvider):
    """Dùng file narration có sẵn (wav/mp3/m4a...). Chuẩn hoá về wav."""

    name = "file"

    def __init__(self, src_path: str):
        self.src_path = src_path

    def synthesize(self, spec, out_wav):
        if not os.path.exists(self.src_path):
            raise FileNotFoundError(f"không thấy file narration: {self.src_path}")
        to_wav(self.src_path, out_wav)
        return NarrationResult(out_wav, probe_duration(out_wav), self.name,
                               len(spec.text or ""))


class ElevenLabsNarration(NarrationProvider):
    """Gọi ElevenLabs TTS REST thật. Chỉ dùng khi có api_key + voice_id.

    Tốn credit của người dùng → chỉ khởi tạo khi được chọn tường minh (vd from_env).
    """

    name = "elevenlabs"
    HOST = "api.elevenlabs.io"

    def __init__(self, api_key: str, voice_id: str,
                 model_id: str = "eleven_multilingual_v2"):
        if not api_key or not voice_id:
            raise ValueError("ElevenLabsNarration cần api_key và voice_id")
        self.api_key = api_key
        self.voice_id = voice_id
        self.model_id = model_id

    def synthesize(self, spec, out_wav):
        import json
        import ssl
        import urllib.request

        url = f"https://{self.HOST}/v1/text-to-speech/{self.voice_id}"
        payload = json.dumps({
            "text": spec.text,
            "model_id": self.model_id,
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
        }).encode("utf-8")
        req = urllib.request.Request(url, data=payload, method="POST")
        req.add_header("xi-api-key", self.api_key)
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "audio/mpeg")

        ctx = ssl.create_default_context()
        ca = os.environ.get("CCR_CA_BUNDLE") or "/root/.ccr/ca-bundle.crt"
        if os.path.exists(ca):
            try:
                ctx.load_verify_locations(ca)
            except Exception:
                pass
        mp3 = out_wav + ".mp3"
        with urllib.request.urlopen(req, timeout=120, context=ctx) as resp:
            data = resp.read()
        if len(data) < 256:
            raise RuntimeError(f"ElevenLabs trả body quá nhỏ ({len(data)}B)")
        with open(mp3, "wb") as f:
            f.write(data)
        to_wav(mp3, out_wav)
        try:
            os.remove(mp3)
        except OSError:
            pass
        return NarrationResult(out_wav, probe_duration(out_wav), self.name,
                               len(spec.text or ""))


class FPTNarration(NarrationProvider):
    """Gọi TTS tiếng Việt của FPT AI Factory — OpenAI-compatible.

    POST {base_url}/audio/speech, auth `Authorization: Bearer <sk-...>`, body kiểu OpenAI
    ({model, input, voice, response_format, speed}); trả thẳng bytes audio (mp3). Model
    `FPT.TTS-pro`/`FPT.TTS-ultra`. Nếu endpoint trả JSON có 'async' (kiểu TTS v5 cũ) thì tự
    poll link đó. Lazy: không gọi mạng khi import. Chỉ dùng khi có api_key (tốn credit FPT).

    Lưu ý: endpoint consumer cũ api.fpt.ai/hmi/tts/v5 (header api-key) đã ngừng phục vụ cá
    nhân → dùng AI Factory (base_url mkp-api.fptcloud.com/v1 hoặc token-api.fpt.ai/v1).
    """

    name = "fpt"

    def __init__(self, api_key: str, voice: str = "banmai", speed: str = "1.0",
                 base_url: str = "https://mkp-api.fptcloud.com/v1",
                 model: str = "FPT.TTS-pro", audio_format: str = "mp3"):
        if not api_key:
            raise ValueError("FPTNarration cần api_key")
        self.api_key = api_key
        self.voice = voice
        self.speed = str(speed)
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.fmt = audio_format

    def _ctx(self):
        import ssl
        ctx = ssl.create_default_context()
        ca = os.environ.get("CCR_CA_BUNDLE") or "/root/.ccr/ca-bundle.crt"
        if os.path.exists(ca):
            try:
                ctx.load_verify_locations(ca)
            except Exception:
                pass
        return ctx

    def _speed(self) -> float:
        try:
            s = float(self.speed)
        except (TypeError, ValueError):
            return 1.0
        # 0 là mặc định kiểu v5 cũ → chuẩn OpenAI dùng 1.0
        return 1.0 if s == 0 else s

    def synthesize(self, spec, out_wav):
        import json
        import time
        import urllib.request

        ctx = self._ctx()
        body = json.dumps({
            "model": self.model,
            "input": spec.text or "",
            "voice": self.voice,
            "response_format": self.fmt,
            "speed": self._speed(),
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/audio/speech", data=body, method="POST")
        req.add_header("Authorization", f"Bearer {self.api_key}")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=120, context=ctx) as resp:
            data = resp.read()

        audio = data
        # một số triển khai trả JSON {async: url} (kiểu v5) → poll lấy file
        if data[:1] == b"{":
            info = json.loads(data.decode("utf-8", "replace"))
            audio_url = info.get("async")
            if not audio_url:
                raise RuntimeError(f"FPT TTS trả JSON không có audio: {info}")
            last = None
            for attempt in range(15):
                time.sleep(1.5 if attempt == 0 else 2.0)
                try:
                    with urllib.request.urlopen(
                        urllib.request.Request(audio_url), timeout=60, context=ctx
                    ) as r2:
                        got = r2.read()
                    if len(got) > 2048 and got[:1] != b"{":
                        audio = got
                        break
                except Exception as e:  # pragma: no cover - phụ thuộc mạng
                    last = e
            else:
                raise RuntimeError(f"FPT audio chưa sẵn sàng sau khi poll: {last}")

        if len(audio) < 2048:
            raise RuntimeError(f"FPT audio quá nhỏ ({len(audio)}B)")
        raw = out_wav + "." + (self.fmt or "mp3")
        with open(raw, "wb") as f:
            f.write(audio)
        to_wav(raw, out_wav)
        try:
            os.remove(raw)
        except OSError:
            pass
        return NarrationResult(out_wav, probe_duration(out_wav), self.name,
                               len(spec.text or ""))


class VBeeNarration(NarrationProvider):
    """Gọi TTS tiếng Việt của VBee AIVoice (studio.vbee.vn).

    POST {base}/tts (Bearer token + app_id trong body) → request_id; poll GET {base}/tts/
    {request_id} tới khi có audio_link → tải audio. Giọng Việt bản địa, rõ. Lazy; chỉ dùng
    khi có token + app_id (tốn điểm VBee).
    """

    name = "vbee"

    def __init__(self, token: str, app_id: str,
                 voice: str = "hn_female_ngochuyen_full_48k-fhg", speed: str = "1.0",
                 base_url: str = "https://vbee.vn/api/v1", audio_type: str = "mp3"):
        if not token or not app_id:
            raise ValueError("VBeeNarration cần token và app_id")
        self.token = token
        self.app_id = app_id
        self.voice = voice
        self.speed = str(speed)
        self.base_url = base_url.rstrip("/")
        self.audio_type = audio_type

    def _ctx(self):
        import ssl
        ctx = ssl.create_default_context()
        ca = os.environ.get("CCR_CA_BUNDLE") or "/root/.ccr/ca-bundle.crt"
        if os.path.exists(ca):
            try:
                ctx.load_verify_locations(ca)
            except Exception:
                pass
        return ctx

    def _get(self, d, *keys):
        for k in keys:
            if isinstance(d, dict) and d.get(k) not in (None, ""):
                return d[k]
        return None

    def synthesize(self, spec, out_wav):
        import json
        import time
        import urllib.request

        ctx = self._ctx()
        body = json.dumps({
            "app_id": self.app_id,
            "input_text": spec.text or "",
            "voice_code": self.voice,
            "audio_type": self.audio_type,
            "speed_rate": self.speed,
            "response_type": "indirect",
        }).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}/tts", data=body, method="POST")
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
            created = json.loads(resp.read().decode("utf-8"))
        result = created.get("result", created)
        request_id = self._get(result, "request_id", "requestId") or \
            self._get(created, "request_id", "requestId")
        audio_link = self._get(result, "audio_link", "audioLink")
        if not request_id and not audio_link:
            raise RuntimeError(f"VBee không trả request_id: {created}")

        # poll tới khi có audio_link (nếu chưa trả ngay)
        last = None
        for attempt in range(20):
            if audio_link:
                break
            time.sleep(1.5 if attempt == 0 else 2.0)
            try:
                g = urllib.request.Request(f"{self.base_url}/tts/{request_id}")
                g.add_header("Authorization", f"Bearer {self.token}")
                with urllib.request.urlopen(g, timeout=60, context=ctx) as r2:
                    st = json.loads(r2.read().decode("utf-8"))
                res = st.get("result", st)
                status = (self._get(res, "status") or "").upper()
                audio_link = self._get(res, "audio_link", "audioLink")
                if status == "FAILURE":
                    raise RuntimeError(f"VBee xử lý thất bại: {st}")
            except Exception as e:  # pragma: no cover - phụ thuộc mạng
                last = e
        if not audio_link:
            raise RuntimeError(f"VBee chưa có audio_link sau khi poll: {last}")

        raw = out_wav + "." + (self.audio_type or "mp3")
        dl = urllib.request.Request(audio_link)
        with urllib.request.urlopen(dl, timeout=120, context=ctx) as r3:
            audio = r3.read()
        if len(audio) < 2048:
            raise RuntimeError(f"VBee audio quá nhỏ ({len(audio)}B)")
        with open(raw, "wb") as f:
            f.write(audio)
        to_wav(raw, out_wav)
        try:
            os.remove(raw)
        except OSError:
            pass
        return NarrationResult(out_wav, probe_duration(out_wav), self.name,
                               len(spec.text or ""))


def _vbee_from_env(env):
    token = env.get("VBEE_TOKEN") or env.get("VBEE_API_KEY")
    app_id = env.get("VBEE_APP_ID")
    if token and app_id:
        return VBeeNarration(
            token, app_id,
            voice=env.get("VBEE_VOICE", "hn_female_ngochuyen_full_48k-fhg"),
            speed=env.get("VBEE_SPEED", "1.0"),
            base_url=env.get("VBEE_BASE_URL", "https://vbee.vn/api/v1"),
            audio_type=env.get("VBEE_FORMAT", "mp3"),
        )
    return None


def _elevenlabs_from_env(env):
    key = env.get("ELEVENLABS_API_KEY")
    voice = env.get("ELEVEN_VOICE_ID")
    if key and voice:
        return ElevenLabsNarration(
            key, voice, env.get("ELEVEN_MODEL_ID", "eleven_multilingual_v2"))
    return None


def _fpt_from_env(env):
    key = env.get("FPT_API_KEY")
    if key:
        return FPTNarration(
            key,
            voice=env.get("FPT_VOICE", "banmai"),
            speed=env.get("FPT_SPEED", "1.0"),
            base_url=env.get("FPT_BASE_URL", "https://mkp-api.fptcloud.com/v1"),
            model=env.get("FPT_TTS_MODEL", "FPT.TTS-pro"),
            audio_format=env.get("FPT_FORMAT", "mp3"),
        )
    return None


def from_env(env=None) -> NarrationProvider:
    """Chọn provider theo môi trường, không phân biệt ngôn ngữ. Mặc định SilentNarration.

    - NARRATION_FILE=<path>                 → FileNarration
    - ELEVENLABS_API_KEY + ELEVEN_VOICE_ID  → ElevenLabsNarration
    - FPT_API_KEY                           → FPTNarration
    """
    env = env if env is not None else os.environ
    f = env.get("NARRATION_FILE")
    if f:
        return FileNarration(f)
    return (_vbee_from_env(env) or _elevenlabs_from_env(env)
            or _fpt_from_env(env) or SilentNarration())


# Nhà TTS tiếng Việt, theo thứ tự ưu tiên. VBee đứng đầu (anh đã đổi sang VBee).
_VN_BUILDERS = {"vbee": _vbee_from_env, "fpt": _fpt_from_env}


def _vietnamese_provider(env):
    forced = (env.get("VN_TTS_PROVIDER") or "").strip().lower()
    if forced in _VN_BUILDERS:
        return _VN_BUILDERS[forced](env) or SilentNarration()
    return (_vbee_from_env(env) or _fpt_from_env(env)
            or _elevenlabs_from_env(env) or SilentNarration())


def provider_for_language(lang: str, env=None) -> NarrationProvider:
    """Router theo NGÔN NGỮ (yêu cầu CEO): tiếng Việt → VBee/FPT, tiếng Anh → ElevenLabs.

    Tiếng Việt: ưu tiên VBee AIVoice → FPT.AI → ElevenLabs (ép bằng VN_TTS_PROVIDER=vbee|fpt).
    NARRATION_FILE (nếu có) luôn thắng để ép dùng file sẵn. Thiếu key thì tới nhà kế tiếp,
    cuối cùng SilentNarration (pipeline vẫn chạy bằng nhạc nền).
    """
    env = env if env is not None else os.environ
    if env.get("NARRATION_FILE"):
        return FileNarration(env["NARRATION_FILE"])
    l = (lang or "").strip().lower()
    if l.startswith("vi"):
        return _vietnamese_provider(env)
    if l.startswith("en"):
        return _elevenlabs_from_env(env) or _vbee_from_env(env) or SilentNarration()
    return (_elevenlabs_from_env(env) or _vbee_from_env(env)
            or _fpt_from_env(env) or SilentNarration())
