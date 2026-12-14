import socket
import threading
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from scandl import http as http_mod
from scandl.errors import NetworkError
from scandl.http import make_client, proxies_for
from scandl.sessions import find_session
from scandl.types import ProxyMode, ProxySetting, SiteSession

NONE = ProxySetting(ProxyMode.NONE, "")
BROWSER_UA = "BrowserUA/1.0 (test)"
COOKIES = {"cf_clearance": "secret-clearance", "theme": "dark"}
COOKIE_HEADER = "cf_clearance=secret-clearance; theme=dark"


@dataclass(frozen=True, slots=True)
class _Seen:
    host: str
    path: str
    cookie: str | None
    user_agent: str | None
    peer: int


class _Server(ThreadingHTTPServer):
    request_queue_size = 64

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.seen: list[_Seen] = []
        self.lock = threading.Lock()

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        srv = self.server
        assert isinstance(srv, _Server)
        seen = _Seen(
            self.headers.get("Host") or "",
            self.path,
            self.headers.get("Cookie"),
            self.headers.get("User-Agent"),
            self.client_address[1],
        )
        with srv.lock:
            srv.seen.append(seen)
        redirects = {
            "/to-localhost": f"http://localhost:{srv.port}/ok",
            "/to-same": "/ok",
            "/loop": "/loop",
        }
        if self.path in redirects:
            self._reply(302, b"", redirects[self.path])
        elif self.path == "/set":
            self.send_response(200)
            self.send_header("Set-Cookie", "__cf_bm=fresh; path=/; HttpOnly")
            self.send_header("Set-Cookie", "theme=; Max-Age=0")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/ok":
            self._reply(200, b"hello:" + (self.headers.get("X-Probe") or "").encode(), None)
        else:
            self._reply(404, b"missing", None)

    def _reply(self, status: int, body: bytes, location: str | None) -> None:
        self.send_response(status)
        if location is not None:
            self.send_header("Location", location)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.fixture
def server() -> Iterator[_Server]:
    srv = _Server()
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield srv
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=5)


class _Source:
    """In-memory SessionSource that records refresh calls."""

    def __init__(self, host: str, cookies: dict[str, str] = COOKIES) -> None:
        self.sessions = {host: SiteSession(host, cookies, {"user-agent": BROWSER_UA, "accept-language": "fr-FR"})}
        self.refreshed: list[tuple[str, list[str]]] = []

    def lookup(self, url: str) -> SiteSession | None:
        return find_session(url, self.sessions)

    def refresh(self, host: str, set_cookies: Sequence[str]) -> None:
        self.refreshed.append((host, list(set_cookies)))


def _sessions(host: str) -> _Source:
    return _Source(host)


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


def test_status_and_body_pass_through_including_404(server: _Server) -> None:
    client = make_client(NONE, 10)
    ok = client.get(f"{server.base}/ok", headers={"X-Probe": "42"})
    assert (ok.status, ok.content) == (200, b"hello:42")
    missing = client.get(f"{server.base}/nope")
    assert (missing.status, missing.content) == (404, b"missing")
    assert [s.cookie for s in server.seen] == [None, None]


def test_session_for_the_host_sends_its_cookie_and_user_agent(server: _Server) -> None:
    client = make_client(NONE, 10, _sessions("127.0.0.1"))
    ok = client.get(f"{server.base}/ok", headers={"X-Probe": "1", "User-Agent": "caller-ua"})
    assert (ok.status, ok.content) == (200, b"hello:1")
    assert [(s.cookie, s.user_agent) for s in server.seen] == [(COOKIE_HEADER, BROWSER_UA)]


def test_session_for_another_host_is_not_sent(server: _Server) -> None:
    make_client(NONE, 10, _sessions("localhost")).get(f"{server.base}/ok")
    assert server.seen[0].cookie is None
    assert server.seen[0].user_agent != BROWSER_UA


