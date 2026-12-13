"""WebSocket side of the HTTP client, against a minimal stdlib WebSocket server on localhost."""

import base64
import hashlib
import socket
import socketserver
import threading
from collections.abc import Iterator

import pytest

from scandl.errors import NetworkError
from scandl.http import make_client
from scandl.types import ProxyMode, ProxySetting

NONE = ProxySetting(ProxyMode.NONE, "")
_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _frame(text: str) -> bytes:
    payload = text.encode()
    if len(payload) < 126:
        return bytes([0x81, len(payload)]) + payload
    return bytes([0x81, 126]) + len(payload).to_bytes(2, "big") + payload


def _read_frame(sock: socket.socket) -> str:
    head = sock.recv(2)
    length = head[1] & 0x7F
    if length == 126:
        length = int.from_bytes(sock.recv(2), "big")
    mask = sock.recv(4)
    data = b""
    while len(data) < length:
        data += sock.recv(length - len(data))
    return bytes(b ^ mask[i % 4] for i, b in enumerate(data)).decode()


class _Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        request = b""
        while b"\r\n\r\n" not in request:
            request += self.request.recv(1024)
        key = next(line.split(":", 1)[1].strip() for line in request.decode().split("\r\n")
                   if line.lower().startswith("sec-websocket-key"))
        accept = base64.b64encode(hashlib.sha1((key + _GUID).encode()).digest()).decode()
        self.request.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                              f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode())
        self.request.sendall(_frame("hello"))
        received = _read_frame(self.request)
        self.server.received.append(received)
        for reply in self.server.replies:
            self.request.sendall(_frame(reply.replace("{echo}", received)))
        self.request.sendall(bytes([0x88, 0]))


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.received: list[str] = []
        self.replies: list[str] = []


@pytest.fixture
def ws_server() -> Iterator[_Server]:
    server = _Server()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_exchange_sends_the_message_and_returns_the_first_accepted_reply(ws_server: _Server) -> None:
    ws_server.replies = ["progress 1", "progress 2", "done: {echo}", "too late"]
    url = f"ws://127.0.0.1:{ws_server.server_address[1]}/blackbox/ws"
    reply = make_client(NONE, 10).exchange(url, "convert me", lambda m: m.startswith("done"))
    assert reply == "done: convert me"
    assert ws_server.received == ["convert me"]


def test_exchange_without_an_accepted_reply_is_a_network_error(ws_server: _Server) -> None:
    ws_server.replies = ["progress 1"]
    url = f"ws://127.0.0.1:{ws_server.server_address[1]}/blackbox/ws"
    with pytest.raises(NetworkError):
        make_client(NONE, 5).exchange(url, "convert me", lambda m: m.startswith("done"))
