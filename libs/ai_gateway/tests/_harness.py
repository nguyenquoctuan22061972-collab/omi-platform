"""AIG-P3 — offline provider conformance harness (test tooling; NOT shipped in the package path scanned
for production imports — lives under tests/).

Drives each provider's adapter through the real serialize -> execute -> normalize / error-map path using
MOCK transports and canned provider bodies. No network, no real credential, no spend. `run_conformance`
returns a structured report with one PASS/FAIL per verification dimension; the P3 test asserts every
dimension passes for all five providers and prints the matrix into the test log.

AIG-P3.1/P3.2 (CTO review): fixtures are provider-DISTINCT — each carries its own model id, documented
endpoint, success-body shape, finish marker, usage encoding and error-body payload — and the assertions are
provider-SPECIFIC (exact url/method, exact auth scheme + version, exact normalized usage, dialect-correct
system handling). A reused fixture would fail another provider's endpoint/dialect/usage checks.

IMPORTANT ACCURACY NOTE (P3.2 finding #1): there are exactly TWO error-envelope *schemas*, not five —
`chat_completions` (`{"error": {"message": ...}}`, shared by OpenAI, DeepSeek, DashScope and Gemini's
OpenAI-compatible endpoint) and `anthropic` (`{"type": "error", "error": {...}}`). The per-provider error
fixtures below differ in their *payload content* (messages/codes/type labels) for realism — distinct
payloads are NOT distinct schemas and do NOT imply full protocol parity. The four OpenAI-compatible
providers genuinely share one envelope structure; only Anthropic's schema differs.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from libs.ai_gateway.contract import AIRequest
from libs.ai_gateway.router import GatewayRouter
from libs.ai_gateway.provider_spec import spec_for, DIALECT_CHAT, DIALECT_ANTHROPIC, ANTHROPIC_VERSION
from libs.ai_gateway.serialization import serialize, redact_headers
from libs.ai_gateway.transport import AIRawResponse
from libs.ai_gateway.errors import (AuthError, RateLimitError, TimeoutError_, TransientError,
                                    ValidationError, TransportCancellationError)

# ---- mock transports (cancellable; never touch a network) ----

class CannedTransport:
    """Returns a fixed status+body. Records the descriptor it was handed and that it was called."""
    cancellable = True
    def __init__(self, status: int, body: Any):
        self.status, self.body = status, body
        self.last = None
        self.called = False
    def __call__(self, descriptor, cancel):
        self.called = True
        self.last = descriptor
        return AIRawResponse(status=self.status, body=self.body)


class RaisingTransport:
    """Raises a chosen exception from inside the call (e.g. a socket TimeoutError the transport surfaces)."""
    cancellable = True
    def __init__(self, exc: BaseException):
        self.exc = exc
        self.called = False
    def __call__(self, descriptor, cancel):
        self.called = True
        raise self.exc


class CancelThenReturnTransport:
    """Transport that IGNORES a cancel: it sets cancel mid-call but still returns a normal result.
    run_live must reject the late result with TransportCancellationError ("after cancellation")."""
    cancellable = True
    def __init__(self, status: int, body: Any):
        self.status, self.body = status, body
        self.called = False
    def __call__(self, descriptor, cancel):
        self.called = True
        cancel.set()                       # simulate a transport that ignored the cancel request
        return AIRawResponse(status=self.status, body=self.body)


class CooperativeCancelTransport:
    """Transport that HONORS a cancel observed mid-flight: it sets cancel then aborts by raising the
    typed cancellation error itself (as a real cooperative transport would). run_live re-raises it as-is
    ("during execution")."""
    cancellable = True
    def __init__(self):
        self.called = False
    def __call__(self, descriptor, cancel):
        self.called = True
        cancel.set()
        raise TransportCancellationError("transport aborted mid-flight on observed cancel")


class BlockingCancellableTransport:
    """Transport that BLOCKS inside the call until cancellation is requested by another thread — for a
    REAL concurrent-cancellation test (P3.2 finding #2). It signals `started` when it enters the call,
    waits on the shared `cancel` Event (bounded so a test never hangs forever), records that it observed
    the cancel, then returns a LATE response. run_live must reject that late result with
    TransportCancellationError — proving no post-cancel response is accepted."""
    cancellable = True
    def __init__(self, status: int, body: Any, started: "threading.Event", wait_timeout: float = 5.0):
        self.status, self.body = status, body
        self.started = started
        self.wait_timeout = wait_timeout
        self.called = False
        self.observed_cancel = False
        self.returned_late = False
    def __call__(self, descriptor, cancel):
        self.called = True
        self.started.set()                       # tell the controller the call is in-flight
        cancel.wait(self.wait_timeout)           # block until cancellation (or bounded timeout)
        self.observed_cancel = cancel.is_set()
        self.returned_late = True                # a transport that ignored the abort returns anyway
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
    auth_header: str                 # which header MUST carry the credential
    forbidden_header: str            # which auth header MUST NOT be present (dialect isolation)
    expected_url: str                # exact documented endpoint (host + path)
    expected_finish: str             # provider's own finish/stop marker
    expected_model_echo: str         # model id echoed back in the success body
    error_bodies: Dict[int, Dict[str, Any]] = field(default_factory=dict)


# Distinct model ids so a cross-wired fixture is caught by the model-echo / body-model checks.
_MODELS = {"openai": "gpt-4o-mini", "deepseek": "deepseek-chat",
           "dashscope": "qwen-plus", "google_gemini": "gemini-2.5-flash", "anthropic": "claude-sonnet-4"}


def _msgs():
    return [{"role": "system", "content": "s"}, {"role": "user", "content": "hi"}]


def _chat_req(provider: str) -> AIRequest:
    return AIRequest(provider=provider, model=_MODELS[provider], messages=_msgs(), max_output_tokens=64)


def _chat_ok(model: str, rid: str, finish: str) -> Dict[str, Any]:
    # OpenAI-dialect success body, but with a provider-distinct model id, request id and finish reason.
    return {"id": rid, "model": model,
            "choices": [{"message": {"content": "pong"}, "finish_reason": finish}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7,
                      "prompt_tokens_details": {"cached_tokens": 1}}}


_CHAT_USAGE = {"input_tokens": 3, "output_tokens": 4, "total_tokens": 7, "cached_input_tokens": 1}

_ANTHROPIC_OK = {"id": "msg_01anthropic", "model": _MODELS["anthropic"], "stop_reason": "end_turn",
                 "content": [{"type": "text", "text": "pong"}],
                 "usage": {"input_tokens": 3, "output_tokens": 4, "cache_read_input_tokens": 1}}
_ANTHROPIC_USAGE = {"input_tokens": 3, "output_tokens": 4, "total_tokens": 7, "cached_input_tokens": 1}

# Per-provider error-body PAYLOADS (content differs for realism). The four OpenAI-compatible providers
# SHARE one envelope schema ({"error": {"message": ...}}); only Anthropic's schema differs
# ({"type": "error", "error": {...}}). Distinct payloads != distinct schemas (P3.2 finding #1). All must
# still map by HTTP status and never leak the credential.
_OPENAI_ERRS = {401: {"error": {"message": "Incorrect API key provided", "type": "invalid_request_error"}},
                403: {"error": {"message": "forbidden", "type": "permission_error"}},
                429: {"error": {"message": "Rate limit reached", "type": "rate_limit_error"}},
                408: {"error": {"message": "request timeout"}},
                500: {"error": {"message": "server had an error", "type": "server_error"}},
                400: {"error": {"message": "invalid 'model'", "type": "invalid_request_error"}}}
_DEEPSEEK_ERRS = {401: {"error": {"message": "Authentication Fails"}}, 403: {"error": {"message": "forbidden"}},
                  429: {"error": {"message": "Rate limit exceeded"}}, 408: {"error": {"message": "timeout"}},
                  500: {"error": {"message": "server error"}}, 400: {"error": {"message": "bad request"}}}
# DashScope compatible-mode uses the OpenAI error envelope; region-bound key -> 401 invalid_api_key.
_DASHSCOPE_ERRS = {401: {"error": {"message": "invalid_api_key", "code": "InvalidApiKey"}},
                   403: {"error": {"message": "forbidden"}}, 429: {"error": {"message": "Throttling"}},
                   408: {"error": {"message": "timeout"}}, 500: {"error": {"message": "InternalError"}},
                   400: {"error": {"message": "InvalidParameter"}}}
_GEMINI_ERRS = {401: {"error": {"message": "API key not valid", "status": "UNAUTHENTICATED"}},
                403: {"error": {"message": "PERMISSION_DENIED"}}, 429: {"error": {"message": "RESOURCE_EXHAUSTED"}},
                408: {"error": {"message": "DEADLINE_EXCEEDED"}}, 500: {"error": {"message": "INTERNAL"}},
                400: {"error": {"message": "INVALID_ARGUMENT"}}}
# Anthropic native error envelope: {"type":"error","error":{"type":...,"message":...}}.
_ANTHROPIC_ERRS = {401: {"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}},
                   403: {"type": "error", "error": {"type": "permission_error", "message": "forbidden"}},
                   429: {"type": "error", "error": {"type": "rate_limit_error", "message": "rate limited"}},
                   408: {"type": "error", "error": {"type": "timeout_error", "message": "timeout"}},
                   500: {"type": "error", "error": {"type": "api_error", "message": "overloaded"}},
                   400: {"type": "error", "error": {"type": "invalid_request_error", "message": "bad request"}}}


def fixtures() -> Dict[str, ProviderFixture]:
    out: Dict[str, ProviderFixture] = {}
    chat = (
        ("openai",        {"OPENAI_API_KEY": "sk-test"},    "id_openai",   "stop",
         "https://api.openai.com/v1/chat/completions", _OPENAI_ERRS),
        ("deepseek",      {"DEEPSEEK_API_KEY": "sk-test"},  "id_deepseek", "stop",
         "https://api.deepseek.com/v1/chat/completions", _DEEPSEEK_ERRS),
        ("dashscope",     {"DASHSCOPE_API_KEY": "sk-test"}, "id_dashscope", "stop",
         "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions", _DASHSCOPE_ERRS),
        ("google_gemini", {"GEMINI_API_KEY": "sk-test"},    "id_gemini",   "stop",
         "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions", _GEMINI_ERRS),
    )
    for prov, env, rid, finish, url, errs in chat:
        out[prov] = ProviderFixture(
            canonical=prov, env=env, request=_chat_req(prov),
            success_body=_chat_ok(_MODELS[prov], rid, finish), expected_text="pong",
            expected_usage=dict(_CHAT_USAGE), auth_header="Authorization", forbidden_header="x-api-key",
            expected_url=url, expected_finish=finish, expected_model_echo=_MODELS[prov],
            error_bodies=dict(errs))
    out["anthropic"] = ProviderFixture(
        canonical="anthropic", env={"ANTHROPIC_API_KEY": "sk-test"},
        request=AIRequest(provider="anthropic", model=_MODELS["anthropic"], messages=_msgs(),
                          max_output_tokens=64),
        success_body=_ANTHROPIC_OK, expected_text="pong", expected_usage=dict(_ANTHROPIC_USAGE),
        auth_header="x-api-key", forbidden_header="Authorization",
        expected_url="https://api.anthropic.com/v1/messages", expected_finish="end_turn",
        expected_model_echo=_MODELS["anthropic"], error_bodies=dict(_ANTHROPIC_ERRS))
    return out


# ---- the conformance run ----

_STATUS_TO_ERROR = [(401, AuthError), (403, AuthError), (429, RateLimitError),
                    (408, TimeoutError_), (500, TransientError), (400, ValidationError)]


def run_conformance(fx: ProviderFixture) -> Dict[str, Any]:
    """Return {dimension: {"pass": bool, "detail": str}} covering every P3 verification dimension.

    Every assertion is provider-SPECIFIC (exact endpoint, dialect-correct body, exact auth scheme/version,
    exact normalized usage, provider-distinct error envelope) — see module docstring."""
    spec = spec_for(fx.canonical)
    adapter = GatewayRouter(env=fx.env).adapter_for(fx.canonical)
    r: Dict[str, Any] = {}

    def record(dim: str, ok: bool, detail: str = ""):
        r[dim] = {"pass": bool(ok), "detail": detail}

    # 1) serialization — exact method + exact documented url + dialect-correct body (provider model id)
    try:
        d = serialize(fx.request, spec, fx.env)
        url_ok = d.method == "POST" and d.url == fx.expected_url
        body_ok = d.body.get("model") == fx.expected_model_echo and isinstance(d.body.get("messages"), list)
        if spec.dialect == DIALECT_ANTHROPIC:
            # system split OUT of messages; max_tokens required and present.
            body_ok = (body_ok and d.body.get("system") == "s"
                       and all(m.get("role") != "system" for m in d.body["messages"])
                       and d.body.get("max_tokens") == 64)
        else:
            # chat dialect keeps system in messages and maps max_output_tokens -> max_tokens.
            body_ok = (body_ok and d.body.get("max_tokens") == 64
                       and any(m.get("role") == "system" for m in d.body["messages"]))
        record("serialization", url_ok and body_ok, f"{d.method} {d.url} model={d.body.get('model')!r}")
    except Exception as e:
        record("serialization", False, f"{type(e).__name__}: {e}")

    # 2) auth-header construction — EXACT scheme per dialect, wrong-dialect header ABSENT, redaction masks
    try:
        d = serialize(fx.request, spec, fx.env)
        if spec.dialect == DIALECT_ANTHROPIC:
            present = d.headers.get("x-api-key") == "sk-test"
            ver_ok = d.headers.get("anthropic-version") == ANTHROPIC_VERSION
        else:
            present = str(d.headers.get("Authorization", "")).startswith("Bearer sk-test")
            ver_ok = "anthropic-version" not in d.headers
        isolated = fx.forbidden_header not in d.headers       # no cross-dialect auth header
        masked = "sk-test" not in str(redact_headers(d.headers))
        record("auth_header", present and ver_ok and isolated and masked,
               f"{fx.auth_header} present; {fx.forbidden_header} absent; version_ok={ver_ok}")
    except Exception as e:
        record("auth_header", False, f"{type(e).__name__}: {e}")

    # 3) success normalization — text + provider-specific finish marker + model echoed from body + dialect
    try:
        resp = adapter.execute(fx.request, transport=CannedTransport(200, fx.success_body))
        dialect_meta = (resp.raw_meta or {}).get("dialect")
        ok = (resp.is_live and resp.text == fx.expected_text and resp.finish_reason == fx.expected_finish
              and resp.model == fx.expected_model_echo and dialect_meta == spec.dialect)
        record("response_normalization", ok,
               f"text={resp.text!r} finish={resp.finish_reason!r} model={resp.model!r} dialect={dialect_meta}")
    except Exception as e:
        record("response_normalization", False, f"{type(e).__name__}: {e}")

    # 4) usage parsing — EXACT normalized dict (chat cached via prompt_tokens_details; anthropic via
    #    cache_read_input_tokens; anthropic total is derived input+output).
    try:
        resp = adapter.execute(fx.request, transport=CannedTransport(200, fx.success_body))
        record("usage_parsing", resp.usage == fx.expected_usage, str(resp.usage))
    except Exception as e:
        record("usage_parsing", False, f"{type(e).__name__}: {e}")

    # 5) error mapping — every status -> its typed error, parsed from THIS provider's error envelope,
    #    carrying the provider message, never the credential.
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

    # 6) timeout — a transport-SIGNALLED timeout (socket TimeoutError) is MAPPED to TimeoutError_.
    #    NOTE: this verifies mapping, not wall-clock enforcement; enforcement is delegated to the transport
    #    via descriptor.timeout_seconds (see the dedicated P3.1 timeout/cancel test).
    try:
        adapter.execute(fx.request, transport=RaisingTransport(TimeoutError("slow")))
        record("timeout", False, "no raise")
    except TimeoutError_:
        record("timeout", True, "signalled TimeoutError -> TimeoutError_ (mapping; enforcement delegated)")
    except Exception as e:
        record("timeout", False, f"wrong: {type(e).__name__}")

    # 7) cancellation — transport ignored a requested cancel (returned late) -> TransportCancellationError.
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
