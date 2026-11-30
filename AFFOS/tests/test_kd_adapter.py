"""QA — AFF-KD-001 adapter: dry-run-safe by default, resolves live only when fully gated (Phase 2)."""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from kalodata import contracts                             # noqa: E402
from kalodata.adapter import KalodataAdapter, resolve_provider  # noqa: E402
from kalodata.config import load_config, EndpointSpec      # noqa: E402
from kalodata.client import RawHttpResponse                # noqa: E402
from kalodata.mock_provider import MockKalodataProvider    # noqa: E402

READY_ENV = {"KALODATA_ENABLED": "1", "KALODATA_LIVE": "1", "KALODATA_API_KEY": "k",
             "KALODATA_BASE_URL": "https://provider.invalid", "KALODATA_BUDGET_USD": "10"}
SPEC = {contracts.PRODUCT_RANKING: EndpointSpec(path="/v1/product/rank", rows_path="rows")}


class TestKalodataAdapter(unittest.TestCase):
    def test_default_is_mock(self):
        a = KalodataAdapter(env={})
        self.assertIsInstance(a.provider(), MockKalodataProvider)
        r = a.fetch(contracts.Query(capability=contracts.PRODUCT_RANKING, page_size=3))
        self.assertTrue(r.is_mock)
        self.assertEqual(len(r.rows), 3)

    def test_no_required_env_for_dry_run(self):
        a = KalodataAdapter(env={})
        self.assertTrue(a.is_configured())          # mock needs no credential
        self.assertEqual(a.health()["mode"], "dry-run/mock")

    def test_resolves_mock_when_flags_on_but_no_transport(self):
        # Even fully configured, without an operator transport the adapter stays on the mock.
        a = KalodataAdapter(env=READY_ENV, config=load_config(READY_ENV, SPEC), transport=None)
        self.assertIsInstance(a.provider(contracts.PRODUCT_RANKING), MockKalodataProvider)

    def test_resolves_live_only_when_gated_and_transport_present(self):
        cfg = load_config(READY_ENV, SPEC)
        prov = resolve_provider(cfg, transport=lambda req: RawHttpResponse(200, {"rows": []}),
                                env=READY_ENV, capability=contracts.PRODUCT_RANKING)
        self.assertFalse(getattr(prov, "is_mock", True))   # live client

    def test_health_reports_market_vn(self):
        h = KalodataAdapter(env={}).health()
        self.assertEqual(h["market"], "VN")
        self.assertEqual(h["currency"], "VND")
        self.assertFalse(h["live"])


if __name__ == "__main__":
    unittest.main()