def test_redirect_to_another_host_drops_the_session(server: _Server) -> None:
    client = make_client(NONE, 10, _sessions("127.0.0.1"))
    final = client.get(f"{server.base}/to-localhost", headers={"X-Probe": "7"})
    assert (final.status, final.content) == (200, b"hello:7")
    first, second = server.seen
    assert (first.path, first.cookie, first.user_agent) == ("/to-localhost", COOKIE_HEADER, BROWSER_UA)
    assert second.host == f"localhost:{server.port}"
    assert (second.path, second.cookie) == ("/ok", None)
    assert second.user_agent != BROWSER_UA


def test_same_host_redirect_keeps_the_session(server: _Server) -> None:
    final = make_client(NONE, 10, _sessions("127.0.0.1")).get(f"{server.base}/to-same")
    assert final.status == 200
    assert [(s.path, s.cookie) for s in server.seen] == [("/to-same", COOKIE_HEADER), ("/ok", COOKIE_HEADER)]


def test_set_cookie_from_the_session_host_is_handed_back(server: _Server) -> None:
    source = _sessions("127.0.0.1")
    make_client(NONE, 10, source).get(f"{server.base}/set")
    assert source.refreshed == [("127.0.0.1", ["__cf_bm=fresh; path=/; HttpOnly", "theme=; Max-Age=0"])]


def test_set_cookie_from_a_host_without_session_is_ignored(server: _Server) -> None:
    source = _sessions("localhost")
    make_client(NONE, 10, source).get(f"{server.base}/set")
    assert source.refreshed == []


def test_every_request_reads_the_current_session(server: _Server) -> None:
    source = _sessions("127.0.0.1")
    client = make_client(NONE, 10, source)
    client.get(f"{server.base}/ok")
    source.sessions = _Source("127.0.0.1", {"cf_clearance": "re-imported"}).sessions
    client.get(f"{server.base}/ok")
    assert [s.cookie for s in server.seen] == [COOKIE_HEADER, "cf_clearance=re-imported"]


def test_set_cookie_is_not_replayed_to_the_next_request(server: _Server) -> None:
    client = make_client(NONE, 10)
    client.get(f"{server.base}/set")
    client.get(f"{server.base}/ok")
    assert [s.cookie for s in server.seen] == [None, None]


def test_requests_from_one_thread_reuse_the_connection(server: _Server) -> None:
    client = make_client(NONE, 10)
    for _ in range(3):
        client.get(f"{server.base}/ok")
    assert len({s.peer for s in server.seen}) == 1


def test_one_client_serves_many_threads_without_mixing_answers(server: _Server) -> None:
    client = make_client(NONE, 10)

    def probe(n: int) -> bytes:
        return client.get(f"{server.base}/ok", headers={"X-Probe": str(n)}).content

    with ThreadPoolExecutor(8) as pool:
        bodies = list(pool.map(probe, range(32)))
    assert bodies == [f"hello:{n}".encode() for n in range(32)]


def test_redirect_loop_is_a_network_error_without_secrets(server: _Server) -> None:
    with pytest.raises(NetworkError) as info:
        make_client(NONE, 10, _sessions("127.0.0.1")).get(f"{server.base}/loop")
    assert "too many redirects" in info.value.message
    assert "secret" not in info.value.message
    assert len(server.seen) == 6


def test_none_mode_ignores_environment_proxy(server: _Server, monkeypatch: pytest.MonkeyPatch) -> None:
    dead = f"http://127.0.0.1:{_closed_port()}"
    for var in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.setenv(var, dead)
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    assert make_client(NONE, 10).get(f"{server.base}/ok").status == 200


def test_dead_custom_proxy_is_reported_as_proxy_unreachable(server: _Server) -> None:
    port = _closed_port()
    client = make_client(ProxySetting(ProxyMode.CUSTOM, f"http://127.0.0.1:{port}"), 10)
    with pytest.raises(NetworkError) as info:
        client.get(f"{server.base}/ok")
    assert "proxy unreachable" in info.value.message
    assert f"127.0.0.1:{port}" in info.value.message


def test_direct_connection_failure_is_network_error_not_proxy() -> None:
    with pytest.raises(NetworkError) as info:
        make_client(NONE, 10).get(f"http://127.0.0.1:{_closed_port()}/")
    assert "proxy unreachable" not in info.value.message
