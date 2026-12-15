"""AIG-P3.1 (CTO finding #2) — timeout & cancellation coverage, offline/mock.

Covers the four CTO-named cases explicitly and keeps them distinguishable:
  * cancellation BEFORE execution        -> transport is NEVER invoked; TransportCancellationError
  * cancellation DURING transport exec   -> cooperative transport aborts mid-flight; error re-raised as-is
  * transport returns AFTER cancellation -> late result rejected; TransportCancellationError
  * timeout MAPPING vs ENFORCEMENT       -> a transport-signalled TimeoutError maps to TimeoutError_, while
                                            wall-clock enforcement is DELEGATED to the transport via
                                            descriptor.timeout_seconds (the Gateway does no I/O and does not
                                            itself abort a slow-but-silent transport).

No network, no real credential, no spend.
"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.contract import AIRequest  # noqa: E402
from libs.ai_gateway.router import GatewayRouter  # noqa: E402
from libs.ai_gateway.provider_spec import spec_for  # noqa: E402
from libs.ai_gateway.serialization import serialize  # noqa: E402
from libs.ai_gateway.errors import TimeoutError_, TransportCancellationError, TransientError  # noqa: E402
from libs.ai_gateway.tests._harness import (  # noqa: E402
    CannedTransport, RaisingTransport, CancelThenReturnTransport, CooperativeCancelTransport)

_ENV = {"OPENAI_API_KEY": "sk-test"}
_OK_BODY = {"id": "x", "model": "gpt-4o-mini",
            "choices": [{"message": {"content": "pong"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


def _adapter():
    return GatewayRouter(env=_ENV).adapter_for("openai")


def _req(timeout_s=30):
    return AIRequest(provider="openai", model="gpt-4o-mini",
                     messages=[{"role": "user", "content": "hi"}], max_output_tokens=16,
                     timeout_s=timeout_s)


class TestCancellation(unittest.TestCase):
    def test_cancel_before_execution_does_not_invoke_transport(self):
        cancel = threading.Event()
        cancel.set()                                   # cancelled before the call starts
        tx = CannedTransport(200, _OK_BODY)
        with self.assertRaises(TransportCancellationError):
            _adapter().execute(_req(), transport=tx, cancel=cancel)
        self.assertFalse(tx.called, "transport must NOT be invoked when already cancelled")

    def test_cancel_during_execution_cooperative_transport_aborts(self):
        tx = CooperativeCancelTransport()
        with self.assertRaises(TransportCancellationError):
            _adapter().execute(_req(), transport=tx, cancel=threading.Event())
        self.assertTrue(tx.called, "cooperative transport is invoked and aborts mid-flight")

    def test_transport_returns_after_cancellation_is_rejected(self):
        tx = CancelThenReturnTransport(200, _OK_BODY)   # ignores cancel, returns a normal result
        with self.assertRaises(TransportCancellationError):
            _adapter().execute(_req(), transport=tx, cancel=threading.Event())
        self.assertTrue(tx.called)

    def test_uncancelled_call_succeeds(self):
        # Control: with no cancellation the same path returns a live response.
        resp = _adapter().execute(_req(), transport=CannedTransport(200, _OK_BODY))
        self.assertTrue(resp.is_live)
        self.assertEqual(resp.text, "pong")


class TestTimeoutMappingVsEnforcement(unittest.TestCase):
    def test_signalled_timeout_is_mapped(self):
        # A transport that surfaces a socket-level TimeoutError is MAPPED to the typed TimeoutError_.
        with self.assertRaises(TimeoutError_):
            _adapter().execute(_req(), transport=RaisingTransport(TimeoutError("socket timed out")))

    def test_non_timeout_transport_failure_is_transient_not_timeout(self):
        # A different transport failure must NOT be mislabelled as a timeout.
        with self.assertRaises(TransientError):
            _adapter().execute(_req(), transport=RaisingTransport(OSError("connection reset")))

    def test_enforcement_is_delegated_via_descriptor_timeout(self):
        # The Gateway does NOT enforce a wall-clock timeout itself (it performs no I/O); it hands the
        # per-request budget to the transport via descriptor.timeout_seconds. Prove the budget is carried.
        d = serialize(_req(timeout_s=12), spec_for("openai"), _ENV)
        self.assertEqual(d.timeout_seconds, 12.0)

    def test_timeout_budget_reaches_transport_at_execute_time(self):
        tx = CannedTransport(200, _OK_BODY)
        _adapter().execute(_req(timeout_s=7), transport=tx)
        self.assertIsNotNone(tx.last)
        self.assertEqual(tx.last.timeout_seconds, 7.0)   # transport received the budget to enforce


if __name__ == "__main__":
    unittest.main()
