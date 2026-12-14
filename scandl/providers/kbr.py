"""Belgica (KBR, Royal Library of Belgium) provider: record / uurl / viewer URL -> tiled page images.

The KBR viewer (AJAX-ZOOM) serves each page only as 768-pixel tiles. The page list and sizes come
from the viewer's zoomLoad.php answer, whose configuration is a "packed" JavaScript blob.
"""

from __future__ import annotations

import math
import re
from html import unescape

from scandl.errors import HttpStatusError, NetworkError, ResolveError
from scandl.provider_api import BaseProvider
from scandl.types import Document, HttpClient, HttpResponse, Page, Tiles

_RECORD_RE = re.compile(r"^https?://belgica\.kbr\.be/BELGICA/doc/SYRACUSE/(\d+)", re.IGNORECASE)
_UURL_RE = re.compile(r"^https?://uurl\.kbr\.be/(\d+)", re.IGNORECASE)
_MAP_RE = re.compile(r"^https?://viewerd\.kbr\.be/gallery\.php\?map=([A-Za-z0-9/_\-]+/)", re.IGNORECASE)
_UURL_LINK = re.compile(r"https://uurl\.kbr\.be/(\d+)")
_MAP_LINK = re.compile(r"gallery\.php\?map=([A-Za-z0-9/_\-]+/)")
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_PACKED = re.compile(r"\}\('(.*)',(\d+),(\d+),'(.*?)'\.split\('\|'\)", re.DOTALL)
_PAGE_ENTRY = re.compile(r"'(\d+)':\{'img':'([^']+)','ow':(\d+),'oh':(\d+)[^}]*?'ts':(\d+)")
_VIEWER = "https://viewerd.kbr.be"
_ATTEMPTS = 5
_DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"


def _page(response: HttpResponse, what: str) -> str:
    if response.status != 200:
        raise HttpStatusError(f"{what} request failed with HTTP {response.status}", response.status)
    return response.content.decode("utf-8", "replace")


def _html(http: HttpClient, url: str, what: str) -> str:
    """Resolving a record takes about nine requests in a row, so a dropped connection is retried per request."""
    for _ in range(_ATTEMPTS - 1):
        try:
            return _page(http.get(url), what)
        except NetworkError:
            continue
    return _page(http.get(url), what)


def unpack(js: str) -> str:
    """Decode Dean Edwards' p,a,c,k,e,d packer, as used by the viewer's configuration."""
    found = _PACKED.search(js)
    if found is None:
        raise ResolveError("viewer answer has no page configuration")
    payload, radix, count = found.group(1), int(found.group(2)), int(found.group(3))
    words = found.group(4).split("|")

    def encode(n: int) -> str:
        head = "" if n < radix else encode(n // radix)
        rest = n % radix
        return head + (chr(rest + 29) if rest > 35 else _DIGITS[rest])

    table = {encode(i): (words[i] if i < len(words) and words[i] else encode(i)) for i in range(count)}
    return re.sub(r"\b\w+\b", lambda w: table.get(w.group(0), w.group(0)), payload).replace("\\'", "'")


def _max_level(width: int, height: int, size: int) -> int:
    """AJAX-ZOOM halves the image per level; the full-size level is floor(log2(longest side / tile))."""
    return max(0, math.floor(math.log2(max(width, height) / size)))


def _part_pages(http: HttpClient, map_path: str, first_index: int) -> list[Page]:
    query = f"zoomLoadAjax=1&zoomDir=display/{map_path}&example=full&idn_dir={map_path}"
    config = unpack(_html(http, f"{_VIEWER}/AJAX/axZm/zoomLoad.php?{query}", "viewer data"))
    entries = sorted(_PAGE_ENTRY.findall(config), key=lambda e: int(e[0]))
    if not entries:
        raise ResolveError(f"viewer part {map_path} lists no pages")
    pages = []
    for offset, (_, image, width, height, size) in enumerate(entries):
        w, h, s = int(width), int(height), int(size)
        stem = image.rsplit(".", 1)[0].replace("{", "{{").replace("}", "}}")
        level = _max_level(w, h, s)
        tiles = Tiles(w, h, s, f"{_VIEWER}/display/{map_path}zoomtiles/{stem}/{level}-{{x}}-{{y}}.jpg")
        index = first_index + offset
        pages.append(Page(index, str(index), f"{_VIEWER}/display/{map_path}{image}", "jpg", tiles))
    return pages


def _uurl_map(http: HttpClient, number: str) -> str:
    found = _MAP_LINK.search(_html(http, f"https://uurl.kbr.be/{number}", "uurl"))
    if found is None:
        raise ResolveError(f"uurl.kbr.be/{number} does not point to the KBR viewer")
    return found.group(1)


def _record(http: HttpClient, record_id: str) -> tuple[str, list[str]]:
    html = _html(http, f"https://belgica.kbr.be/BELGICA/doc/SYRACUSE/{record_id}", "record page")
    found = _TITLE_RE.search(html)
    title = re.sub(r"\s*-\s*Belgica\s*$", "", unescape(found.group(1)).strip()) if found else ""
    numbers = list(dict.fromkeys(_UURL_LINK.findall(html)))
    if not numbers:
        raise ResolveError(f"Belgica record {record_id} has no digitised document")
    return title or record_id, [_uurl_map(http, n) for n in numbers]


def _target(url: str, http: HttpClient) -> tuple[str, str, list[str]]:
    """(doc_id, title, viewer map paths) for any accepted URL form."""
    text = url.strip()
    if found := _RECORD_RE.match(text):
        title, maps = _record(http, found.group(1))
        return found.group(1), title, maps
    if found := _UURL_RE.match(text):
        return f"uurl-{found.group(1)}", f"KBR {found.group(1)}", [_uurl_map(http, found.group(1))]
    if found := _MAP_RE.match(text):
        path = found.group(1)
        return path.strip("/").replace("/", ""), f"KBR {path.strip('/')}", [path]
    raise ResolveError(f"not a Belgica / KBR viewer URL: {url}")


class BelgicaProvider(BaseProvider):
    name = "belgica"

    def matches(self, url: str) -> bool:
        text = url.strip()
        return bool(_RECORD_RE.match(text) or _UURL_RE.match(text) or _MAP_RE.match(text))

    def resolve(self, url: str, http: HttpClient) -> Document:
        doc_id, title, maps = _target(url, http)
        pages: list[Page] = []
        for map_path in maps:
            pages.extend(_part_pages(http, map_path, len(pages) + 1))
        return Document(self.name, doc_id, title, url.strip(), tuple(pages))


PROVIDER = BelgicaProvider()
