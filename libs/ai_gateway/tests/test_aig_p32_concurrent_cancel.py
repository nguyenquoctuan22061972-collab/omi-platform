"""AIG-P3.2 (CTO finding #2) — REAL concurrent cancellation, offline/mock.

A transport blocks inside the call on a shared threading.Event; the Gateway call runs in a worker thread;
an independent controller thread triggers cancellation; we verify the transport observes the cancel and
terminates, the Gateway raises TransportCancellationError, and the late response is NOT accepted.

This complements (does not replace) the pre-call and post-cancel tests in test_aig_p31_timeout_cancel.py,
which remain in place. No network, no real credential, no spend.
"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.contract import AIRequest  # noqa: E402
from libs.ai_gateway.router import GatewayRouter  # noqa: E402
from libs.ai_gateway.errors import TransportCancellationError  # noqa: E402
from libs.ai_gateway.tests._harness import BlockingCancellableTransport  # noqa: E402

_ENV = {"OPENAI_API_KEY": "sk-test"}
_OK_BODY = {"id": "x", "model": "gpt-4o-mini",
            "choices": [{"message": {"content": "pong"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}


def _req():
    return AIRequest(provider="openai", model="gpt-4o-mini",
                     messages=[{"role": "user", "content": "hi"}], max_output_tokens=16)


class TestConcurrentCancellation(unittest.TestCase):
    def test_controller_thread_cancels_in_flight_call(self):
        started = threading.Event()
        cancel = threading.Event()
        tx = BlockingCancellableTransport(200, _OK_BODY, started, wait_timeout=5.0)
        adapter = GatewayRouter(env=_ENV).adapter_for("openai")

        outcome = {}

        def worker():
            try:
                resp = adapter.execute(_req(), transport=tx, cancel=cancel)
                outcome["response"] = resp          # must NOT happen — late result is rejected
            except BaseException as e:               # capture the raised type for assertion
                outcome["error"] = e

        w = threading.Thread(target=worker, name="gateway-call")
        w.start()

        # Controller thread: wait until the transport is genuinely in-flight, then cancel independently.
        self.assertTrue(started.wait(5.0), "transport never entered the in-flight call")
        self.assertFalse(cancel.is_set(), "cancel must not be set before the controller triggers it")
        cancel.set()

        w.join(10.0)
        self.assertFalse(w.is_alive(), "gateway worker did not terminate after cancellation")

        # Transport observed the cancellation and then returned (a transport that ignored the abort).
        self.assertTrue(tx.called)
        self.assertTrue(tx.observed_cancel, "transport did not observe the concurrent cancel")
        self.assertTrue(tx.returned_late, "transport should have returned a late response in this scenario")

        # Gateway rejected the late response with the typed cancellation error; no response accepted.
        self.assertNotIn("response", outcome, "a post-cancel response must NOT be accepted")
        self.assertIn("error", outcome)
        self.assertIsInstance(outcome["error"], TransportCancellationError)


if __name__ == "__main__":
    unittest.main()
