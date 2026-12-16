"""AIG-P1 acceptance — no network (#6), no HTTP client imported for provider calls (#7).

Proof strategy (honest, deterministic, offline):
  * Static: scan every .py in the Gateway package for any HTTP/socket client import — assert none exist.
    (A mock/fixture is never used to CLAIM a real provider call; there is simply no call path.)
  * Behavioral: execute() with no transport raises (inert); with a non-cancellable transport raises
    ConfigError; even a cancellable fake raises ProviderDisabledError (no live impl in P1).
"""
import os
import re
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", ".."))

from libs.ai_gateway.contract import AIRequest  # noqa: E402
from libs.ai_gateway.adapters.base import OpenAIGatewayAdapter  # noqa: E402
from libs.ai_gateway.errors import ProviderDisabledError, ConfigError  # noqa: E402
from libs.ai_gateway.transport import AIRawResponse  # noqa: E402

_PKG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_FORBIDDEN_IMPORTS = [
    r"\bimport\s+requests\b", r"\bimport\s+httpx\b", r"\bimport\s+aiohttp\b",
    r"\bimport\s+socket\b", r"\bimport\s+http\b", r"\bfrom\s+http\b",
    r"\bimport\s+urllib\b", r"\bfrom\s+urllib\b", r"\bimport\s+httplib\b",
]
# R5: the Gateway must not IMPORT the Kalodata package. Match import statements only (dotted module
# paths), NOT prose mentions — docstrings may cite Kalodata as a design reference (R5 permits that).
_FORBIDDEN_KALODATA = [r"(?m)^\s*(from|import)\s+[\w.]*kalodata", r"(?m)^\s*(from|import)\s+AFFOS\b"]


def _gateway_py_files():
    tests_dir = os.path.abspath(os.path.join(_PKG_DIR, "tests"))
    for root, dirs, files in os.walk(_PKG_DIR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        if os.path.abspath(root) == tests_dir:
            continue  # skip the tests dir itself (test files legitimately mention these tokens)
        for f in files:
            if f.endswith(".py"):
                yield os.path.join(root, f)


class TestNoHttpImports(unittest.TestCase):
    def test_no_http_or_socket_import_in_gateway(self):  # acceptance #7
        offenders = []
        for path in _gateway_py_files():
            with open(path, "r", encoding="utf-8") as fh:
                src = fh.read()
            for pat in _FORBIDDEN_IMPORTS:
                if re.search(pat, src):
                    offenders.append((os.path.basename(path), pat))
        self.assertEqual(offenders, [], f"HTTP/socket import found in Gateway source: {offenders}")

    def test_no_kalodata_import_in_gateway(self):  # R5
        offenders = []
        for path in _gateway_py_files():
            with open(path, "r", encoding="utf-8") as fh:
                src = fh.read()
            for pat in _FORBIDDEN_KALODATA:
                if re.search(pat, src):
                    offenders.append((os.path.basename(path), pat))
        self.assertEqual(offenders, [], f"Kalodata reference found in Gateway source: {offenders}")


class _FakeCancellable:
    cancellable = True
    def __call__(self, request, cancel):
        # AIG-P2: a well-formed OpenAI-compatible body so execute() can normalize it offline.
        return AIRawResponse(status=200, body={
            "id": "resp_1", "model": "gpt-x",
            "choices": [{"message": {"content": "hi"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


class _FakeNonCancellable:
    cancellable = False
    def __call__(self, request, cancel):  # pragma: no cover - should never be invoked
        return AIRawResponse(status=200, body={})


class TestExecuteIsInert(unittest.TestCase):
    def setUp(self):
        self.req = AIRequest(provider="openai", model="gpt-x",
                             messages=[{"role": "user", "content": "hi"}])
        self.adapter = OpenAIGatewayAdapter({"OPENAI_API_KEY": "k", "OPENAI_MODEL": "gpt-x"})

    def test_no_transport_raises(self):  # still inert without a transport (Gateway does no I/O itself)
        with self.assertRaises(ProviderDisabledError):
            self.adapter.execute(self.req, transport=None)

    def test_noncancellable_transport_refused(self):
        with self.assertRaises(ConfigError):
            self.adapter.execute(self.req, transport=_FakeNonCancellable(), cancel=threading.Event())

    def test_cancellable_transport_executes_in_p2(self):
        # AIG-P2 implements the live flow through an injected (here MOCKED) cancellable transport — no real
        # network, no credential. The response is normalized and correctly labelled live.
        resp = self.adapter.execute(self.req, transport=_FakeCancellable(), cancel=threading.Event())
        self.assertTrue(resp.is_live)
        self.assertEqual(resp.text, "hi")
        self.assertEqual(resp.finish_reason, "stop")

    def test_dry_run_is_not_live(self):
        resp = self.adapter.dry_run(self.req)
        self.assertFalse(resp.is_live)
        self.assertEqual(resp.finish_reason, "dry-run")


if __name__ == "__main__":
    unittest.main()
