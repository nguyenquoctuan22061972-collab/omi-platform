"""AFFOS AI Gateway — provider-specific request serialization (AIG-P2).

Turns a provider-neutral `AIRequest` into a transport-ready `AIRequestDescriptor` (method, url, headers,
body) for each dialect. Pure/offline: builds a dict + header map, performs NO network and imports NO HTTP
client. Auth headers are constructed from the adapter's env-sourced config (no secret literal in code).

Honesty rules (CEO AIG-P2 §4): unsupported features are REFUSED with a typed error, never silently
simulated — streaming and multimodal content are not implemented in P2; the Gemini Vertex-ADC token path
is a documented gap (no google-auth import, no token minted here).
Security: credentials live only in the returned headers handed to the transport; this module never logs,
and `redact_headers()` is provided for any safe diagnostics by callers.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping, Tuple

from .contract import AIRequest
from .errors import ConfigError
from .provider_spec import ProviderSpec, DIALECT_CHAT, DIALECT_ANTHROPIC

_SENSITIVE_HEADERS = ("authorization", "x-api-key", "x-goog-api-key", "api-key")


def redact_headers(headers: Mapping[str, str]) -> Dict[str, str]:
    """Return a copy with credential header values masked — for safe logging by callers (never by us)."""
    out: Dict[str, str] = {}
    for k, v in headers.items():
        out[k] = "***REDACTED***" if k.lower() in _SENSITIVE_HEADERS else v
    return out


def _require_api_key(spec: ProviderSpec, config: Mapping[str, str]) -> str:
    key = config.get(spec.api_key_env, "")
    if not key:
        # Gemini special case: creds may be the Vertex ADC trio (available/configured per P1.2) but P2
        # cannot mint an ADC access token (no google-auth). Report honestly instead of simulating.
        if spec.canonical == "google_gemini":
            raise ConfigError(
                "ai.gemini: Vertex ADC token minting is NOT implemented in AIG-P2 (no google-auth). "
                "Supply an AI-Studio GEMINI_API_KEY for the OpenAI-compatible path, or an operator "
                "access-token transport. This is a documented P2 capability gap.")
        raise ConfigError(f"{spec.canonical}: missing credential env {spec.api_key_env}")
    return key


def _auth_headers(spec: ProviderSpec, config: Mapping[str, str]) -> Dict[str, str]:
    key = _require_api_key(spec, config)
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if spec.auth_scheme == "bearer":
        headers["Authorization"] = "Bearer " + key
    elif spec.auth_scheme == "x-api-key":
        headers["x-api-key"] = key
        if spec.api_version:
            headers["anthropic-version"] = spec.api_version
    else:  # pragma: no cover - guarded by spec table
        raise ConfigError(f"{spec.canonical}: unknown auth scheme {spec.auth_scheme!r}")
    return headers


def _guard_unsupported(req: AIRequest) -> None:
    if req.stream:
        raise ConfigError("streaming responses are not implemented in AIG-P2 (non-streaming only)")
    for m in req.messages:
        if not isinstance(m.get("content"), str):
            raise ConfigError("multimodal / non-text message content is not implemented in AIG-P2")


def _tools_chat(req: AIRequest) -> List[Dict[str, Any]]:
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description, "parameters": dict(t.parameters)}}
            for t in (req.tools or [])]


def _tools_anthropic(req: AIRequest) -> List[Dict[str, Any]]:
    return [{"name": t.name, "description": t.description, "input_schema": dict(t.parameters)}
            for t in (req.tools or [])]


def _serialize_chat(req: AIRequest, spec: ProviderSpec, config: Mapping[str, str]) -> Tuple[Dict, Dict]:
    body: Dict[str, Any] = {"model": req.model, "messages": [dict(m) for m in req.messages]}
    if req.max_output_tokens is not None:
        body["max_tokens"] = req.max_output_tokens
    if req.temperature is not None:
        body["temperature"] = req.temperature
    if req.top_p is not None:
        body["top_p"] = req.top_p
    if req.stop is not None:
        body["stop"] = list(req.stop)
    if req.tools:
        body["tools"] = _tools_chat(req)
    return body, _auth_headers(spec, config)


def _serialize_anthropic(req: AIRequest, spec: ProviderSpec, config: Mapping[str, str]) -> Tuple[Dict, Dict]:
    # Anthropic requires max_tokens and carries system prompts OUTSIDE the messages array — a real
    # protocol difference, surfaced as a distinguishable ConfigError rather than a silent default.
    if req.max_output_tokens is None:
        raise ConfigError("anthropic requires max_output_tokens (no safe default is assumed)")
    system_parts = [m["content"] for m in req.messages if m.get("role") == "system"]
    convo = [dict(m) for m in req.messages if m.get("role") != "system"]
    body: Dict[str, Any] = {"model": req.model, "max_tokens": req.max_output_tokens, "messages": convo}
    if system_parts:
        body["system"] = "\n".join(system_parts)
    if req.temperature is not None:
        body["temperature"] = req.temperature
    if req.top_p is not None:
        body["top_p"] = req.top_p
    if req.stop is not None:
        body["stop_sequences"] = list(req.stop)
    if req.tools:
        body["tools"] = _tools_anthropic(req)
    return body, _auth_headers(spec, config)


def serialize(req: AIRequest, spec: ProviderSpec, config: Mapping[str, str]):
    """Build an AIRequestDescriptor for `req` under `spec`. Raises ConfigError for unsupported features."""
    from .transport import AIRequestDescriptor  # local import keeps module import-light
    _guard_unsupported(req)
    if spec.dialect == DIALECT_CHAT:
        body, headers = _serialize_chat(req, spec, config)
    elif spec.dialect == DIALECT_ANTHROPIC:
        body, headers = _serialize_anthropic(req, spec, config)
    else:  # pragma: no cover - guarded by spec table
        raise ConfigError(f"{spec.canonical}: unknown dialect {spec.dialect!r}")
    return AIRequestDescriptor(method="POST", url=spec.endpoint(config), headers=headers,
                               body=body, timeout_seconds=float(req.timeout_s))
