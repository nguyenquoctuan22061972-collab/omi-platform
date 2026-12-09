"""QA — AFFOS-VRE-001 live client is INERT by construction + gated cost reservation. Offline, no network.

Proves the live client refuses every way until an operator fully wires it (flags/credential/base_url/
verified EndpointSpec/approved budget/cancellable transport), that the per-render price is never invented,
and — with a FAKE cancellable transport (operator stand-in; no real network, no paid call) — that the
gated submit path works deterministically and the cost reservation commits on success / settles on error.
"""
import os
import sys
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre import contracts  # noqa: E402
from vre.client import LiveRenderClient, RawHttpResponse  # noqa: E402
from vre.config import EndpointSpec, OP_SUBMIT, RateLimitConfig, VreConfig  # noqa: E402
from vre.contracts import RenderSpec  # noqa: E402
from vre.creatomate_adapter import CreatomateProvider  # noqa: E402
from vre.errors import (ConfigError, ProviderDisabledError, TransientError)  # noqa: E402
from vre.metering import VreMeter  # noqa: E402

_ENV = {"CREATOMATE_API_KEY": "k-xxxx"}


def _ready_config(cost=0.5, budget=5.0):
    return VreConfig(
        enabled=True, live=True, provider="creatomate", base_url="https://api.example.test",
        credential_env="CREATOMATE_API_KEY", budget_usd=budget, cost_per_render_usd=cost,
        rate_limit=RateLimitConfig(max_per_second=1000.0, burst=1000, timeout_seconds=1.0, max_retries=2),
        endpoints={OP_SUBMIT: EndpointSpec(path="/v1/renders", method="POST", id_path="id",
                                           status_path="status")})


class _FakeTransport:
    cancellable = True

    def __init__(self, status=200, body=None):
        self.status = status
        self.body = body if body is not None else {"id": "job-123", "status": "queued"}
        self.calls = 0

    def __call__(self, request, cancel):
        self.calls += 1
        return RawHttpResponse(status=self.status, body=self.body)


class _NonCancellableTransport:
    cancellable = False

    def __call__(self, request, cancel):
        return RawHttpResponse(status=200, body={"id": "x", "status": "queued"})


class TestLiveInert(unittest.TestCase):
    def test_default_config_is_not_live_ready(self):
        cfg = VreConfig()
        self.assertFalse(cfg.enabled)
        self.assertFalse(cfg.endpoint_verified(OP_SUBMIT))
        self.assertFalse(cfg.live_ready(OP_SUBMIT, {}))

    def test_creatomate_inert_without_transport(self):
        c = CreatomateProvider(_ready_config(), env=_ENV, transport=None)
        with self.assertRaises(ProviderDisabledError):
            c.submit(RenderSpec(template_id="t"))

    def test_disabled_flag_refuses(self):
        cfg = _ready_config()
        cfg = VreConfig(**{**cfg.__dict__, "enabled": False})
        c = LiveRenderClient(cfg, env=_ENV, transport=_FakeTransport())
        with self.assertRaises(ConfigError):
            c.submit(RenderSpec(template_id="t"))

    def test_noncancellable_transport_refused(self):
        c = LiveRenderClient(_ready_config(), env=_ENV, transport=_NonCancellableTransport())
        with self.assertRaises(ConfigError):
            c.submit(RenderSpec(template_id="t"))

    def test_missing_price_refused(self):
        cfg = _ready_config(cost=None)
        c = LiveRenderClient(cfg, env=_ENV, transport=_FakeTransport())
        with self.assertRaises(ConfigError):
            c.submit(RenderSpec(template_id="t"))

    def test_unverified_endpoint_refused(self):
        cfg = _ready_config()
        cfg = VreConfig(**{**cfg.__dict__, "endpoints": {}})
        c = LiveRenderClient(cfg, env=_ENV, transport=_FakeTransport())
        with self.assertRaises(ConfigError):
            c.submit(RenderSpec(template_id="t"))

    def test_gated_submit_with_fake_transport_commits_cost(self):
        meter = VreMeter(None, budget_usd=5.0, provider="creatomate")
        c = LiveRenderClient(_ready_config(), env=_ENV, transport=_FakeTransport(), meter=meter)
        job = c.submit(RenderSpec(template_id="t"))
        self.assertEqual(job.job_id, "job-123")
        self.assertEqual(job.mode, contracts.LIVE)
        self.assertEqual(meter.spent_estimate, 0.5)       # committed once
        self.assertEqual(meter.reserved_estimate, 0.0)

    def test_server_error_settles_conservatively(self):
        meter = VreMeter(None, budget_usd=5.0, provider="creatomate")
        c = LiveRenderClient(_ready_config(), env=_ENV,
                             transport=_FakeTransport(status=500), meter=meter)
        with self.assertRaises(TransientError):
            c.submit(RenderSpec(template_id="t"))
        # each attempt invoked the transport -> settled conservatively (never under-counts budget)
        self.assertGreaterEqual(meter.spent_estimate, 0.5)
        self.assertEqual(meter.reserved_estimate, 0.0)


if __name__ == "__main__":
    unittest.main()
