"""AFFOS AI Gateway — provider response normalization (AIG-P2).

Parses a transport's raw (already-decoded) response body into the AIG-P1 `AIResponse` contract for each
dialect. Pure/offline. A body that does not match the expected shape raises ValidationError — it is
NEVER silently coerced or simulated (CEO AIG-P2 §4). Usage is normalized to the contract's token fields;
costs are left unpriced here (estimated/actual = None, source PROVIDER_REPORTED) — USD pricing is the
AIUsageMeter's concern and real price tables are a later, separately-authorized phase.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from .contract import AIRequest, AIResponse
from .errors import ValidationError
from .provider_spec import ProviderSpec, DIALECT_CHAT, DIALECT_ANTHROPIC

_UNPRICED = {"estimated_usd": None, "actual_usd": None, "source": "PROVIDER_REPORTED"}


def _as_dict(body: Any, provider: str) -> Dict[str, Any]:
    if not isinstance(body, dict):
        raise ValidationError(f"{provider}: response body is not a JSON object")
    return body


def _normalize_chat(body: Dict[str, Any], spec: ProviderSpec, req: AIRequest) -> AIResponse:
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValidationError(f"{spec.canonical}: response has no choices[]")
    choice0 = choices[0] if isinstance(choices[0], dict) else {}
    message = choice0.get("message") if isinstance(choice0.get("message"), dict) else {}
    text = message.get("content")
    tool_calls = message.get("tool_calls") if isinstance(message.get("tool_calls"), list) else None
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") \
        if isinstance(usage.get("prompt_tokens_details"), dict) else None
    norm_usage = {
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "cached_input_tokens": cached,
    }
    return AIResponse(
        provider=req.provider, model=body.get("model") or req.model,
        text=text, tool_calls=tool_calls, finish_reason=choice0.get("finish_reason"),
        usage=norm_usage, cost=dict(_UNPRICED),
        raw_meta={"request_id": body.get("id"), "dialect": DIALECT_CHAT, "provider_latency_ms": None},
        is_live=True,
    )


def _normalize_anthropic(body: Dict[str, Any], spec: ProviderSpec, req: AIRequest) -> AIResponse:
    content = body.get("content")
    if not isinstance(content, list):
        raise ValidationError(f"{spec.canonical}: response has no content[]")
    text_parts: List[str] = [b.get("text", "") for b in content
                             if isinstance(b, dict) and b.get("type") == "text"]
    text = "".join(text_parts) if text_parts else None
    tool_calls = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"] or None
    usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
    inp, out = usage.get("input_tokens"), usage.get("output_tokens")
    total = (inp + out) if isinstance(inp, int) and isinstance(out, int) else None
    norm_usage = {
        "input_tokens": inp, "output_tokens": out, "total_tokens": total,
        "cached_input_tokens": usage.get("cache_read_input_tokens"),
    }
    return AIResponse(
        provider=req.provider, model=body.get("model") or req.model,
        text=text, tool_calls=tool_calls, finish_reason=body.get("stop_reason"),
        usage=norm_usage, cost=dict(_UNPRICED),
        raw_meta={"request_id": body.get("id"), "dialect": DIALECT_ANTHROPIC, "provider_latency_ms": None},
        is_live=True,
    )


def normalize(body: Any, spec: ProviderSpec, req: AIRequest) -> AIResponse:
    b = _as_dict(body, spec.canonical)
    if spec.dialect == DIALECT_CHAT:
        return _normalize_chat(b, spec, req)
    if spec.dialect == DIALECT_ANTHROPIC:
        return _normalize_anthropic(b, spec, req)
    raise ValidationError(f"{spec.canonical}: unknown dialect {spec.dialect!r}")  # pragma: no cover


def extract_error_message(body: Any) -> str:
    """Pull a human-readable, SECRET-FREE message from a provider error body. Never echoes request data."""
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("type") or err.get("code")
            if isinstance(msg, str):
                return msg[:300]
        if isinstance(err, str):
            return err[:300]
        msg = body.get("message")
        if isinstance(msg, str):
            return msg[:300]
    return "unspecified provider error"
