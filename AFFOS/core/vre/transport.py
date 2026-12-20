"""Pinned-IP HTTP transport for VRE artifact downloads.

Uses the vetted IP as the TCP destination while retaining the URL hostname for TLS SNI,
certificate hostname verification, and the HTTP Host header. No proxy or redirect handling.
Cancellation closes the active socket from a watcher thread.
"""
from __future__ import annotations

import errno
import ipaddress
import select
import socket
import ssl
import threading
import time
from urllib.parse import urlsplit

from .client import RawHttpResponse
from .errors import ConfigError, ProviderDisabledError, ValidationError
from .asset_policy import _ip_is_blocked


class PinnedIPTransport:
    cancellable = True
    supports_pinned_ip = True
    redirects_disabled = True

    def __init__(self, *, ssl_context=None, connect_timeout: float = 10.0,
                 read_timeout: float = 2.0):
        self.ssl_context = ssl_context or ssl.create_default_context()
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout

    def __call__(self, request, cancel) -> RawHttpResponse:
        if cancel is None or cancel.is_set():
            raise ProviderDisabledError("artifact request cancelled before connect")
        parsed = urlsplit(request.url)
        if parsed.scheme not in ("https", "http") or not parsed.hostname:
            raise ValidationError("pinned transport accepts only absolute HTTP(S) URLs")
        if parsed.username or parsed.password:
            raise ValidationError("userinfo in artifact URL is refused")
        if getattr(request, "allow_redirects", True) is not False:
            raise ConfigError("redirects must be explicitly disabled")
        ips = tuple(getattr(request, "pinned_ips", ()))
        if not ips:
            raise ConfigError("request has no vetted pinned IP destination")
        for ip_text in ips:
            try:
                if _ip_is_blocked(ipaddress.ip_address(ip_text)):
                    raise ValidationError("pinned destination is not a public IP")
            except ValueError:
                raise ValidationError("pinned destination is not a valid IP address") from None
        host = parsed.hostname
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in path):
            raise ValidationError("control characters in artifact request target are refused")
        active = {"socket": None}
        finished = threading.Event()

        def abort_on_cancel():
            while not finished.is_set():
                if cancel.wait(0.05):
                    sock = active.get("socket")
                    if sock is not None:
                        try:
                            sock.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass
                        try:
                            sock.close()
                        except OSError:
                            pass
                    return

        watcher = threading.Thread(target=abort_on_cancel, daemon=True)
        watcher.start()
        deadline = time.monotonic() + float(request.timeout_seconds)
        try:
            # Try only addresses already vetted by netsec.assert_fetchable. Never resolve host here.
            last_error = None
            raw = None
            for ip in ips:
                candidate = None
                if cancel.is_set():
                    raise ProviderDisabledError("artifact request cancelled during connect")
                try:
                    address = ipaddress.ip_address(ip)
                    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
                    candidate = socket.socket(family, socket.SOCK_STREAM)
                    candidate.setblocking(False)
                    active["socket"] = candidate
                    sockaddr = (ip, port, 0, 0) if family == socket.AF_INET6 else (ip, port)
                    result = candidate.connect_ex(sockaddr)
                    if result not in (0, errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY, errno.EINTR):
                        raise OSError(result, "pinned IP connect failed")
                    connect_deadline = min(deadline, time.monotonic() + self.connect_timeout)
                    while result != 0:
                        if cancel.is_set():
                            raise ProviderDisabledError("artifact request cancelled during connect")
                        remaining = connect_deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError("pinned IP connect timed out")
                        _, writable, exceptional = select.select([], [candidate], [candidate],
                                                                  min(0.05, remaining))
                        if exceptional:
                            raise OSError("pinned IP connect failed")
                        if writable:
                            result = candidate.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                            if result:
                                raise OSError(result, "pinned IP connect failed")
                            break
                    candidate.setblocking(True)
                    candidate.settimeout(min(self.read_timeout, max(0.1, deadline - time.monotonic())))
                    raw = candidate
                    break
                except (OSError, TimeoutError) as exc:
                    last_error = exc
                    candidate = active.get("socket")
                    if candidate is not None:
                        try:
                            candidate.close()
                        except OSError:
                            pass
                        active["socket"] = None
            if raw is None:
                raise OSError("could not connect to any vetted IP") from last_error
            raw.settimeout(self.read_timeout)
            if parsed.scheme == "https":
                # server_hostname preserves SNI and certificate hostname validation against the URL host.
                # Defer the TLS handshake until the wrapped socket is published to the
                # cancellation watcher. Otherwise wrap_socket() can block in its implicit
                # handshake while the watcher still holds the now-detached raw socket.
                conn_sock = self.ssl_context.wrap_socket(
                    raw, server_hostname=host, do_handshake_on_connect=False)
                active["socket"] = conn_sock
                conn_sock.settimeout(self.read_timeout)
                conn_sock.do_handshake()
            else:
                conn_sock = raw
            target = f"{host}:{port}"
            if (parsed.scheme == "https" and port == 443) or (parsed.scheme == "http" and port == 80):
                target = host
            lines = [
                f"GET {path} HTTP/1.1",
                f"Host: {target}",
                "Connection: close",
                "Accept: */*",
                "User-Agent: AFFOS-VRE/1.0",
            ]
            wire = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")
            conn_sock.sendall(wire)
            chunks = []
            total = 0
            while True:
                if cancel.is_set():
                    raise ProviderDisabledError("artifact request cancelled while reading")
                if time.monotonic() >= deadline:
                    raise TimeoutError("artifact response timed out")
                try:
                    part = conn_sock.recv(65536)
                except socket.timeout:
                    if cancel.is_set():
                        raise ProviderDisabledError("artifact request cancelled while reading")
                    if time.monotonic() >= deadline:
                        raise TimeoutError("artifact response timed out")
                    continue
                if not part:
                    break
                total += len(part)
                # Header + payload cap; caller applies a stricter body-only cap after parsing.
                if total > 55 * 1024 * 1024:
                    raise ValidationError("HTTP response exceeds transport safety ceiling")
                chunks.append(part)
            raw_response = b"".join(chunks)
            head, sep, body = raw_response.partition(b"\r\n\r\n")
            if not sep:
                raise ValidationError("malformed HTTP response: missing header terminator")
            header_lines = head.split(b"\r\n")
            try:
                status = int(header_lines[0].split(b" ", 2)[1])
            except (IndexError, ValueError):
                raise ValidationError("malformed HTTP status line") from None
            headers = {}
            for line in header_lines[1:]:
                if b":" in line:
                    k, v = line.split(b":", 1)
                    headers[k.strip().lower()] = v.strip().lower()
            if b"transfer-encoding" in headers and b"chunked" in headers[b"transfer-encoding"]:
                body = _decode_chunked(body)
            length = headers.get(b"content-length")
            if length is not None:
                try:
                    expected = int(length)
                except ValueError:
                    raise ValidationError("invalid Content-Length") from None
                if expected < 0 or len(body) != expected:
                    raise ValidationError("truncated or inconsistent HTTP body")
            return RawHttpResponse(status=status, body=body)
        finally:
            finished.set()
            sock = active.get("socket")
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass


def _decode_chunked(data: bytes) -> bytes:
    out = bytearray()
    pos = 0
    while True:
        end = data.find(b"\r\n", pos)
        if end < 0:
            raise ValidationError("malformed chunked response")
        size_text = data[pos:end].split(b";", 1)[0].strip()
        try:
            size = int(size_text, 16)
        except ValueError:
            raise ValidationError("invalid chunk size") from None
        pos = end + 2
        if size == 0:
            return bytes(out)
        if pos + size + 2 > len(data) or data[pos + size:pos + size + 2] != b"\r\n":
            raise ValidationError("truncated chunked response")
        out.extend(data[pos:pos + size])
        pos += size + 2
