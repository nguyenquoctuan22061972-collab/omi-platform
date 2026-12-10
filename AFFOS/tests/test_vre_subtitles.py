"""QA — AFFOS-VRE-001 Vietnamese subtitle contract + quality harness. Offline.

Proves the honesty rule: subtitle accuracy is NEVER asserted from configuration (status UNVERIFIED), and
assess_quality returns MEASURED evidence ONLY when real samples are supplied (never fabricates a number).
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre.contracts import SubtitleSpec  # noqa: E402
from vre.subtitles import SubtitleSample, assess_quality, build_subtitle_request  # noqa: E402


class TestSubtitles(unittest.TestCase):
    def test_build_request_is_unverified_for_vietnamese(self):
        req = build_subtitle_request(SubtitleSpec(enabled=True, language="vi-VN"))
        self.assertTrue(req["enabled"])
        self.assertTrue(req["supported"])
        self.assertEqual(req["accuracy_status"], "UNVERIFIED")

    def test_assess_quality_unverified_without_samples(self):
        v = assess_quality(None)
        self.assertEqual(v["status"], "UNVERIFIED")
        self.assertFalse(v["measured"])
        self.assertNotIn("exact_match_rate", v)      # no accuracy number invented

    def test_assess_quality_measured_with_samples(self):
        samples = [
            SubtitleSample("xin chào", "xin chào", [0.1, -0.2]),
            SubtitleSample("cảm ơn", "cám ơn", [0.5]),
        ]
        v = assess_quality(samples)
        self.assertEqual(v["status"], "MEASURED")
        self.assertTrue(v["measured"])
        self.assertEqual(v["samples"], 2)
        self.assertEqual(v["exact_match_rate"], 0.5)
        self.assertEqual(v["worst_timing_offset_s"], 0.5)


if __name__ == "__main__":
    unittest.main()
