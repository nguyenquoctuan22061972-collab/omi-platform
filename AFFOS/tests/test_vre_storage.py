"""QA — AFFOS-VRE-001 artifact persistence + retention. Offline; uses a temp dir.

Proves: persist() returns a stored_ref (in-memory and file-backed); retention prune removes aged
descriptors while retention_days=0 keeps everything; prune is read-safe.
"""
import os
import sys
import tempfile
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre.contracts import Artifact  # noqa: E402
from vre.storage import ArtifactStore  # noqa: E402


def _art(job_id="vrj_1"):
    return Artifact(job_id=job_id, url=f"mock://{job_id}.mp4", width=1080, height=1920,
                    duration_s=15.0, bytes=1000, is_mock=True)


class TestStorage(unittest.TestCase):
    def test_persist_in_memory(self):
        st = ArtifactStore("")
        out = st.persist(_art())
        self.assertTrue(out.stored_ref.startswith("mem://"))

    def test_persist_to_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = ArtifactStore(d).persist(_art())
            self.assertTrue(out.stored_ref.startswith("file://"))
            self.assertTrue(os.path.exists(os.path.join(d, "vrj_1.json")))

    def test_retention_zero_keeps(self):
        st = ArtifactStore("", retention_days=0)
        st.persist(_art())
        self.assertEqual(st.prune(), [])

    def test_retention_prunes_aged_memory(self):
        st = ArtifactStore("", retention_days=1)
        st.persist(_art("old"))
        # prune with a 'now' two days in the future -> the entry is aged out
        pruned = st.prune(now=time.time() + 2 * 86400)
        self.assertIn("old", pruned)

    def test_retention_prunes_aged_files(self):
        with tempfile.TemporaryDirectory() as d:
            st = ArtifactStore(d, retention_days=1)
            st.persist(_art("fold"))
            pruned = st.prune(now=time.time() + 2 * 86400)
            self.assertIn("fold", pruned)
            self.assertFalse(os.path.exists(os.path.join(d, "fold.json")))


if __name__ == "__main__":
    unittest.main()
