"""Localhost fake page server and helpers shared by the engine and runner tests."""

from __future__ import annotations

import queue
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from scandl.errors import HttpStatusError
from scandl.errors import NetworkError
from scandl.provider_api import BaseProvider
from scandl.types import Document, EngineEvent, HttpClient, HttpResponse, Page, PackageRequest

WAIT_S = 10.0
VALID_JPEG = b"\xff\xd8" + b"x" * 12000 + b"\xff\xd9"
TRUNCATED_JPEG = VALID_JPEG[:-50]


@dataclass(frozen=True, slots=True)
class Fault:
    """first_status: answer the first request with this status; truncate_first: send a cut body;
    always_status: every request gets this status; block: hold the response until released."""

    first_status: int | None = None
    truncate_first: bool = False
    always_status: int | None = None
    block: bool = False


class FakeServer:
    def __init__(self) -> None:
        self.faults: dict[str, Fault] = {}
        self.requests: list[str] = []
        self.release = threading.Event()
        self._lock = threading.Lock()
        self._blocked = 0
        self._blocked_changed = threading.Condition(self._lock)
        server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self))
        server.daemon_threads = True
        self._server = server
        self.base = f"http://127.0.0.1:{server.server_address[1]}"
        self._thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, name="fake-server", daemon=True)
        self._thread.start()

    def count(self, path: str) -> int:
        with self._lock:
            return self.requests.count(path)

    def wait_blocked(self, n: int, timeout: float = WAIT_S) -> bool:
        """Wait until n handlers are simultaneously held by a `block` fault."""
        with self._blocked_changed:
            return self._blocked_changed.wait_for(lambda: self._blocked >= n, timeout)

    def close(self) -> None:
        self.release.set()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(WAIT_S)

    def _enter(self, path: str) -> tuple[int, Fault]:
        with self._lock:
            self.requests.append(path)
            return self.requests.count(path), self.faults.get(path, Fault())

    def _hold(self) -> None:
        with self._blocked_changed:
            self._blocked += 1
            self._blocked_changed.notify_all()
        self.release.wait(WAIT_S * 3)
        with self._blocked_changed:
            self._blocked -= 1


def _make_handler(owner: FakeServer) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            nth, fault = owner._enter(self.path)
            if fault.block:
                owner._hold()
            if fault.always_status is not None:
                self._reply(fault.always_status, b"")
            elif nth == 1 and fault.first_status is not None:
                self._reply(fault.first_status, b"")
            elif nth == 1 and fault.truncate_first:
                self._reply(200, TRUNCATED_JPEG)
            else:
                self._reply(200, VALID_JPEG)

        def _reply(self, status: int, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    return Handler


class UrllibClient:
    """Minimal stdlib HttpClient for tests; never uses a system proxy."""

    def __init__(self) -> None:
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(
        self, url: str, headers: Mapping[str, str] | None = None, timeout_s: float | None = None
    ) -> HttpResponse:
        request = urllib.request.Request(url, headers=dict(headers or {}))
        try:
            with self._opener.open(request, timeout=timeout_s) as response:
                return HttpResponse(response.status, response.read())
        except urllib.error.HTTPError as exc:
            return HttpResponse(exc.code, b"")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise NetworkError(str(exc)) from exc


class FakeProvider(BaseProvider):
    """Resolves `<base>/doc/<id>/<pages>` into a document of `<pages>` pages at `/<id>/p<i>`."""

    name = "fake"

    def __init__(self, base: str) -> None:
        self._base = base

    def matches(self, url: str) -> bool:
        return url.startswith(self._base)

    def resolve(self, url: str, http: HttpClient) -> Document:
        response = http.get(url)
        if response.status != 200:
            raise HttpStatusError(f"HTTP {response.status}", response.status)
        _, _, tail = url.partition("/doc/")
        doc_id, _, count = tail.partition("/")
        pages = tuple(
            Page(i, str(i), f"{self._base}/{doc_id}/p{i}") for i in range(1, int(count) + 1)
        )
        return Document(self.name, doc_id, f"Title {doc_id}", url, pages)


class RecordingPackager:
    def __init__(self) -> None:
        self.requests: list[PackageRequest] = []

    def __call__(self, request: PackageRequest) -> Path:
        self.requests.append(request)
        return request.output_dir / f"{request.name}.zip"


def collect(
    events: queue.Queue[EngineEvent],
    done: Callable[[Sequence[EngineEvent]], bool],
    timeout: float = WAIT_S,
) -> list[EngineEvent]:
    """Drain events until done(collected) holds; fail loudly on timeout."""
    collected: list[EngineEvent] = []
    deadline = time.monotonic() + timeout
    while not done(collected):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError(f"timed out; events so far: {collected}")
        try:
            collected.append(events.get(timeout=remaining))
        except queue.Empty:
            continue
    return collected


def alive_threads(prefix: str) -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name.startswith(prefix) and t.is_alive()]


def join_threads(prefix: str, timeout: float = WAIT_S) -> list[threading.Thread]:
    """Join every live thread with the prefix; return the ones still alive afterwards."""
    for thread in alive_threads(prefix):
        thread.join(timeout)
    return alive_threads(prefix)
