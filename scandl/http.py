"""HTTP transport: curl_cffi with Chrome TLS impersonation, proxy mapping, typed errors."""

from __future__ import annotations

import logging
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass

from curl_cffi import requests
from curl_cffi.requests import exceptions as cc

from scandl.errors import NetworkError
from scandl.types import HttpClient, HttpResponse, ProxyMode, ProxySetting, proxy_host_port

_log = logging.getLogger("scandl.http")
_CONNECT_TIMEOUT_S = 15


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


@dataclass(frozen=True, slots=True)
class CurlHttpClient:
    proxies: Mapping[str, str]
    default_timeout_s: float

    def get(
        self,
        url: str,
        headers: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
    ) -> HttpResponse:
        read_s = timeout_s if timeout_s else self.default_timeout_s
        try:
            # A fresh session per call: one libcurl handle is never shared across threads.
            # trust_env=False stops libcurl from reading http_proxy/https_proxy variables.
            with requests.Session(trust_env=False, impersonate="chrome") as session:
                resp = session.get(
                    url,
                    headers=dict(headers) if headers else None,
                    timeout=(_CONNECT_TIMEOUT_S, read_s),
                    proxies=dict(self.proxies) or None,
                    allow_redirects=True,
                )
            return HttpResponse(status=resp.status_code, content=resp.content)
        except cc.RequestException as exc:
            raise self._translate(exc) from exc

    def _translate(self, exc: cc.RequestException) -> NetworkError:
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


def make_client(proxy: ProxySetting, timeout_s: int) -> HttpClient:
    return CurlHttpClient(proxies=proxies_for(proxy), default_timeout_s=timeout_s)
