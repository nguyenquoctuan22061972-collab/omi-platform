"""QA — AFF-KD-001 config: feature-flag OFF by default, live gates, no secrets (Phase 1)."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import config            # noqa: E402
from kalodata.errors import ConfigError  # noqa: E402


class TestKdConfig(unittest.TestCase):
    def test_disabled_by_default(self):
        cfg = config.load_config(env={})
        self.assertFalse(cfg.enabled)
        self.assertFalse(cfg.live)
        self.assertEqual(cfg.market, "VN")
        self.assertEqual(cfg.currency, "VND")
        self.assertFalse(cfg.live_ready("product_ranking", env={}))

    def test_vn_defaults(self):
        cfg = config.KalodataConfig()
        self.assertEqual((cfg.market, cfg.language, cfg.currency), ("VN", "vi-VN", "VND"))

    def test_live_requires_all_gates(self):
        # Flags on but no credential / base_url / budget / endpoint -> still not ready.
        env = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1"}
        cfg = config.load_config(env=env)
        self.assertFalse(cfg.live_ready("product_ranking", env=env))
        with self.assertRaises(ConfigError):
            cfg.require_live_ready("product_ranking", env=env)

    def test_endpoint_unverified_blocks_live(self):
        env = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "x",
               "KALODATA_BASE_URL": "https://example.invalid", "KALODATA_BUDGET_USD": "10"}
        # endpoint spec empty => unverified => not ready
        cfg = config.load_config(env=env, endpoints={"product_ranking": config.EndpointSpec()})
        self.assertFalse(cfg.endpoint_verified("product_ranking"))
        self.assertFalse(cfg.live_ready("product_ranking", env=env))
        # once operator supplies a path (from docs), the endpoint is considered verified
        cfg2 = config.load_config(env=env, endpoints={
            "product_ranking": config.EndpointSpec(path="/v1/product/rank")})
        self.assertTrue(cfg2.endpoint_verified("product_ranking"))
        self.assertTrue(cfg2.live_ready("product_ranking", env=env))

    def test_budget_zero_blocks_live(self):
        env = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "x",
               "KALODATA_BASE_URL": "https://example.invalid", "KALODATA_BUDGET_USD": "0"}
        cfg = config.load_config(env=env, endpoints={
            "product_ranking": config.EndpointSpec(path="/v1/product/rank")})
        self.assertFalse(cfg.live_ready("product_ranking", env=env))


if __name__ == "__main__":
    unittest.main()
