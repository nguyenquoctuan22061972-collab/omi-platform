"""AFFOS-VRE-001 — Secure artifact transfer: download a completed render, copy into AFFOS storage.

The injected transport MUST advertise supports_pinned_ip=True and redirects_disabled=True.
The verified DNS answer is passed as pinned_ips on the request; a transport that cannot bind
the socket destination to one of those IPs while preserving the original Host/TLS SNI is refused.
Redirects are disabled at the transport boundary and any 3xx response is rejected here.
"""
from __future__ import annotations

import socket
import threading
from dataclasses import dataclass
from typing import Optional, Tuple

from .client import RawHttpResponse, RequestDescriptor, _is_cancellable
from .errors import ConfigError, ProviderDisabledError, ValidationError, classify_http_status
from .netsec import Resolver, assert_fetchable

_DEFAULT_MAX_BYTES = 50 * 1024 * 1024
_DEFAULT_TIMEOUT_S = 60.0


@dataclass(frozen=True)
class PinnedRequestDescriptor(RequestDescriptor):
    """Request carrying the exact vetted destination IP set; hostname remains for Host and TLS SNI."""
    pinned_ips: Tuple[str, ...] = ()
    allow_redirects: bool = False


def _looks_like_video(data: bytes) -> bool:
    if len(data) < 12:
        return False
    if data[4:8] == b"ftyp":
        return True
    if data[:4] == b"\\x1aE\\xdf\\xa3":
        return True
    if data[:1] == b"\\x47":
        return True
    return False


def download_artifact(url: str, transport, *, resolver: Resolver = socket.getaddrinfo,
                      max_bytes: int = _DEFAULT_MAX_BYTES, timeout_seconds: float = _DEFAULT_TIMEOUT_S,
                      allow_http: bool = False, cancel: Optional[threading.Event] = None) -> bytes:
    """Fetch only through a cancellable, IP-pinning, no-redirect transport; return validated video bytes."""
    if transport is None:
        raise ProviderDisabledError(
            "artifact transfer is inert — no transport injected (awaiting operator wiring + POC approval)")
    if not _is_cancellable(transport):
        raise ConfigError("artifact transport does not declare cancellable=True — refused for live fetch")
    if getattr(transport, "supports_pinned_ip", False) is not True:
        raise ConfigError("artifact transport must guarantee socket-level pinned-IP routing — refused")
    if getattr(transport, "redirects_disabled", False) is not True:
        raise ConfigError("artifact transport must disable redirects — refused")

    # Fail closed: resolve once, reject ANY non-public answer, and pass that exact set to the transport.
    pinned_ips = tuple(assert_fetchable(url, allow_http=allow_http, resolver=resolver))
    req = PinnedRequestDescriptor(method="GET", url=url, timeout_seconds=timeout_seconds,
                                  pinned_ips=pinned_ips, allow_redirects=False)
    resp: RawHttpResponse = transport(req, cancel or threading.Event())
    # Never follow a redirect implicitly. Any redirect requires a separate, explicitly revalidated request.
    if 300 <= resp.status < 400:
        raise ValidationError(f"artifact redirects are disabled; HTTP {resp.status} refused")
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
    """Download and persist validated bytes + descriptor via ArtifactStore (path-safe)."""
    data = download_artifact(url, transport, resolver=resolver, max_bytes=max_bytes,
                             timeout_seconds=timeout_seconds, allow_http=allow_http)
    return store.persist_bytes(artifact, data)
