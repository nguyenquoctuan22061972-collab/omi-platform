"""QA — lớp narration (không gọi mạng/ffmpeg; chỉ chọn provider + guard)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))
from libs.video import narration as N  # noqa: E402
from libs.video import (narration_from_env, narration_for_language,  # noqa: E402
                        SilentNarration, FileNarration,
                        ElevenLabsNarration, FPTNarration, VBeeNarration,
                        NarrationSpec)

_EL = {"ELEVENLABS_API_KEY": "k", "ELEVEN_VOICE_ID": "v"}
_FPT = {"FPT_API_KEY": "fk"}
_VBEE = {"VBEE_TOKEN": "vt", "VBEE_APP_ID": "app1"}


class TestProviderSelection(unittest.TestCase):
    def test_default_is_silent(self):
        p = narration_from_env({})
        self.assertIsInstance(p, SilentNarration)
        self.assertIsNone(p.synthesize(NarrationSpec("x"), "/tmp/none.wav"))

    def test_file_provider_chosen(self):
        p = narration_from_env({"NARRATION_FILE": "/tmp/a.wav"})
        self.assertIsInstance(p, FileNarration)

    def test_elevenlabs_chosen_when_keys_present(self):
        p = narration_from_env({"ELEVENLABS_API_KEY": "k", "ELEVEN_VOICE_ID": "v"})
        self.assertIsInstance(p, ElevenLabsNarration)

    def test_elevenlabs_requires_both(self):
        # chỉ có key, thiếu voice → về silent
        self.assertIsInstance(narration_from_env({"ELEVENLABS_API_KEY": "k"}),
                              SilentNarration)
        with self.assertRaises(ValueError):
            ElevenLabsNarration("", "")

    def test_file_missing_raises(self):
        p = FileNarration("/no/such/file.wav")
        with self.assertRaises(FileNotFoundError):
            p.synthesize(NarrationSpec("hi"), "/tmp/out.wav")

    def test_fpt_chosen_when_key_present(self):
        p = narration_from_env(_FPT)
        self.assertIsInstance(p, FPTNarration)

    def test_names(self):
        self.assertEqual(SilentNarration().name, "silent")
        self.assertEqual(FileNarration("x").name, "file")
        self.assertEqual(ElevenLabsNarration("k", "v").name, "elevenlabs")
        self.assertEqual(FPTNarration("fk").name, "fpt")

    def test_fpt_requires_key(self):
        with self.assertRaises(ValueError):
            FPTNarration("")

    def test_fpt_defaults_ai_factory(self):
        p = narration_from_env({"FPT_API_KEY": "sk-x"})
        self.assertEqual(p.base_url, "https://mkp-api.fptcloud.com/v1")
        self.assertEqual(p.model, "FPT.TTS-pro")
        self.assertEqual(p._speed(), 1.0)       # speed 0/legacy → 1.0 chuẩn OpenAI

    def test_fpt_base_and_model_override(self):
        p = narration_from_env({"FPT_API_KEY": "sk-x",
                                "FPT_BASE_URL": "https://token-api.fpt.ai/v1",
                                "FPT_TTS_MODEL": "FPT.TTS-ultra"})
        self.assertEqual(p.base_url, "https://token-api.fpt.ai/v1")
        self.assertEqual(p.model, "FPT.TTS-ultra")

    def test_vbee_chosen_when_creds_present(self):
        p = narration_from_env(_VBEE)
        self.assertIsInstance(p, VBeeNarration)
        self.assertEqual(p.app_id, "app1")

    def test_vbee_requires_token_and_app(self):
        with self.assertRaises(ValueError):
            VBeeNarration("t", "")
        with self.assertRaises(ValueError):
            VBeeNarration("", "a")
        self.assertEqual(VBeeNarration("t", "a").name, "vbee")


class TestLanguageRouter(unittest.TestCase):
    """vi → VBee → FPT → ElevenLabs; en → ElevenLabs."""

    def test_vietnamese_prefers_vbee(self):
        p = narration_for_language("vi", {**_EL, **_FPT, **_VBEE})
        self.assertIsInstance(p, VBeeNarration)

    def test_vietnamese_fpt_when_no_vbee(self):
        p = narration_for_language("vi", {**_EL, **_FPT})
        self.assertIsInstance(p, FPTNarration)

    def test_vn_provider_override_forces_fpt(self):
        p = narration_for_language("vi", {**_FPT, **_VBEE, "VN_TTS_PROVIDER": "fpt"})
        self.assertIsInstance(p, FPTNarration)

    def test_english_routes_to_elevenlabs(self):
        p = narration_for_language("en", {**_EL, **_FPT, **_VBEE})
        self.assertIsInstance(p, ElevenLabsNarration)

    def test_vi_falls_back_to_elevenlabs_when_no_vn_provider(self):
        self.assertIsInstance(narration_for_language("vi", _EL), ElevenLabsNarration)

    def test_no_keys_is_silent(self):
        self.assertIsInstance(narration_for_language("vi", {}), SilentNarration)
        self.assertIsInstance(narration_for_language("en", {}), SilentNarration)

    def test_narration_file_overrides_language(self):
        p = narration_for_language("en", {"NARRATION_FILE": "/tmp/a.wav", **_VBEE})
        self.assertIsInstance(p, FileNarration)

    def test_region_codes_accepted(self):
        self.assertIsInstance(narration_for_language("vi-VN", _VBEE), VBeeNarration)
        self.assertIsInstance(narration_for_language("en-US", _EL), ElevenLabsNarration)


if __name__ == "__main__":
    unittest.main()
