"""hgz.eindigo.net provider: record URL -> IIIF manifest -> one direct JPEG per page."""

from __future__ import annotations

import json
import re
from urllib.parse import parse_qs

from scandl.errors import HttpStatusError, ResolveError
from scandl.provider_api import BaseProvider
from scandl.types import Document, HttpClient, Page

_URL_RE = re.compile(r"^https?://hgz\.eindigo\.net/?\?([^#]*)", re.IGNORECASE)
_RECORD_VIEWS = frozenset({"i", "iiif.v.a"})
_MANIFEST = "https://hgz.eindigo.net/api.php?pr=iiif&id={}"


def _record_id(url: str) -> str | None:
    found = _URL_RE.match(url.strip())
    if found is None:
        return None
    query = parse_qs(found.group(1))
    ident = query.get("id", [""])[0]
    return ident if query.get("pr", [""])[0] in _RECORD_VIEWS and ident.isascii() and ident.isdigit() else None


def _manifest(http: HttpClient, record_id: str) -> object:
    response = http.get(_MANIFEST.format(record_id))
    if response.status != 200:
        raise HttpStatusError(f"manifest request failed with HTTP {response.status}", response.status)
    try:
        return json.loads(response.content)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ResolveError(f"manifest is not valid JSON: {exc}") from exc


def _dig(value: object, *path: str | int) -> object:
    for key in path:
        if isinstance(key, int):
            value = value[key] if isinstance(value, list) and key < len(value) else None
        else:
            value = value.get(key) if isinstance(value, dict) else None
    return value


def _text(value: object, fallback: str) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else fallback


def _page(position: int, canvas: object) -> Page:
    image = _dig(canvas, "images", 0, "resource", "@id")
    if not isinstance(image, str) or not image.startswith(("https://", "http://")):
        raise ResolveError(f"page {position} has no image address")
    return Page(position, _text(_dig(canvas, "label"), str(position)), image)


class HgzProvider(BaseProvider):
    name = "hgz"

    def matches(self, url: str) -> bool:
        return _record_id(url) is not None

    def resolve(self, url: str, http: HttpClient) -> Document:
        record_id = _record_id(url)
        if record_id is None:
            raise ResolveError(f"not an hgz.eindigo.net record URL: {url}")
        manifest = _manifest(http, record_id)
        canvases = _dig(manifest, "sequences", 0, "canvases")
        if not isinstance(canvases, list) or not canvases:
            raise ResolveError(f"hgz.eindigo.net record {record_id} has no pages")
        pages = tuple(_page(position, canvas) for position, canvas in enumerate(canvases, start=1))
        return Document(self.name, record_id, _text(_dig(manifest, "label"), record_id), url.strip(), pages)


PROVIDER = HgzProvider()
