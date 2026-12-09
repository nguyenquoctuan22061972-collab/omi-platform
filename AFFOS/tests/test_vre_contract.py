"""QA — AFFOS-VRE-001 provider-neutral contract. Offline, no network, no creds.

Proves: the mock provider, the (inert) Creatomate live provider, and the second-provider stub all satisfy
the same RenderProvider contract; mode labels are valid (never 'VERIFIED'/'REAL'); spec validation and
idempotency-key stability.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre import contracts  # noqa: E402
from vre.adapter import RenderAdapter  # noqa: E402
from vre.config import EndpointSpec, OP_SUBMIT, load_config  # noqa: E402
from vre.contracts import RenderSpec, SubtitleSpec, compute_idempotency_key, verify_contract  # noqa: E402
from vre.creatomate_adapter import CreatomateProvider  # noqa: E402
from vre.errors import ValidationError  # noqa: E402
from vre.mock_provider import MockRenderProvider  # noqa: E402
from vre.second_provider_stub import SecondProviderStub  # noqa: E402


class TestContract(unittest.TestCase):
    def test_mock_satisfies_contract(self):
        r = verify_contract(MockRenderProvider())
        self.assertTrue(r["contract_ok"], r)
        self.assertEqual(r["mode"], contracts.MOCK)

    def test_second_provider_stub_satisfies_contract_in_mock_mode(self):
        r = verify_contract(SecondProviderStub("json2video"))
        self.assertTrue(r["contract_ok"], r)
        self.assertEqual(r["mode"], contracts.MOCK)

    def test_creatomate_live_provider_satisfies_protocol_shape(self):
        cfg = load_config({})
        prov = CreatomateProvider(cfg)                      # inert — no transport
        # It is a RenderProvider structurally (methods present); mode is LIVE label.
        self.assertTrue(hasattr(prov, "submit") and callable(prov.submit))
        self.assertEqual(prov.mode(), contracts.LIVE)
        self.assertIsInstance(prov, contracts.RenderProvider)

    def test_modes_never_declare_verified_or_real(self):
        self.assertNotIn("VERIFIED", contracts.MODES)
        self.assertNotIn("REAL", contracts.MODES)

    def test_spec_validation(self):
        with self.assertRaises(ValidationError):
            RenderSpec(template_id="").validate()
        with self.assertRaises(ValidationError):
            RenderSpec(template_id="t", aspect_ratio="3:2").validate()
        with self.assertRaises(ValidationError):
            RenderSpec(template_id="t", assets=["ftp://x"]).validate()
        RenderSpec(template_id="t", aspect_ratio="9:16", assets=["https://ok/a.png"]).validate()

    def test_spec_validation_is_type_safe(self):
        # Review finding #3: malformed shapes raise ValidationError, never TypeError/AttributeError.
        for dur in ("abc", {"x": 1}, [1], float("nan"), float("inf"), True, 0, -5, 999999):
            with self.assertRaises(ValidationError):
                RenderSpec(template_id="t", duration_s=dur).validate()
        with self.assertRaises(ValidationError):
            RenderSpec(template_id="t", variables=[1, 2]).validate()         # not a dict
        with self.assertRaises(ValidationError):
            RenderSpec(template_id="t", assets="https://ok/a.png").validate()  # not a list
        with self.assertRaises(ValidationError):
            RenderSpec(template_id="t", subtitles={"enabled": True}).validate()  # not a SubtitleSpec
        with self.assertRaises(ValidationError):
            RenderSpec(template_id=123).validate()                            # template not a string

    def test_idempotency_key_is_stable_and_order_independent(self):
        a = RenderSpec(template_id="t", variables={"x": 1}, assets=["https://b", "https://a"],
                       subtitles=SubtitleSpec(enabled=True, language="vi-VN"))
        b = RenderSpec(template_id="t", variables={"x": 1}, assets=["https://a", "https://b"],
                       subtitles=SubtitleSpec(enabled=True, language="vi-VN"))
        self.assertEqual(compute_idempotency_key(a), compute_idempotency_key(b))
        self.assertTrue(compute_idempotency_key(a).startswith("idem_"))

    def test_adapter_default_is_mock_dry_run(self):
        a = RenderAdapter(env={})
        h = a.health()
        self.assertEqual(h["mode"], "dry-run/mock")
        self.assertFalse(h["enabled"])
        self.assertFalse(h["live_capable"])
        self.assertIn("creatomate", h["known_providers"])


if __name__ == "__main__":
    unittest.main()
