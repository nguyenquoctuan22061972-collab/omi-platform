"""AFFOS-VRE-001 — Second-provider conformance stub (JSON2Video / Shotstack).

Per Issue #19 scope item 5: a SECOND provider adapter contract + a mock/conformance test, WITHOUT
implementing a paid second provider. This stub proves the provider-neutral contract admits a different
provider: it satisfies the RenderProvider interface in MOCK mode only and refuses any live call. It is
NOT wired into the live registry and performs no network I/O.
"""
from __future__ import annotations

from .contracts import RenderJob, RenderSpec
from .errors import ProviderDisabledError
from .mock_provider import MockRenderProvider

SECOND_PROVIDER_CANDIDATES = ("json2video", "shotstack")


class SecondProviderStub(MockRenderProvider):
    """A contract-conformant stub for a candidate second provider. MOCK only; live is refused."""

    def __init__(self, candidate: str = "json2video", **kw):
        if candidate not in SECOND_PROVIDER_CANDIDATES:
            raise ValueError(f"unknown second-provider candidate: {candidate!r}")
        super().__init__(**kw)
        self.name = candidate
        self._live_allowed = False

    def submit_live(self, spec: RenderSpec) -> RenderJob:
        raise ProviderDisabledError(
            f"{self.name} live not implemented — second provider is contract+conformance only "
            f"(no paid implementation without measured justification + separate approval)")
