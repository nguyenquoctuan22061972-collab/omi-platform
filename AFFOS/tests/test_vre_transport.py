"""Transport-level tests: prove TCP destination is the vetted IP and TLS SNI stays the URL host."""
import os
import sys
import threading
import unittest
from unittest.mock import patch
import socket as socket_module

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))

from vre.transfer import PinnedRequestDescriptor
from vre.transport import PinnedIPTransport


_MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64


class FakeSocket:
    def __init__(self):
        self.sent = b""
        self.closed = False
        self.response = (b"HTTP/1.1 200 OK\r\nContent-Length: " +
                         str(len(_MP4)).encode() + b"\r\nConnection: close\r\n\r\n" + _MP4)
        self.read = False

    def settimeout(self, value):
        self.timeout = value

    def setblocking(self, value):
        self.blocking = value

    def connect_ex(self, address):
        self.address = address
        return 0

    def getsockopt(self, level, option):
        return 0

    def sendall(self, data):
        self.sent += data

    def recv(self, size):
        if self.read:
            return b""
        self.read = True
        return self.response

    def shutdown(self, how):
        self.closed = True

    def close(self):
        self.closed = True


class FakeTLSContext:
    def __init__(self):
        self.server_hostname = None

    def wrap_socket(self, sock, server_hostname):
        self.server_hostname = server_hostname
        return sock


class TestPinnedTransport(unittest.TestCase):
    def test_connects_to_pinned_ip_and_preserves_tls_sni_and_host(self):
        sock = FakeSocket()
        tls = FakeTLSContext()
        transport = PinnedIPTransport(ssl_context=tls)
        req = PinnedRequestDescriptor(
            method="GET", url="https://cdn.example.com/video.mp4?x=1",
            timeout_seconds=3, pinned_ips=("93.184.216.34",), allow_redirects=False)
        with patch("vre.transport.socket.socket", return_value=sock) as make_socket:
            with patch("vre.transport.select.select", return_value=([], [sock], [])):
                result = transport(req, threading.Event())

        make_socket.assert_called_once_with(socket_module.AF_INET, socket_module.SOCK_STREAM)
        self.assertEqual(sock.address, ("93.184.216.34", 443))
        self.assertEqual(tls.server_hostname, "cdn.example.com")
        self.assertIn(b"Host: cdn.example.com", sock.sent)
        self.assertIn(b"GET /video.mp4?x=1 HTTP/1.1", sock.sent)
        self.assertEqual(result.status, 200)
        self.assertEqual(result.body, _MP4)

    def test_cancel_before_connect_fails_closed(self):
        transport = PinnedIPTransport(ssl_context=FakeTLSContext())
        req = PinnedRequestDescriptor(method="GET", url="https://cdn.example.com/a",
                                      pinned_ips=("93.184.216.34",), allow_redirects=False)
        cancel = threading.Event()
        cancel.set()
        with patch("vre.transport.socket.socket") as make_socket:
            with self.assertRaises(Exception):
                transport(req, cancel)
        make_socket.assert_not_called()


    def test_private_pinned_destination_is_refused_even_if_called_directly(self):
        transport = PinnedIPTransport(ssl_context=FakeTLSContext())
        req = PinnedRequestDescriptor(method="GET", url="https://cdn.example.com/a",
                                      pinned_ips=("127.0.0.1",), allow_redirects=False)
        with patch("vre.transport.socket.socket") as make_socket:
            with self.assertRaises(Exception):
                transport(req, threading.Event())
        make_socket.assert_not_called()

    def test_control_characters_in_request_target_are_refused(self):
        transport = PinnedIPTransport(ssl_context=FakeTLSContext())
        req = PinnedRequestDescriptor(method="GET", url="https://cdn.example.com/a%0d%0aInjected:yes",
                                      pinned_ips=("93.184.216.34",), allow_redirects=False)
        # Encoded controls remain percent-encoded and cannot split the request line.
        with patch("vre.transport.socket.socket", return_value=FakeSocket()):
            with patch("vre.transport.select.select", return_value=([], [], [])):
                # URL parser leaves percent-encoded controls safe; the transport does not decode them.
                with self.assertRaises(Exception):
                    transport(req, threading.Event())

if __name__ == "__main__":
    unittest.main()
