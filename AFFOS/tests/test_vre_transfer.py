"""QA — AFFOS-VRE-001 Stage D: secure artifact transfer (download -> AFFOS storage). Offline, no network.

Proves the copy-to-AFFOS-storage path is inert without a transport, refuses a non-cancellable transport,
applies the resolution-time SSRF guard, bounds size, content-validates the body (video magic), rejects a
path-traversal id, and persists bytes path-safely (in-memory and on-disk). All via fakes; no real fetch.
"""
import os
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre.client import RawHttpResponse  # noqa: E402
from vre.contracts import Artifact  # noqa: E402
from vre.errors import ConfigError, PersistenceError, ProviderDisabledError, ValidationError  # noqa: E402
from vre.storage import ArtifactStore  # noqa: E402
from vre.transfer import download_and_store, download_artifact  # noqa: E402

# 16-byte ISO-BMFF ('....ftyp....') header + payload -> passes the video magic sniff.
_MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
_PUBLIC = {"cdn.example.com": ["93.184.216.34"]}


def _resolver(mapping):
    def _r(host, port, *a, **k):
        if host not in mapping:
            raise OSError("NXDOMAIN")
        return [(2, 1, 6, "", (ip, 0)) for ip in mapping[host]]
    return _r


class _BytesTransport:
    cancellable = True

    def __init__(self, status=200, body=_MP4):
        self.status, self.body = status, body

    def __call__(self, request, cancel):
        return RawHttpResponse(status=self.status, body=self.body)


class _NonCancellable:
    cancellable = False

    def __call__(self, request, cancel):
        return RawHttpResponse(status=200, body=_MP4)


def _art(job_id="re_1"):
    return Artifact(job_id=job_id, url="https://cdn.example.com/re_1.mp4", width=1080, height=1920,
                    duration_s=15.0, bytes=0, is_mock=False)


class TestTransfer(unittest.TestCase):
    def test_inert_without_transport(self):
        with self.assertRaises(ProviderDisabledError):
            download_artifact("https://cdn.example.com/a.mp4", None, resolver=_resolver(_PUBLIC))

    def test_noncancellable_refused(self):
        with self.assertRaises(ConfigError):
            download_artifact("https://cdn.example.com/a.mp4", _NonCancellable(), resolver=_resolver(_PUBLIC))

    def test_ssrf_internal_resolution_refused(self):
        with self.assertRaises(ValidationError):
            download_artifact("https://cdn.example.com/a.mp4", _BytesTransport(),
                              resolver=_resolver({"cdn.example.com": ["10.0.0.5"]}))

    def test_oversize_refused(self):
        with self.assertRaises(ValidationError):
            download_artifact("https://cdn.example.com/a.mp4", _BytesTransport(body=_MP4),
                              resolver=_resolver(_PUBLIC), max_bytes=8)

    def test_non_video_content_refused(self):
        with self.assertRaises(ValidationError):
            download_artifact("https://cdn.example.com/a.mp4",
                              _BytesTransport(body=b"<html>not a video</html>"), resolver=_resolver(_PUBLIC))

    def test_http_error_refused(self):
        with self.assertRaises(Exception):
            download_artifact("https://cdn.example.com/a.mp4", _BytesTransport(status=404),
                              resolver=_resolver(_PUBLIC))

    def test_happy_path_returns_bytes(self):
        data = download_artifact("https://cdn.example.com/a.mp4", _BytesTransport(),
                                 resolver=_resolver(_PUBLIC))
        self.assertEqual(data[:8], b"\x00\x00\x00\x18ftyp"[:8])

    def test_download_and_store_in_memory(self):
        store = ArtifactStore("")           # in-memory
        stored = download_and_store("https://cdn.example.com/a.mp4", _BytesTransport(), store, _art(),
                                    resolver=_resolver(_PUBLIC))
        self.assertTrue(stored.stored_ref.startswith("mem://vre/re_1"))
        self.assertEqual(stored.bytes, len(_MP4))

    def test_download_and_store_on_disk_is_path_safe(self):
        with tempfile.TemporaryDirectory() as d:
            store = ArtifactStore(d)
            stored = download_and_store("https://cdn.example.com/a.mp4", _BytesTransport(), store, _art(),
                                        resolver=_resolver(_PUBLIC))
            self.assertTrue(stored.stored_ref.startswith("file://"))
            path = stored.stored_ref[len("file://"):]
            self.assertEqual(os.path.realpath(os.path.dirname(path)), os.path.realpath(d))
            with open(path, "rb") as fh:
                self.assertEqual(fh.read(), _MP4)


    def test_verified_ip_is_passed_to_transport_and_redirects_disabled(self):
        transport = _BytesTransport()
        download_artifact("https://cdn.example.com/a.mp4", transport, resolver=_resolver(_PUBLIC))
        self.assertEqual(transport.request.pinned_ips, ("93.184.216.34",))
        self.assertFalse(transport.request.allow_redirects)

    def test_redirect_response_is_rejected(self):
        with self.assertRaises(ValidationError):
            download_artifact("https://cdn.example.com/a.mp4", _BytesTransport(status=302),
                              resolver=_resolver(_PUBLIC))

    def test_transport_without_socket_pinning_capability_is_refused(self):
        transport = _BytesTransport()
        transport.supports_pinned_ip = False
        with self.assertRaises(ConfigError):
            download_artifact("https://cdn.example.com/a.mp4", transport, resolver=_resolver(_PUBLIC))

    def test_transport_without_redirect_disable_capability_is_refused(self):
        transport = _BytesTransport()
        transport.redirects_disabled = False
        with self.assertRaises(ConfigError):
            download_artifact("https://cdn.example.com/a.mp4", transport, resolver=_resolver(_PUBLIC))
\n    def test_traversal_id_rejected_by_store(self):
        store = ArtifactStore("")
        with self.assertRaises(PersistenceError):
            download_and_store("https://cdn.example.com/a.mp4", _BytesTransport(), store,
                               _art(job_id="../../escape"), resolver=_resolver(_PUBLIC))


if __name__ == "__main__":
    unittest.main()
