"""AFFOS-VRE-001 — Asset URL policy (SSRF hard gate). Pure; no DNS resolution, no network.

Before any live provider fetches a user-supplied asset URL, the URL must pass this policy:
  * scheme must be https (http allowed only when explicitly permitted);
  * the host must not be localhost / a loopback / an internal name (.local, .internal, metadata hosts);
  * a LITERAL IP host must not be private, loopback, link-local (incl. the 169.254.169.254 metadata IP),
    reserved, multicast or unspecified.

This is a STATIC gate (no DNS lookup here — resolution-time re-validation of the resolved address is the
live transport's responsibility and remains a hard gate for Stage D; no live call is authorized yet).
A hostname that is not a literal IP is allowed through this static check but MUST still be re-checked
against its resolved address at fetch time by the operator transport before any live fetch.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from .errors import ValidationError

_BLOCKED_HOSTNAMES = frozenset({
    "localhost", "ip6-localhost", "ip6-loopback",
    "metadata", "metadata.google.internal", "metadata.goog",
})
_BLOCKED_SUFFIXES = (".local", ".internal", ".localhost")


def _host_is_blocked_name(host: str) -> bool:
    h = host.lower().rstrip(".")
    if h in _BLOCKED_HOSTNAMES:
        return True
    return any(h.endswith(suf) for suf in _BLOCKED_SUFFIXES)


def _ip_is_blocked(ip: "ipaddress._BaseAddress") -> bool:
    return (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
            or ip.is_multicast or ip.is_unspecified)


def validate_asset_url(url: str, *, allow_http: bool = False) -> None:
    """Raise ValidationError unless `url` is an acceptable, non-internal asset URL (static check)."""
    if not isinstance(url, str) or not url:
        raise ValidationError(f"asset URL must be a non-empty string: {url!r}")
    try:
        parsed = urlsplit(url)
    except ValueError as e:
        raise ValidationError(f"malformed asset URL: {e}") from None
    scheme = (parsed.scheme or "").lower()
    allowed = ("https", "http") if allow_http else ("https",)
    if scheme not in allowed:
        raise ValidationError(f"asset URL scheme must be {'/'.join(allowed)}: {url!r}")
    host = parsed.hostname
    if not host:
        raise ValidationError(f"asset URL has no host: {url!r}")
    if _host_is_blocked_name(host):
        raise ValidationError(f"asset host is an internal/blocked name: {host!r}")
    # Literal IP hosts are checked here; bracketed IPv6 is handled by urlsplit().hostname.
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and _ip_is_blocked(ip):
        raise ValidationError(f"asset host resolves to a private/internal address: {host!r}")
