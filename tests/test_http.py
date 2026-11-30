import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scandl import http as http_mod
from scandl.errors import NetworkError
from scandl.http import make_client, proxies_for
from scandl.types import ProxyMode, ProxySetting

NONE = ProxySetting(ProxyMode.NONE, "")


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - http.server API
        known = self.path == "/ok"
        body = b"hello:" + (self.headers.get("X-Probe") or "").encode() if known else b"missing"
        self.send_response(200 if known else 404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture
def server() -> Iterator[str]:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=5)


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_proxy_mapping_none_custom_system(monkeypatch: pytest.MonkeyPatch) -> None:
    custom = ProxySetting(ProxyMode.CUSTOM, "http://127.0.0.1:10809")
    assert proxies_for(NONE) == {}
    assert proxies_for(custom) == {"http": custom.url, "https": custom.url}
    system = ProxySetting(ProxyMode.SYSTEM, "")
    monkeypatch.setattr(http_mod.urllib.request, "getproxies", lambda: {"http": "http://p:1", "https": "http://p:2", "ftp": "x"})
    assert proxies_for(system) == {"http": "http://p:1", "https": "http://p:2"}
    monkeypatch.setattr(http_mod.urllib.request, "getproxies", dict)
    assert proxies_for(system) == {}


def test_status_and_body_pass_through_including_404(server: str) -> None:
    client = make_client(NONE, 10)
    ok = client.get(f"{server}/ok", headers={"X-Probe": "42"})
    assert (ok.status, ok.content) == (200, b"hello:42")
    missing = client.get(f"{server}/nope")
    assert (missing.status, missing.content) == (404, b"missing")


def test_none_mode_ignores_environment_proxy(server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    dead = f"http://127.0.0.1:{_closed_port()}"
    for var in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(var, dead)
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    assert make_client(NONE, 10).get(f"{server}/ok").status == 200


def test_dead_custom_proxy_is_reported_as_proxy_unreachable(server: str) -> None:
    port = _closed_port()
    client = make_client(ProxySetting(ProxyMode.CUSTOM, f"http://127.0.0.1:{port}"), 10)
    with pytest.raises(NetworkError) as info:
        client.get(f"{server}/ok")
    assert "proxy unreachable" in info.value.message
    assert f"127.0.0.1:{port}" in info.value.message


def test_direct_connection_failure_is_network_error_not_proxy() -> None:
    with pytest.raises(NetworkError) as info:
        make_client(NONE, 10).get(f"http://127.0.0.1:{_closed_port()}/")
    assert "proxy unreachable" not in info.value.message
