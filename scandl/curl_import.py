"""Turn a browser 'Copy as cURL (bash)' text into per-site SiteSession values."""

from __future__ import annotations

import re
from types import MappingProxyType
from urllib.parse import urlparse

from scandl.errors import CookieImportError
from scandl.types import SiteSession

_URL = re.compile(r"^https?://", re.IGNORECASE)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# Headers that tie a Cloudflare clearance cookie to the browser that earned it.
_KEPT_HEADERS = frozenset({"user-agent", "accept-language"})
_CLIENT_HINTS = "sec-ch-ua"
_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'", '"': '"'}
_CODE_POINT_WIDTH = {"u": 4, "U": 8, "x": 2}
_UNCLOSED = "引号没有闭合, 请完整复制整条 cURL 命令"
_HOW_TO = "没有找到 curl 命令。请在浏览器开发者工具(F12)的网络面板里, 对该请求点右键 -> 复制 -> 复制为 cURL (bash)"


def _read_ansi(text: str, pos: int) -> tuple[str, int]:
    """Read a $'...' body that starts at `pos` (after the opening quote)."""
    out: list[str] = []
    while pos < len(text):
        ch = text[pos]
        if ch == "'":
            return "".join(out), pos + 1
        if ch != "\\" or pos + 1 >= len(text):
            out.append(ch)
            pos += 1
            continue
        kind = text[pos + 1]
        width = _CODE_POINT_WIDTH.get(kind)
        if width is None:
            out.append(_ESCAPES.get(kind, "\\" + kind))
            pos += 2
            continue
        try:
            out.append(chr(int(text[pos + 2 : pos + 2 + width], 16)))
        except ValueError:
            raise CookieImportError("cURL 里有无法识别的转义字符, 请重新复制") from None
        pos += 2 + width
    raise CookieImportError(_UNCLOSED)


def _read_double(text: str, pos: int) -> tuple[str, int]:
    out: list[str] = []
    while pos < len(text):
        ch = text[pos]
        if ch == '"':
            return "".join(out), pos + 1
        if ch == "\\" and text[pos + 1 : pos + 2] in ('"', "\\", "$", "`"):
            out.append(text[pos + 1])
            pos += 2
            continue
        out.append(ch)
        pos += 1
    raise CookieImportError(_UNCLOSED)


def _read_single(text: str, pos: int) -> tuple[str, int]:
    end = text.find("'", pos)
    if end < 0:
        raise CookieImportError(_UNCLOSED)
    return text[pos:end], end + 1


def _split_commands(text: str) -> list[list[str]]:
    """Shell-style words, one list per command; `;` separates commands, `\\<newline>` continues."""
    commands: list[list[str]] = []
    words: list[str] = []
    word: list[str] | None = None
    pos = 0
    while pos < len(text):
        ch = text[pos]
        if ch in " \t\r\n;":
            if word is not None:
                words.append("".join(word))
                word = None
            if ch == ";" and words:
                commands.append(words)
                words = []
            pos += 1
            continue
        if ch == "\\" and text[pos + 1 : pos + 2] in ("\n", "\r"):
            pos += 3 if text[pos + 1 : pos + 3] == "\r\n" else 2
            continue
        if ch == "'":
            piece, pos = _read_single(text, pos + 1)
        elif text.startswith("$'", pos):
            piece, pos = _read_ansi(text, pos + 2)
        elif ch == '"':
            piece, pos = _read_double(text, pos + 1)
        elif ch == "\\" and pos + 1 < len(text):
            piece, pos = text[pos + 1], pos + 2
        else:
            piece, pos = ch, pos + 1
        if word is None:
            word = []
        word.append(piece)
    if word is not None:
        words.append("".join(word))
    if words:
        commands.append(words)
    return commands


def _parse_cookies(parts: list[str]) -> dict[str, str]:
    cookies: dict[str, str] = {}
    for part in ";".join(parts).split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name:
            cookies[name] = value
    return cookies


def _add_header(raw: str, headers: dict[str, str], cookie_parts: list[str]) -> None:
    name, sep, value = raw.partition(":")
    name = name.strip().lower()
    if not sep:
        return
    if name == "cookie":
        cookie_parts.append(value.strip())
    elif name in _KEPT_HEADERS or name.startswith(_CLIENT_HINTS):
        headers[name] = value.strip()


def _parse_command(words: list[str]) -> SiteSession | None:
    """One curl command -> a session, or None when the words are not a curl command."""
    if not words or words[0].lower() not in ("curl", "curl.exe"):
        return None
    url = ""
    headers: dict[str, str] = {}
    cookie_parts: list[str] = []
    args = iter(words[1:])
    for word in args:
        if word == "--url":
            url = next(args, "")
        elif word in ("-H", "--header"):
            _add_header(next(args, ""), headers, cookie_parts)
        elif word in ("-b", "--cookie"):
            cookie_parts.append(next(args, ""))
        elif word in ("-A", "--user-agent"):
            headers["user-agent"] = next(args, "")
        elif not url and _URL.match(word):
            url = word
    host = (urlparse(url).hostname or "").lower()
    if not host:
        raise CookieImportError("这条 curl 命令里没有网址, 请重新复制")
    cookies = _parse_cookies(cookie_parts)
    values = [*cookies, *cookies.values(), *headers.values()]
    if any(_CONTROL.search(value) for value in values):
        raise CookieImportError("Cookie 或请求头里含有换行等控制字符, 请重新复制")
    return SiteSession(host, MappingProxyType(cookies), MappingProxyType(headers))


def parse_curl(text: str) -> tuple[SiteSession, ...]:
    """Parse pasted cURL text; later commands for the same host replace earlier ones.

    Commands without cookies (fonts, analytics in a "copy all") are skipped; at least one must have them.
    """
    sessions: dict[str, SiteSession] = {}
    hosts_seen: list[str] = []
    for words in _split_commands(text):
        session = _parse_command(words)
        if session is None:
            continue
        hosts_seen.append(session.host)
        if session.cookies:
            sessions[session.host] = session
    if not hosts_seen:
        raise CookieImportError(_HOW_TO)
    if not sessions:
        raise CookieImportError(
            f"没有找到 {hosts_seen[0]} 的 Cookie。请先在浏览器里打开该网站并通过验证, 再复制这个请求"
        )
    return tuple(sessions.values())
