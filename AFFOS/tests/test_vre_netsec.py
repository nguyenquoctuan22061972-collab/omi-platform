"""QA — AFFOS-VRE-001 Stage D: resolution-time SSRF guard (netsec). Pure, injected resolver, no real DNS.

Proves that before a live fetch the transport rejects hosts that RESOLVE to internal addresses (which the
static asset_policy cannot catch), defeats DNS-rebinding (a public-looking name resolving to a private IP
is refused), fails closed on DNS error, and revalidates redirect targets.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre.errors import ValidationError  # noqa: E402
from vre.netsec import assert_fetchable, assert_redirect_allowed, resolve_public_ips  # noqa: E402


def _resolver(mapping):
    """Return a fake getaddrinfo that maps host -> [ip, ...] (AF-agnostic 5-tuples)."""
    def _r(host, port, *a, **k):
        if host not in mapping:
            raise OSError(f"NXDOMAIN {host}")
        return [(2, 1, 6, "", (ip, 0)) for ip in mapping[host]]
    return _r


class TestNetsec(unittest.TestCase):
    def test_public_ip_is_allowed(self):
        ips = resolve_public_ips("cdn.example.com", resolver=_resolver({"cdn.example.com": ["93.184.216.34"]}))
        self.assertEqual(ips, ["93.184.216.34"])

    def test_private_resolution_refused(self):
        for bad in ["10.0.0.5", "127.0.0.1", "169.254.169.254", "192.168.1.1", "::1", "0.0.0.0", "224.0.0.1"]:
            with self.assertRaises(ValidationError, msg=bad):
                resolve_public_ips("evil.example.com", resolver=_resolver({"evil.example.com": [bad]}))

    def test_dns_rebinding_any_internal_answer_refused(self):
        # One public + one private answer -> refused (we never connect to the private one).
        with self.assertRaises(ValidationError):
            resolve_public_ips("rebind.example.com",
                               resolver=_resolver({"rebind.example.com": ["93.184.216.34", "10.1.2.3"]}))

    def test_dns_failure_fails_closed(self):
        with self.assertRaises(ValidationError):
            resolve_public_ips("nope.example.com", resolver=_resolver({}))

    def test_assert_fetchable_combines_static_and_resolution(self):
        # Static gate first: non-https refused regardless of resolution.
        with self.assertRaises(ValidationError):
            assert_fetchable("http://cdn.example.com/a.mp4",
                             resolver=_resolver({"cdn.example.com": ["93.184.216.34"]}))
        # https + public resolution: allowed.
        ips = assert_fetchable("https://cdn.example.com/a.mp4",
                               resolver=_resolver({"cdn.example.com": ["93.184.216.34"]}))
        self.assertEqual(ips, ["93.184.216.34"])
        # https but resolves internal: refused.
        with self.assertRaises(ValidationError):
            assert_fetchable("https://cdn.example.com/a.mp4",
                             resolver=_resolver({"cdn.example.com": ["10.0.0.9"]}))

    def test_redirect_target_revalidated(self):
        with self.assertRaises(ValidationError):
            assert_redirect_allowed("https://internal.example.com/next",
                                    resolver=_resolver({"internal.example.com": ["169.254.169.254"]}))


if __name__ == "__main__":
    unittest.main()
