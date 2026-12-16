"""AFFOS AI Gateway — unified request/response contract (AIG-P1).

Provider-neutral contract modeled on Chat-Completions semantics (the common dialect; §R2/§7 of the design),
with Anthropic mapped inside its adapter at a later phase. Pure dataclasses — no network, no provider logic.

Design invariants enforced here:
  * `model` is ALWAYS explicit — never a hidden default (a request with an empty model is rejected).
  * `AIResponse.is_live` defaults to False; a mock/dry-run response is NEVER labelled live.
  * Deterministic round-trip: to_dict()/from_dict() are inverse for test verification.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

_VALID_ROLES = ("system", "user", "assistant", "tool")


@dataclass(frozen=True)
class ToolSpec:
    """Unified tool / function-calling schema (provider-neutral)."""
    name: str
    description: str = ""
    parameters: Dict[str, Any] = field(default_factory=dict)  # JSON-schema-shaped

    def __post_init__(self) -> None:
        if not self.name or not isinstance(self.name, str):
            raise ValueError("ToolSpec.name must be a non-empty string")

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "description": self.description,
                "parameters": dict(self.parameters)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ToolSpec":
        return cls(name=d["name"], description=d.get("description", ""),
                   parameters=dict(d.get("parameters", {})))


@dataclass(frozen=True)
class AIRequest:
    """A provider-neutral request. `provider` is a canonical Gateway id (see router.CANONICAL_IDS)."""
    provider: str
    model: str
    messages: List[Dict[str, Any]] = field(default_factory=list)
    tools: Optional[List[ToolSpec]] = None
    stream: bool = False
    max_output_tokens: Optional[int] = None
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    stop: Optional[List[str]] = None
    timeout_s: float = 30.0
    metadata: Dict[str, Any] = field(default_factory=dict)  # {agent_id, workflow_id, run_id} — audit only

    def __post_init__(self) -> None:
        if not self.provider or not isinstance(self.provider, str):
            raise ValueError("AIRequest.provider must be a non-empty canonical id")
        if not self.model or not isinstance(self.model, str):
            raise ValueError("AIRequest.model must be explicit (no hidden default)")
        for m in self.messages:
            if not isinstance(m, dict) or "role" not in m or "content" not in m:
                raise ValueError("each message must be a dict with 'role' and 'content'")
            if m["role"] not in _VALID_ROLES:
                raise ValueError(f"invalid role {m['role']!r}; allowed: {_VALID_ROLES}")

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["tools"] = [t.to_dict() for t in self.tools] if self.tools is not None else None
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AIRequest":
        tools = d.get("tools")
        return cls(
            provider=d["provider"], model=d["model"],
            messages=[dict(m) for m in d.get("messages", [])],
            tools=[ToolSpec.from_dict(t) for t in tools] if tools is not None else None,
            stream=bool(d.get("stream", False)),
            max_output_tokens=d.get("max_output_tokens"),
            temperature=d.get("temperature"), top_p=d.get("top_p"),
            stop=list(d["stop"]) if d.get("stop") is not None else None,
            timeout_s=float(d.get("timeout_s", 30.0)),
            metadata=dict(d.get("metadata", {})),
        )


@dataclass(frozen=True)
class AIResponse:
    """A provider-neutral response. `usage`/`cost` are normalized across providers at the adapter layer."""
    provider: str
    model: str
    text: Optional[str] = None
    tool_calls: Optional[List[Dict[str, Any]]] = None
    parts: Optional[List[Dict[str, Any]]] = None
    finish_reason: Optional[str] = None
    usage: Dict[str, Any] = field(default_factory=dict)   # {input_tokens, output_tokens, total_tokens, cached_input_tokens?}
    cost: Dict[str, Any] = field(default_factory=dict)     # {estimated_usd, actual_usd, source}
    raw_meta: Dict[str, Any] = field(default_factory=dict) # {request_id, provider_latency_ms} — secret-free
    is_live: bool = False                                  # False for dry-run/mock; NEVER label a mock live

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AIResponse":
        return cls(
            provider=d["provider"], model=d["model"],
            text=d.get("text"), tool_calls=d.get("tool_calls"), parts=d.get("parts"),
            finish_reason=d.get("finish_reason"),
            usage=dict(d.get("usage", {})), cost=dict(d.get("cost", {})),
            raw_meta=dict(d.get("raw_meta", {})), is_live=bool(d.get("is_live", False)),
        )
