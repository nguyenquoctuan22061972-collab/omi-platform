"""AFFOS-VRE-001 — Resolution-time SSRF guard for the LIVE outbound transport (Stage D hardening).

`asset_policy.validate_asset_url` is a STATIC check (scheme + literal-IP/internal-name policy). It cannot
catch a hostname that *resolves* to an internal address, nor DNS rebinding. Before any live fetch the
transport must ALSO:
  * resolve every hostname and reject any resolved IP that is private / loopback / link-local / reserved /
    multicast / unspecified (same policy as the static gate, applied to the resolved address);
  * pin the verified address set so the socket connects to a checked IP (defeats DNS rebinding); and
  * revalidate every redirect Location against the same gate, or refuse redirects entirely.

This module is PURE: the resolver is injectable (default socket.getaddrinfo), so tests never hit the
network and no live call happens in committed code.
"""
from __future__ import annotations

import ipaddress
import socket
from typing import Callable, List
from urllib.parse import urlsplit

from .asset_policy import _ip_is_blocked, validate_asset_url
from .errors import ValidationError

Resolver = Callable[..., list]


def resolve_public_ips(host: str, *, resolver: Resolver = socket.getaddrinfo) -> List[str]:
    """Resolve `host` and return its pinned IPs, or raise ValidationError if ANY resolved IP is internal."""
    if not isinstance(host, str) or not host:
        raise ValidationError(f"host must be a non-empty string: {host!r}")
    try:
        infos = resolver(host, None)
    except Exception as e:                       # DNS failure is a hard refusal (fail closed)
        raise ValidationError(f"DNS resolution failed for {host!r}: {type(e).__name__}") from None
    ips: List[str] = []
    for info in infos:
        sockaddr = info[4] if len(info) >= 5 else None
        if not sockaddr:
            continue
        try:
            ip = ipaddress.ip_address(sockaddr[0])
        except ValueError:
            raise ValidationError(f"host {host!r} resolved to a non-IP address {sockaddr[0]!r}") from None
        if _ip_is_blocked(ip):
            raise ValidationError(
                f"host {host!r} resolves to a private/internal address {ip} — refused (SSRF guard)")
        ips.append(str(ip))
    if not ips:
        raise ValidationError(f"host {host!r} did not resolve to any address")
    return ips


def assert_fetchable(url: str, *, allow_http: bool = False,
                     resolver: Resolver = socket.getaddrinfo) -> List[str]:
    """Static policy + resolution-time check for a URL about to be fetched live. Returns pinned IPs."""
    validate_asset_url(url, allow_http=allow_http)          # static gate first
    host = urlsplit(url).hostname
    return resolve_public_ips(host, resolver=resolver)      # then resolution-time gate


def assert_redirect_allowed(location: str, *, allow_http: bool = False,
                            resolver: Resolver = socket.getaddrinfo) -> List[str]:
    """A redirect target must pass the SAME gate as the original URL (or the transport must refuse it)."""
    return assert_fetchable(location, allow_http=allow_http, resolver=resolver)
