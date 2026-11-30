"""Per-site browser sessions: host matching and the cookies.json store."""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlparse

from scandl.config import write_atomic
from scandl.curl_import import parse_curl
from scandl.types import SiteSession

_log = logging.getLogger("scandl.sessions")
_VERSION = 1
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


def find_session(url: str, sessions: Mapping[str, SiteSession]) -> SiteSession | None:
    """The most specific session for the URL's host or a parent domain of it, never another site.

    Like a browser's Secure cookies, a session is only used over https (loopback excepted), so a
    redirect to http:// can never carry a clearance cookie in clear text.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" and host not in _LOOPBACK:
        return None
    matches = [site for site in sessions if host == site or host.endswith("." + site)]
    return sessions[max(matches, key=len)] if matches else None


def _expired(attributes: list[str]) -> bool:
    """RFC 6265: the last occurrence of an attribute counts; a valid Max-Age wins over Expires."""
    found: dict[str, str] = {}
    for attribute in attributes:
        key, _, value = attribute.strip().partition("=")
        found[key.strip().lower()] = value.strip()
    try:
        return int(found["max-age"]) <= 0
    except (KeyError, ValueError):
        pass
    if "expires" in found:
        try:
            return parsedate_to_datetime(found["expires"]) <= datetime.now(timezone.utc)
        except (TypeError, ValueError):
            return False
    return False


def apply_set_cookies(cookies: Mapping[str, str], set_cookies: Sequence[str]) -> dict[str, str]:
    """New cookie values from raw Set-Cookie headers; expired or Max-Age<=0 ones are removed."""
    result = dict(cookies)
    for header in set_cookies:
        pair, *attributes = header.split(";")
        name, sep, value = pair.partition("=")
        name = name.strip()
        if not sep or not name:
            continue
        if _expired(attributes):
            result.pop(name, None)
        else:
            result[name] = value.strip()
    return result


@dataclass(frozen=True, slots=True)
class LoadedSessions:
    sessions: Mapping[str, SiteSession]
    warnings: tuple[str, ...]


def _string_map(raw: object) -> dict[str, str] | None:
    if isinstance(raw, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in raw.items()):
        return dict(raw)
    return None


def load_sessions(path: Path) -> LoadedSessions:
    """Read cookies.json; a missing file is empty, a damaged one is ignored with a warning."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return LoadedSessions(MappingProxyType({}), ())
    except OSError as exc:
        return LoadedSessions(MappingProxyType({}), (f"无法读取 {path.name}: {exc}",))
    try:
        raw = json.loads(text)
    except json.JSONDecodeError:
        return LoadedSessions(MappingProxyType({}), (f"{path.name} 已损坏, 已忽略",))
    sites = raw.get("sites") if isinstance(raw, dict) else None
    if not isinstance(sites, dict):
        return LoadedSessions(MappingProxyType({}), (f"{path.name} 格式不对, 已忽略",))
    sessions: dict[str, SiteSession] = {}
    warnings: list[str] = []
    for host, entry in sites.items():
        cookies = _string_map(entry.get("cookies")) if isinstance(entry, dict) else None
        headers = _string_map(entry.get("headers")) if isinstance(entry, dict) else None
        if cookies and headers is not None:
            sessions[host] = SiteSession(host, MappingProxyType(cookies), MappingProxyType(headers))
        else:
            warnings.append(f"{path.name}: 已忽略无效的站点 {host}")
    return LoadedSessions(MappingProxyType(sessions), tuple(warnings))


class SessionStore:
    """cookies.json beside the exe: SessionSource for the HTTP client, SessionApi for the GUI."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        loaded = load_sessions(path)
        self._sessions: dict[str, SiteSession] = dict(loaded.sessions)
        self.warnings = loaded.warnings

    def lookup(self, url: str) -> SiteSession | None:
        with self._lock:
            return find_session(url, self._sessions)

    def refresh(self, host: str, set_cookies: Sequence[str]) -> None:
        """Keep cookies fresh the way a browser does (e.g. Cloudflare's 30-minute __cf_bm)."""
        with self._lock:
            current = self._sessions.get(host)
            if current is None:
                return
            cookies = apply_set_cookies(current.cookies, set_cookies)
            if cookies == dict(current.cookies):
                return
            self._sessions[host] = SiteSession(host, MappingProxyType(cookies), current.headers)
            self._save(self._sessions)

    def hosts(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._sessions)

    def import_curl(self, text: str) -> str:
        imported = parse_curl(text)
        with self._lock:
            merged = {**self._sessions, **{s.host: s for s in imported}}
            self._sessions = merged
            saved = self._save(merged)
        names = ", ".join(s.host for s in imported)
        count = sum(len(s.cookies) for s in imported)
        note = "" if saved else " (无法写入 cookies.json, 仅本次运行有效)"
        return f"已导入 {names} 的 Cookie ({count} 项){note}"

    def _save(self, sessions: Mapping[str, SiteSession]) -> bool:
        body = {
            "version": _VERSION,
            "sites": {
                host: {"cookies": dict(s.cookies), "headers": dict(s.headers)}
                for host, s in sessions.items()
            },
        }
        try:
            write_atomic(json.dumps(body, indent=2, ensure_ascii=False), self._path)
        except OSError as exc:
            _log.warning("cannot save %s: %s", self._path.name, exc)
            return False
        return True
