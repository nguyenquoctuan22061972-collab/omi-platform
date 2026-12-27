"""Content engine smoke test (REAL render; skipped if local tools absent). Produces a tiny MP4 + QA."""
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, ROOT)

from AFFOS.revenue_sprint.content import script as S, engine as E, produce as P  # noqa: E402

_TOOLS = E.tools_status()
_HAVE = bool(_TOOLS["ffmpeg"] and _TOOLS["ffprobe"] and _TOOLS["font"])


@unittest.skipUnless(_HAVE, f"local render tools missing: {_TOOLS}")
class TestContentRender(unittest.TestCase):
    def test_script_deterministic(self):
        a = S.build_script("X", facts=["f1", "f2"])
        b = S.build_script("X", facts=["f1", "f2"])
        self.assertEqual(a.segments, b.segments)
        self.assertGreaterEqual(len(a.segments), 3)

    def test_produce_real_mp4_and_qa(self):
        with tempfile.TemporaryDirectory() as d:
            m = P.produce("San pham mau", facts=["mot", "hai", "ba"],
                          product={"title": "San pham mau"}, outdir=d)
            mp4 = os.path.join(d, m["artifacts"]["mp4"]["path"])
            self.assertTrue(os.path.exists(mp4))
            self.assertGreater(os.path.getsize(mp4), 1000)
            self.assertTrue(m["qa_passed"])
            self.assertEqual(m["cost_usd"], 0.0)
            self.assertEqual(m["artifacts"]["mp4"]["video_codec"], "h264")
            self.assertEqual(m["artifacts"]["mp4"]["audio_codec"], "aac")
            self.assertEqual(len(m["artifacts"]["mp4"]["sha256"]), 64)
            # export package completeness
            for f in ("script.txt", "metadata.json", "qa.json", "captions.srt", "manifest.json"):
                self.assertTrue(os.path.exists(os.path.join(d, f)), f)


if __name__ == "__main__":
    unittest.main()
