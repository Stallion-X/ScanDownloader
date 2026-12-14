"""HTTP transport: curl_cffi with Chrome TLS impersonation, proxy mapping, per-site sessions, typed errors."""

from __future__ import annotations

import logging
import time
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from curl_cffi import requests
from curl_cffi.curl import CurlError
from curl_cffi.requests import exceptions as cc

from scandl.errors import NetworkError
from scandl.types import HttpClient, HttpResponse, ProxyMode, ProxySetting, SessionSource, SiteSession, proxy_host_port

_log = logging.getLogger("scandl.http")
_CONNECT_TIMEOUT_S = 15
_MAX_REDIRECTS = 5
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


def proxies_for(proxy: ProxySetting) -> dict[str, str]:
    """Map a ProxySetting to a curl_cffi `proxies` dict ({} means connect directly)."""
    match proxy.mode:
        case ProxyMode.NONE:
            return {}
        case ProxyMode.CUSTOM:
            return {"http": proxy.url, "https": proxy.url} if proxy.url else {}
        case ProxyMode.SYSTEM:
            found = urllib.request.getproxies()
            chosen = {k: found[k] for k in ("http", "https") if found.get(k)}
            if not chosen:
                _log.info("system proxy requested but none configured; connecting directly")
            return chosen


def _hop_headers(caller: Mapping[str, str], session: SiteSession | None) -> dict[str, str]:
    """Caller headers, plus the browser identity and cookies of this hop's own session."""
    if session is None:
        return dict(caller)
    identity = dict(session.headers)
    if session.cookies:
        identity["cookie"] = "; ".join(f"{k}={v}" for k, v in session.cookies.items())
    overridden = {name.lower() for name in identity}
    kept = {name: value for name, value in caller.items() if name.lower() not in overridden}
    return {**kept, **identity}


def _new_session() -> requests.Session:
    # trust_env=False stops libcurl from reading http_proxy/https_proxy variables.
    # discard_cookies: Set-Cookie is never kept, so one site's cookies cannot reach the next request;
    # cookies go out only through the explicit per-hop headers of _hop_headers.
    return requests.Session(trust_env=False, impersonate="chrome", discard_cookies=True)


@dataclass(frozen=True, slots=True)
class CurlHttpClient:
    proxies: Mapping[str, str]
    default_timeout_s: float
    sessions: SessionSource | None = None
    # One session for the client's life keeps connections open: a new proxy CONNECT and TLS handshake
    # per request is what a flaky proxy drops. curl_cffi gives each thread its own libcurl handle,
    # so threads never share a connection.
    _pool: requests.Session = field(default_factory=_new_session, init=False, repr=False, compare=False)

    def get(
        self,
        url: str,
        headers: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
    ) -> HttpResponse:
        read_s = timeout_s if timeout_s else self.default_timeout_s
        caller = dict(headers) if headers else {}
        hop_url = url
        # Redirects are followed here, not by libcurl, so each hop gets the session of its own host.
        for _ in range(_MAX_REDIRECTS + 1):
            session = self.sessions.lookup(hop_url) if self.sessions else None
            resp = self._fetch(hop_url, _hop_headers(caller, session), read_s)
            set_cookies = resp.headers.get_list("set-cookie")
            if session is not None and self.sessions is not None and set_cookies:
                self.sessions.refresh(session.host, set_cookies)
            location = resp.headers.get("location") if resp.status_code in _REDIRECT_STATUSES else None
            if not location:
                return HttpResponse(status=resp.status_code, content=resp.content)
            hop_url = urljoin(hop_url, location)
        host = urlparse(url).hostname or "?"
        raise NetworkError(f"too many redirects (more than {_MAX_REDIRECTS}) starting at {host}")

    def _fetch(self, url: str, headers: Mapping[str, str], read_s: float) -> requests.Response:
        try:
            return self._pool.get(
                url,
                headers=dict(headers) or None,
                timeout=(_CONNECT_TIMEOUT_S, read_s),
                proxies=dict(self.proxies) or None,
                allow_redirects=False,
            )
        except cc.RequestException as exc:
            raise self._translate(exc) from exc

    def exchange(self, url: str, message: str, accept: Callable[[str], bool]) -> str:
        deadline = time.monotonic() + self.default_timeout_s
        host = urlparse(url).hostname or "?"
        try:
            with _new_session() as session:
                ws = session.ws_connect(url, proxies=dict(self.proxies) or None, timeout=_CONNECT_TIMEOUT_S)
                try:
                    ws.send_str(message)
                    while (left := deadline - time.monotonic()) > 0:
                        reply = ws.recv_str(timeout=left)
                        if accept(reply):
                            return reply
                finally:
                    ws.close()
        except (cc.RequestException, CurlError) as exc:
            raise self._translate(exc) from exc
        raise NetworkError(f"timeout: no answer from {host} within {self.default_timeout_s:.0f}s")

    def _translate(self, exc: CurlError) -> NetworkError:
        proxy_url = self.proxies.get("https") or self.proxies.get("http")
        proxy = proxy_host_port(proxy_url) if proxy_url else None
        detail = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        if isinstance(exc, cc.Timeout):
            return NetworkError(f"timeout: {detail}")
        if isinstance(exc, cc.SSLError):
            return NetworkError(f"TLS error: {detail}")
        reaches_proxy = isinstance(exc, cc.ProxyError) or (
            isinstance(exc, cc.ConnectionError) and proxy is not None and proxy in detail
        )
        if proxy is not None and reaches_proxy:
            return NetworkError(f"proxy unreachable {proxy}: {detail}")
        if isinstance(exc, cc.ConnectionError):
            return NetworkError(f"connection failed: {detail}")
        return NetworkError(f"network error: {detail}")


def make_client(proxy: ProxySetting, timeout_s: int, sessions: SessionSource | None = None) -> HttpClient:
    """`sessions` is read on every request, so a re-import takes effect at the next request."""
    return CurlHttpClient(proxies=proxies_for(proxy), default_timeout_s=timeout_s, sessions=sessions)
