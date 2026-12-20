"""QA — AFFOS-VRE-001 asset URL SSRF policy (Stage C review finding #4). Offline, no DNS, no network.

Proves internal/private destinations are rejected and public https URLs pass the STATIC gate. This gate
must remain in force until Stage D; the live transport additionally re-checks the resolved address.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre.asset_policy import validate_asset_url  # noqa: E402
from vre.errors import ValidationError  # noqa: E402

BLOCKED = [
    "http://169.254.169.254/latest/meta-data/",   # cloud metadata (link-local)
    "https://localhost/a.png",
    "https://127.0.0.1/a.png",
    "https://10.0.0.5/a.png",
    "https://192.168.1.10/a.png",
    "https://172.16.0.9/a.png",
    "https://[::1]/a.png",                         # IPv6 loopback
    "https://service.internal/a.png",
    "https://db.local/a.png",
    "ftp://example.com/a.png",                     # wrong scheme
    "http://example.com/a.png",                    # http not allowed by default
    "https:///a.png",                              # no host
    "",
]

ALLOWED = [
    "https://cdn.example.com/a.png",
    "https://ok/a.png",
    "https://8.8.8.8/a.png",                       # public IP literal
]


class TestAssetPolicy(unittest.TestCase):
    def test_blocked(self):
        for url in BLOCKED:
            with self.assertRaises(ValidationError, msg=url):
                validate_asset_url(url)

    def test_allowed(self):
        for url in ALLOWED:
            validate_asset_url(url)                 # must not raise

    def test_http_allowed_only_when_opted_in(self):
        with self.assertRaises(ValidationError):
            validate_asset_url("http://example.com/a.png")
        validate_asset_url("http://example.com/a.png", allow_http=True)


if __name__ == "__main__":
    unittest.main()
