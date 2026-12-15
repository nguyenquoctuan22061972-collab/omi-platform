"""AIG-P3 — offline provider conformance harness (test tooling; NOT shipped in the package path scanned
for production imports — lives under tests/).

Drives each provider's adapter through the real serialize -> execute -> normalize / error-map path using
MOCK transports and canned provider bodies. No network, no real credential, no spend. `run_conformance`
returns a structured report with one PASS/FAIL per verification dimension; the P3 test asserts every
dimension passes for all five providers and prints the matrix into the test log.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from libs.ai_gateway.contract import AIRequest
from libs.ai_gateway.router import GatewayRouter
from libs.ai_gateway.provider_spec import spec_for, DIALECT_CHAT, DIALECT_ANTHROPIC
from libs.ai_gateway.serialization import serialize, redact_headers
from libs.ai_gateway.transport import AIRawResponse
from libs.ai_gateway.errors import (AuthError, RateLimitError, TimeoutError_, TransientError,
                                    ValidationError, TransportCancellationError)

# ---- mock transports (cancellable; never touch a network) ----

class CannedTransport:
    cancellable = True
    def __init__(self, status: int, body: Any):
        self.status, self.body = status, body
        self.last = None
    def __call__(self, descriptor, cancel):
        self.last = descriptor
        return AIRawResponse(status=self.status, body=self.body)


class RaisingTransport:
    cancellable = True
    def __init__(self, exc: BaseException):
        self.exc = exc
    def __call__(self, descriptor, cancel):
        raise self.exc


class CancelThenReturnTransport:
    cancellable = True
    def __init__(self, status: int, body: Any):
        self.status, self.body = status, body
    def __call__(self, descriptor, cancel):
        cancel.set()                       # simulate a transport that ignored the cancel request
        return AIRawResponse(status=self.status, body=self.body)


# ---- fixtures ----

@dataclass
class ProviderFixture:
    canonical: str
    env: Dict[str, str]
    request: AIRequest
    success_body: Dict[str, Any]
    expected_text: str
    expected_usage: Dict[str, Any]
    auth_header: str               # which header must carry the credential
    error_bodies: Dict[int, Dict[str, Any]] = field(default_factory=dict)


def _chat_req(provider: str) -> AIRequest:
    return AIRequest(provider=provider, model="m",
                     messages=[{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}],
                     max_output_tokens=64)

_CHAT_OK = {"id": "cc1", "model": "m",
            "choices": [{"message": {"content": "pong"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7,
                      "prompt_tokens_details": {"cached_tokens": 1}}}
_CHAT_USAGE = {"input_tokens": 3, "output_tokens": 4, "total_tokens": 7, "cached_input_tokens": 1}

_ANTHROPIC_OK = {"id": "m1", "model": "c", "stop_reason": "end_turn",
                 "content": [{"type": "text", "text": "pong"}],
                 "usage": {"input_tokens": 3, "output_tokens": 4, "cache_read_input_tokens": 1}}
_ANTHROPIC_USAGE = {"input_tokens": 3, "output_tokens": 4, "total_tokens": 7, "cached_input_tokens": 1}

_ERRORS = {401: {"error": {"message": "unauthorized"}}, 403: {"error": {"message": "forbidden"}},
           429: {"error": {"message": "rate limited"}}, 408: {"error": {"message": "timeout"}},
           500: {"error": {"message": "server error"}}, 400: {"error": {"message": "bad request"}}}


def fixtures() -> Dict[str, ProviderFixture]:
    out: Dict[str, ProviderFixture] = {}
    for prov, env in (("openai", {"OPENAI_API_KEY": "sk-test"}),
                      ("deepseek", {"DEEPSEEK_API_KEY": "sk-test"}),
                      ("dashscope", {"DASHSCOPE_API_KEY": "sk-test"}),
                      ("google_gemini", {"GEMINI_API_KEY": "sk-test"})):
        out[prov] = ProviderFixture(prov, env, _chat_req(prov), _CHAT_OK, "pong", _CHAT_USAGE,
                                    "Authorization", dict(_ERRORS))
    out["anthropic"] = ProviderFixture(
        "anthropic", {"ANTHROPIC_API_KEY": "sk-test"},
        AIRequest(provider="anthropic", model="c",
                  messages=[{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}],
                  max_output_tokens=64),
        _ANTHROPIC_OK, "pong", _ANTHROPIC_USAGE, "x-api-key", dict(_ERRORS))
    return out


# ---- the conformance run ----

_STATUS_TO_ERROR = [(401, AuthError), (403, AuthError), (429, RateLimitError),
                    (408, TimeoutError_), (500, TransientError), (400, ValidationError)]


def run_conformance(fx: ProviderFixture) -> Dict[str, Any]:
    """Return {dimension: {"pass": bool, "detail": str}} covering every P3 verification dimension."""
    spec = spec_for(fx.canonical)
    adapter = GatewayRouter(env=fx.env).adapter_for(fx.canonical)
    r: Dict[str, Any] = {}

    def record(dim: str, ok: bool, detail: str = ""):
        r[dim] = {"pass": bool(ok), "detail": detail}

    # 1) serialization — method/url/body shape
    try:
        d = serialize(fx.request, spec, fx.env)
        url_ok = d.method == "POST" and d.url.endswith(spec.path)
        body_ok = d.body.get("model") == fx.request.model and "messages" in d.body
        if spec.dialect == DIALECT_ANTHROPIC:
            body_ok = body_ok and d.body.get("system") == "s" and \
                all(m.get("role") != "system" for m in d.body["messages"])
        record("serialization", url_ok and body_ok, f"{d.method} {d.url}")
    except Exception as e:
        record("serialization", False, f"{type(e).__name__}: {e}")

    # 2) auth-header construction (credential present; redaction masks it)
    try:
        d = serialize(fx.request, spec, fx.env)
        present = fx.auth_header in d.headers and "sk-test" in str(d.headers[fx.auth_header])
        masked = "sk-test" not in str(redact_headers(d.headers))
        ver_ok = (spec.dialect != DIALECT_ANTHROPIC) or d.headers.get("anthropic-version") == "2026-10-21"
        record("auth_header", present and masked and ver_ok, f"{fx.auth_header} present & redactable")
    except Exception as e:
        record("auth_header", False, f"{type(e).__name__}: {e}")

    # 3) success normalization
    try:
        resp = adapter.execute(fx.request, transport=CannedTransport(200, fx.success_body))
        ok = resp.is_live and resp.text == fx.expected_text and resp.finish_reason in ("stop", "end_turn")
        record("response_normalization", ok, f"text={resp.text!r} finish={resp.finish_reason!r}")
    except Exception as e:
        record("response_normalization", False, f"{type(e).__name__}: {e}")

    # 4) usage parsing
    try:
        resp = adapter.execute(fx.request, transport=CannedTransport(200, fx.success_body))
        record("usage_parsing", resp.usage == fx.expected_usage, str(resp.usage))
    except Exception as e:
        record("usage_parsing", False, f"{type(e).__name__}: {e}")

    # 5) error mapping — every status -> its typed error
    emap_detail: List[str] = []
    emap_ok = True
    for status, cls in _STATUS_TO_ERROR:
        body = fx.error_bodies.get(status, {"error": {"message": "e"}})
        try:
            adapter.execute(fx.request, transport=CannedTransport(status, body))
            emap_ok = False
            emap_detail.append(f"{status}:NO-RAISE")
        except cls as e:
            if "sk-test" in str(e):           # credential must never appear in an error
                emap_ok = False
                emap_detail.append(f"{status}:LEAK")
            else:
                emap_detail.append(f"{status}->{cls.__name__}")
        except Exception as e:
            emap_ok = False
            emap_detail.append(f"{status}:WRONG({type(e).__name__})")
    record("error_mapping", emap_ok, ", ".join(emap_detail))

    # 6) timeout
    try:
        adapter.execute(fx.request, transport=RaisingTransport(TimeoutError("slow")))
        record("timeout", False, "no raise")
    except TimeoutError_:
        record("timeout", True, "TimeoutError -> TimeoutError_")
    except Exception as e:
        record("timeout", False, f"wrong: {type(e).__name__}")

    # 7) cancellation
    try:
        adapter.execute(fx.request, transport=CancelThenReturnTransport(200, fx.success_body),
                        cancel=threading.Event())
        record("cancellation", False, "no raise")
    except TransportCancellationError:
        record("cancellation", True, "ignored-cancel -> TransportCancellationError")
    except Exception as e:
        record("cancellation", False, f"wrong: {type(e).__name__}")

    return r


DIMENSIONS = ["serialization", "auth_header", "response_normalization", "usage_parsing",
              "error_mapping", "timeout", "cancellation"]


def format_matrix(reports: Dict[str, Dict[str, Any]]) -> str:
    lines = ["", "AIG-P3 PROVIDER CONFORMANCE MATRIX (offline / mock)"]
    header = "  provider".ljust(18) + "".join(d[:10].ljust(12) for d in DIMENSIONS)
    lines.append(header)
    for prov, rep in reports.items():
        row = ("  " + prov).ljust(18) + "".join(
            ("PASS" if rep[d]["pass"] else "FAIL").ljust(12) for d in DIMENSIONS)
        lines.append(row)
    return "\n".join(lines)
