"""Digital Commonwealth (Massachusetts) provider: viewer / record / ark URL -> IIIF manifest -> JPEGs, or the JP2 files."""

from __future__ import annotations

import json
import re

from scandl.errors import HttpStatusError, ResolveError
from scandl.provider_api import BaseProvider
from scandl.types import Document, HttpClient, Page, Variant

_URL_RE = re.compile(
    r"^https?://(?:www\.|ark\.)?digitalcommonwealth\.org/"
    r"(?:book_viewer/commonwealth:|search/commonwealth:|ark:/50959/)([a-z0-9]{9})(?![a-z0-9])",
    re.IGNORECASE,
)
_MANIFEST = "https://www.digitalcommonwealth.org/search/commonwealth:{}/manifest.json"
_JP2 = "https://bpldcassets.blob.core.windows.net/derivatives/images/{}/image_service.jp2"


def _record_id(url: str) -> str | None:
    found = _URL_RE.match(url.strip())
    return found.group(1).lower() if found else None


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
    service = _dig(canvas, "images", 0, "resource", "service", "@id")
    if not isinstance(service, str) or not service.startswith(("https://", "http://")):
        raise ResolveError(f"page {position} has no image service")
    service = service.rstrip("/")
    image = service.rsplit("/", 1)[-1]
    original = Variant(_JP2.format(image), "jp2")
    return Page(position, _text(_dig(canvas, "label"), str(position)), f"{service}/full/full/0/default.jpg", original=original)


class DigitalCommonwealthProvider(BaseProvider):
    name = "digitalcommonwealth"

    def matches(self, url: str) -> bool:
        return _record_id(url) is not None

    def resolve(self, url: str, http: HttpClient) -> Document:
        record_id = _record_id(url)
        if record_id is None:
            raise ResolveError(f"not a Digital Commonwealth record URL: {url}")
        manifest = _manifest(http, record_id)
        canvases = _dig(manifest, "sequences", 0, "canvases")
        if not isinstance(canvases, list) or not canvases:
            raise ResolveError(f"Digital Commonwealth record {record_id} has no pages")
        pages = tuple(_page(position, canvas) for position, canvas in enumerate(canvases, start=1))
        return Document(self.name, record_id, _text(_dig(manifest, "label"), record_id), url.strip(), pages)


PROVIDER = DigitalCommonwealthProvider()
