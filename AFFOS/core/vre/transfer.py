"""AFFOS-VRE-001 — Secure artifact transfer: download a completed render, copy into AFFOS storage.

Creatomate's output URL is hosted for only ~30 days, so AFFOS must copy the final artifact into its own
controlled storage. That copy is a LIVE outbound fetch, so it is gated exactly like the render path:
  * INERT without an injected cancellable transport (no network in committed code);
  * the URL passes the resolution-time SSRF guard (netsec.assert_fetchable) before the fetch;
  * the download is bounded in size and time, and the bytes are content-validated (video magic) before
    they are written path-safely via ArtifactStore.

No live call is authorized yet; this is the safety wrapper the operator POC path uses with a real transport.
"""
from __future__ import annotations

import socket
import threading
from typing import Optional

from .client import RawHttpResponse, RequestDescriptor, _is_cancellable
from .errors import ConfigError, ProviderDisabledError, ValidationError, classify_http_status
from .netsec import Resolver, assert_fetchable

_DEFAULT_MAX_BYTES = 50 * 1024 * 1024        # 50 MiB ceiling for a POC sample render
_DEFAULT_TIMEOUT_S = 60.0


def _looks_like_video(data: bytes) -> bool:
    """Cheap magic-byte sniff: MP4/MOV ('ftyp' box), WebM/Matroska (EBML), or MPEG-TS. Defensive only."""
    if len(data) < 12:
        return False
    if data[4:8] == b"ftyp":                          # ISO-BMFF (mp4/mov/m4v)
        return True
    if data[:4] == b"\x1aE\xdf\xa3":                  # EBML (webm/mkv)
        return True
    if data[:1] == b"\x47":                           # MPEG-TS sync byte
        return True
    return False


def download_artifact(url: str, transport, *, resolver: Resolver = socket.getaddrinfo,
                      max_bytes: int = _DEFAULT_MAX_BYTES, timeout_seconds: float = _DEFAULT_TIMEOUT_S,
                      allow_http: bool = False, cancel: Optional[threading.Event] = None) -> bytes:
    """Fetch a render artifact over the injected transport, SSRF-checked, size/time-bounded, content-sniffed.

    Returns the raw bytes. Raises ProviderDisabledError when inert (no transport), ConfigError for a
    non-cancellable transport, ValidationError for an unsafe URL / oversized / non-video body.
    """
    if transport is None:
        raise ProviderDisabledError(
            "artifact transfer is inert — no transport injected (awaiting operator wiring + POC approval)")
    if not _is_cancellable(transport):
        raise ConfigError("artifact transport does not declare cancellable=True — refused for live fetch")
    # Resolution-time SSRF gate (static policy + resolved-IP policy); DNS rebinding is refused here.
    assert_fetchable(url, allow_http=allow_http, resolver=resolver)
    req = RequestDescriptor(method="GET", url=url, timeout_seconds=timeout_seconds)
    resp: RawHttpResponse = transport(req, cancel or threading.Event())
    if resp.status >= 400:
        raise classify_http_status(resp.status)(f"HTTP {resp.status} downloading artifact", status=resp.status)
    data = resp.body
    if not isinstance(data, (bytes, bytearray)):
        raise ValidationError("artifact transport must return raw bytes for a download")
    data = bytes(data)
    if len(data) > max_bytes:
        raise ValidationError(f"artifact exceeds max_bytes ({len(data)} > {max_bytes})")
    if not _looks_like_video(data):
        raise ValidationError("artifact content failed media validation (not a recognized video container)")
    return data


def download_and_store(url, transport, store, artifact, *, resolver: Resolver = socket.getaddrinfo,
                       max_bytes: int = _DEFAULT_MAX_BYTES, timeout_seconds: float = _DEFAULT_TIMEOUT_S,
                       allow_http: bool = False):
    """Download the artifact and persist its bytes + descriptor via ArtifactStore (path-safe). Returns the
    stored Artifact (with stored_ref and byte count). Inert without a transport."""
    data = download_artifact(url, transport, resolver=resolver, max_bytes=max_bytes,
                             timeout_seconds=timeout_seconds, allow_http=allow_http)
    return store.persist_bytes(artifact, data)
