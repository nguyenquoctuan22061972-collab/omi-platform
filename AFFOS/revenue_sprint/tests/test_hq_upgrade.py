"""MP4 Quality Upgrade P1 tests: profiles, assets fallback, subtitles diacritics, voice, dual-format."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)

from AFFOS.revenue_sprint.content import (profiles as PR, assets as A, subtitles as SUB,
                                          script7 as SC, tts as T, engine as E)

_HAVE = bool(E.FFMPEG and E.FFPROBE)


class TestProfiles(unittest.TestCase):
    def test_two_distinct_profiles(self):
        v, h = PR.VERTICAL_9_16, PR.HORIZONTAL_16_9
        self.assertEqual(v.dims(), (1080, 1920))
        self.assertEqual(h.dims(), (1920, 1080))
        # layout is per-ratio, not a shared resize: positions/sizes differ
        self.assertNotEqual((v.title_size, v.title_y, v.wrap_chars_body),
                            (h.title_size, h.title_y, h.wrap_chars_body))


class TestScript7(unittest.TestCase):
    def test_structure_and_no_fabrication(self):
        s = SC.build("Topic", product={"title": "P"}, facts=[])  # no facts, no price
        parts = [sc.part for sc in s.scenes]
        self.assertIn("HOOK", parts); self.assertIn("CTA", parts); self.assertIn("PRODUCT", parts)
        # no facts → no BENEFITS/EVIDENCE invented; no price → no OFFER invented
        self.assertNotIn("BENEFITS", parts)
        self.assertNotIn("OFFER", parts)

    def test_offer_only_with_price(self):
        s = SC.build("T", product={"title": "P", "price": 100000}, facts=["a", "b"])
        parts = [sc.part for sc in s.scenes]
        self.assertIn("BENEFITS", parts); self.assertIn("EVIDENCE", parts); self.assertIn("OFFER", parts)


class TestSubtitles(unittest.TestCase):
    def test_diacritics_preserved_and_monotonic(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.srt")
            spans = SUB.build_srt(["Nếu bạn cần", "Sạch 99% tạp chất"], [3.0, 2.5], p)
            txt = open(p, encoding="utf-8").read()
            self.assertIn("Sạch 99% tạp chất", txt)       # diacritics kept
            self.assertLess(spans[0][1], spans[1][1])       # monotonic
            self.assertAlmostEqual(spans[0][1], 3.0, places=2)


class TestTTSAdapter(unittest.TestCase):
    def test_romanize_strips_diacritics(self):
        self.assertEqual(T.romanize("Sạch nước đá Đỏ"), "Sach nuoc da Do")

    @unittest.skipUnless(sys.platform == "win32", "SAPI only on Windows")
    def test_voice_inventory_and_honesty(self):
        voices = T.list_voices()
        self.assertTrue(voices)                              # at least one SAPI voice
        sel = T.TTSAdapter().select_voice()
        self.assertIn("vietnamese_available", sel)
        self.assertEqual(sel["vietnamese_available"], T.vietnamese_available())


@unittest.skipUnless(_HAVE, "ffmpeg/ffprobe required")
class TestAssetsAndRender(unittest.TestCase):
    def test_ai_detection_and_placeholder_label(self):
        det = A.detect_local_ai_image_model()
        self.assertIn("available", det)
        with tempfile.TemporaryDirectory() as d:
            prov = A.get_provider()
            a = prov.generate(0, "product", "P", 640, 360, d)
            self.assertTrue(os.path.exists(a.path))
            self.assertEqual(a.label, "GENERATED_PLACEHOLDER")   # never claimed as real/AI photo
            self.assertEqual(a.source, "GENERATED_PLACEHOLDER")

    def test_dual_format_produces_two_videos(self):
        from AFFOS.revenue_sprint.content import produce_hq as H
        with tempfile.TemporaryDirectory() as d:
            m = H.produce_hq("San pham mau", product={"title": "San pham mau"}, facts=[], outdir=d)
            self.assertIn("VERTICAL_9_16", m["formats"])
            self.assertIn("HORIZONTAL_16_9", m["formats"])
            v = m["formats"]["VERTICAL_9_16"]; h = m["formats"]["HORIZONTAL_16_9"]
            self.assertEqual((v["mp4"]["width"], v["mp4"]["height"]), (1080, 1920))
            self.assertEqual((h["mp4"]["width"], h["mp4"]["height"]), (1920, 1080))
            self.assertTrue(v["qa"]["all_technical_checks_pass"])
            self.assertTrue(h["qa"]["all_technical_checks_pass"])
            self.assertNotEqual(v["mp4"]["sha256"], h["mp4"]["sha256"])   # not a renamed copy
            self.assertEqual(m["cost_usd"], 0.0)
            # two distinct thumbnails
            self.assertNotEqual(v["thumbnail"]["sha256"], h["thumbnail"]["sha256"])


if __name__ == "__main__":
    unittest.main()
