"""AFFOS-VRE-001 — Provider-neutral rendering contract. Pure declarations; no DB, no network, no mutation.

Single source of truth for:
  * CAPABILITIES — the render operations any provider must offer.
  * HONESTY MODES — how output is labelled (MOCK | DRY-RUN | LIVE). "VERIFIED"/"REAL" are NOT here — a
    mock/dry-run artifact is NEVER labelled verified, and subtitle/voice accuracy is UNVERIFIED until it
    is measured in a POC (Stage D). This is a drift guard, asserted at import time.
  * RenderSpec / RenderJob / Artifact / RenderEvent — the data the contract exchanges.
  * RenderProvider protocol — the duck-typed interface the mock and the (inert) live providers satisfy.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Protocol, runtime_checkable

# ---- capabilities -------------------------------------------------------------------
SUBMIT = "submit"
POLL = "poll"
FETCH = "fetch"
CANCEL = "cancel"
VERIFY_WEBHOOK = "verify_webhook"
CAPABILITIES: List[str] = [SUBMIT, POLL, FETCH, CANCEL, VERIFY_WEBHOOK]

# ---- honesty modes ------------------------------------------------------------------
MOCK = "MOCK"          # offline deterministic provider — synthetic artifact, zero cost
DRY_RUN = "DRY-RUN"    # wiring proof, no live call
LIVE = "LIVE"          # real provider transport + creds (call attempted/made)
MODES = (MOCK, DRY_RUN, LIVE)
# "VERIFIED"/"REAL" are intentionally NOT modes: a render output is never self-declared verified; any
# quality/accuracy claim (incl. Vietnamese subtitle timing) must come from measured POC evidence.
assert "VERIFIED" not in MODES and "REAL" not in MODES, "render output must never self-declare verified"

# ---- render lifecycle states --------------------------------------------------------
QUEUED = "queued"
RENDERING = "rendering"
SUCCEEDED = "succeeded"
FAILED = "failed"
CANCELLED = "cancelled"
STATES = (QUEUED, RENDERING, SUCCEEDED, FAILED, CANCELLED)
TERMINAL_STATES = (SUCCEEDED, FAILED, CANCELLED)

ASPECT_RATIOS = ("9:16", "16:9", "1:1", "4:5")
SUBTITLE_SOURCES = ("transcription", "provided")


@dataclass(frozen=True)
class SubtitleSpec:
    """Subtitle request. Vietnamese timing/accuracy is a QUALITY claim — never asserted from a mock."""
    enabled: bool = False
    language: str = "vi-VN"
    source: str = "transcription"     # "transcription" | "provided"
    provided_text: Optional[str] = None


@dataclass(frozen=True)
class RenderSpec:
    """A render request. Provider-neutral: `template_id` + `variables` map onto the provider's template.

    `idempotency_key` makes a resubmission return the SAME job rather than creating a duplicate render.
    """
    template_id: str
    variables: Dict[str, object] = field(default_factory=dict)
    aspect_ratio: str = "9:16"
    duration_s: Optional[float] = None
    assets: List[str] = field(default_factory=list)       # asset URLs to composite (validated separately)
    subtitles: SubtitleSpec = field(default_factory=SubtitleSpec)
    output_format: str = "mp4"
    market: str = "VN"
    idempotency_key: str = ""

    def with_key(self) -> "RenderSpec":
        """Return a copy with a stable idempotency_key derived from the spec, if none was supplied."""
        if self.idempotency_key:
            return self
        return RenderSpec(**{**asdict(self), "subtitles": self.subtitles,
                             "idempotency_key": compute_idempotency_key(self)})

    def validate(self) -> None:
        """Type-safe validation. Every malformed shape raises ValidationError (never TypeError/
        AttributeError), so the API boundary can always map a bad request to 400, not 500."""
        import math

        from .asset_policy import validate_asset_url
        from .errors import ValidationError
        if not isinstance(self.template_id, str) or not self.template_id:
            raise ValidationError("template_id is required (non-empty string)")
        if self.aspect_ratio not in ASPECT_RATIOS:
            raise ValidationError(f"unsupported aspect_ratio: {self.aspect_ratio!r}")
        if self.duration_s is not None:
            if isinstance(self.duration_s, bool) or not isinstance(self.duration_s, (int, float)):
                raise ValidationError(f"duration_s must be a number: {self.duration_s!r}")
            if not math.isfinite(self.duration_s):
                raise ValidationError(f"duration_s must be finite: {self.duration_s!r}")
            if self.duration_s <= 0 or self.duration_s > 3600:
                raise ValidationError(f"duration_s out of bounds (0,3600]: {self.duration_s!r}")
        if not isinstance(self.variables, dict):
            raise ValidationError("variables must be an object/dict")
        if not isinstance(self.assets, (list, tuple)):
            raise ValidationError("assets must be a list")
        if not isinstance(self.subtitles, SubtitleSpec):
            raise ValidationError("subtitles must be a SubtitleSpec")
        st = self.subtitles
        if not isinstance(st.enabled, bool):
            raise ValidationError("subtitles.enabled must be a boolean")
        if not isinstance(st.language, str) or not st.language:
            raise ValidationError("subtitles.language must be a non-empty string")
        if not isinstance(st.source, str) or st.source not in SUBTITLE_SOURCES:
            raise ValidationError(f"subtitles.source must be one of {list(SUBTITLE_SOURCES)}")
        if st.provided_text is not None and not isinstance(st.provided_text, str):
            raise ValidationError("subtitles.provided_text must be a string")
        if not isinstance(self.output_format, str) or not self.output_format:
            raise ValidationError("output_format must be a non-empty string")
        for url in self.assets:
            validate_asset_url(url)        # SSRF hard gate (scheme + internal-host/IP policy)


@dataclass(frozen=True)
class RenderJob:
    """A submitted render. `cost_meta`/`usage` carry provider usage/cost metadata for the ledger."""
    job_id: str
    provider: str
    status: str
    idempotency_key: str
    mode: str = MOCK
    submitted_at: str = ""
    progress: float = 0.0
    usage: Dict[str, object] = field(default_factory=dict)
    cost_meta: Dict[str, object] = field(default_factory=dict)
    error: Optional[str] = None


@dataclass(frozen=True)
class Artifact:
    """A rendered output. `is_mock=True` for the offline mock provider; `verified` is never set true here."""
    job_id: str
    url: str
    width: int
    height: int
    duration_s: float
    bytes: int
    checksum: str = ""
    is_mock: bool = True
    stored_ref: Optional[str] = None          # where AFFOS persisted it (storage.py), if any


@dataclass(frozen=True)
class RenderEvent:
    """A verified render-completion webhook event (produced only AFTER signature verification)."""
    job_id: str
    status: str
    provider: str
    artifact_url: Optional[str] = None
    raw: Dict[str, object] = field(default_factory=dict)


@runtime_checkable
class RenderProvider(Protocol):
    """Both the mock and the (inert) live provider satisfy this."""
    name: str
    def mode(self) -> str: ...
    def submit(self, spec: RenderSpec) -> RenderJob: ...
    def poll(self, job_id: str) -> RenderJob: ...
    def fetch_artifact(self, job_id: str) -> Artifact: ...
    def cancel(self, job_id: str) -> RenderJob: ...


def compute_idempotency_key(spec: RenderSpec) -> str:
    """Stable sha256 over the normalized spec (excluding any pre-set key)."""
    payload = {
        "template_id": spec.template_id,
        "variables": spec.variables,
        "aspect_ratio": spec.aspect_ratio,
        "duration_s": spec.duration_s,
        "assets": sorted(spec.assets),
        "subtitles": asdict(spec.subtitles),
        "output_format": spec.output_format,
        "market": spec.market,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return "idem_" + hashlib.sha256(blob).hexdigest()[:24]


def verify_contract(provider: RenderProvider) -> Dict:
    """Static contract check: all capability methods present + callable, mode valid."""
    methods = (SUBMIT, POLL, FETCH.replace("fetch", "fetch_artifact"), CANCEL)
    required = ["submit", "poll", "fetch_artifact", "cancel", "mode"]
    missing = [m for m in required if not callable(getattr(provider, m, None))]
    m = provider.mode() if callable(getattr(provider, "mode", None)) else None
    return {"name": getattr(provider, "name", "?"), "mode": m,
            "mode_valid": m in MODES, "missing": missing,
            "contract_ok": (not missing) and (m in MODES)}
