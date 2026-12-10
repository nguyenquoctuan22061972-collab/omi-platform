"""AFFOS-VRE-001 — Offline deterministic mock render provider. Zero cost, no network.

Produces a deterministic job lifecycle and test artifact metadata so the whole VRE workflow can be
exercised end-to-end without any provider account or paid render. Every artifact is stamped
`is_mock=True` and mode MOCK — never labelled verified.

Determinism:
  * submit(spec) is idempotent on spec.idempotency_key — resubmitting returns the SAME job.
  * A fresh job starts QUEUED; each poll advances QUEUED -> RENDERING -> SUCCEEDED (configurable steps).
  * A template_id beginning with "fail:" drives a deterministic FAILED terminal state (failure tests).
  * cancel() moves a non-terminal job to CANCELLED.
Artifact dimensions follow the aspect ratio; duration follows spec.duration_s (default 15s).
"""
from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Dict

from . import contracts
from .contracts import Artifact, RenderJob, RenderSpec
from .errors import ValidationError

_ASPECT_DIMS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class _JobState:
    __slots__ = ("job_id", "spec", "state", "polls")

    def __init__(self, job_id: str, spec: RenderSpec):
        self.job_id = job_id
        self.spec = spec
        self.state = contracts.QUEUED
        self.polls = 0


class MockRenderProvider:
    """Deterministic, offline render provider satisfying the RenderProvider contract."""

    name = "mock"

    def __init__(self, *, steps_to_complete: int = 1):
        # steps_to_complete = how many polls of RENDERING before SUCCEEDED (>=0; 0 => succeed on first poll)
        self._steps = max(0, int(steps_to_complete))
        self._by_id: Dict[str, _JobState] = {}
        self._by_key: Dict[str, str] = {}

    def mode(self) -> str:
        return contracts.MOCK

    # ---- lifecycle ----
    def submit(self, spec: RenderSpec) -> RenderJob:
        spec = spec.with_key()
        spec.validate()
        # Idempotent: a known key returns the existing job unchanged.
        existing = self._by_key.get(spec.idempotency_key)
        if existing is not None:
            return self._job(self._by_id[existing])
        job_id = "vrj_" + uuid.uuid4().hex[:16]
        st = _JobState(job_id, spec)
        if spec.template_id.startswith("fail:"):
            st.state = contracts.QUEUED        # will flip to FAILED on first poll (deterministic)
        self._by_id[job_id] = st
        self._by_key[spec.idempotency_key] = job_id
        return self._job(st)

    def poll(self, job_id: str) -> RenderJob:
        st = self._require(job_id)
        if st.state in contracts.TERMINAL_STATES:
            return self._job(st)
        st.polls += 1
        if st.spec.template_id.startswith("fail:"):
            st.state = contracts.FAILED
        elif st.state == contracts.QUEUED:
            st.state = contracts.RENDERING if self._steps > 0 else contracts.SUCCEEDED
        elif st.state == contracts.RENDERING:
            if st.polls >= self._steps + 1:
                st.state = contracts.SUCCEEDED
        return self._job(st)

    def fetch_artifact(self, job_id: str) -> Artifact:
        st = self._require(job_id)
        if st.state != contracts.SUCCEEDED:
            raise ValidationError(f"artifact not ready: job {job_id} is {st.state!r}")
        w, h = _ASPECT_DIMS.get(st.spec.aspect_ratio, (1080, 1920))
        duration = float(st.spec.duration_s or 15.0)
        seed = hashlib.sha256(job_id.encode()).hexdigest()[:12]
        return Artifact(
            job_id=job_id,
            url=f"mock://vre/artifact/{job_id}.{st.spec.output_format}",
            width=w, height=h, duration_s=duration,
            bytes=int(duration * 500_000),       # deterministic synthetic size
            checksum="mock-" + seed,
            is_mock=True)

    def cancel(self, job_id: str) -> RenderJob:
        st = self._require(job_id)
        if st.state not in contracts.TERMINAL_STATES:
            st.state = contracts.CANCELLED
        return self._job(st)

    # ---- helpers ----
    def _require(self, job_id: str) -> _JobState:
        st = self._by_id.get(job_id)
        if st is None:
            raise ValidationError(f"unknown job_id: {job_id}")
        return st

    def _job(self, st: _JobState) -> RenderJob:
        progress = {contracts.QUEUED: 0.0, contracts.RENDERING: 0.5,
                    contracts.SUCCEEDED: 1.0, contracts.FAILED: 1.0, contracts.CANCELLED: 1.0}[st.state]
        err = "mock deterministic failure" if st.state == contracts.FAILED else None
        return RenderJob(
            job_id=st.job_id, provider=self.name, status=st.state,
            idempotency_key=st.spec.idempotency_key, mode=contracts.MOCK, submitted_at=_now(),
            progress=progress, usage={"render_seconds": float(st.spec.duration_s or 15.0)},
            cost_meta={"estimated_usd": 0.0, "is_mock": True}, error=err)
