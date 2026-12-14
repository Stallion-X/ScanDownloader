"""Gallica (BnF) provider: resolves an ark URL to a Document through the IIIF manifest."""

from __future__ import annotations

import json
import re

from scandl.errors import HttpStatusError, ResolveError
from scandl.provider_api import BaseProvider
from scandl.types import Document, HttpClient, Page, Variant

_URL_RE = re.compile(r"^https?://(?:www\.)?gallica\.bnf\.fr/ark:/12148/([A-Za-z0-9]+)", re.IGNORECASE)
_MANIFEST = "https://gallica.bnf.fr/iiif/ark:/12148/{ark}/manifest.json"

type Obj = dict[str, object]


def _ark_of(url: str) -> str | None:
    found = _URL_RE.match(url.strip())
    return found.group(1) if found else None


def _obj(value: object, what: str) -> Obj:
    if not isinstance(value, dict):
        raise ResolveError(f"manifest: {what} is not an object")
    return {str(k): v for k, v in value.items()}


def _first_canvases(manifest: Obj) -> list[Obj]:
    sequences = manifest.get("sequences")
    if not isinstance(sequences, list) or not sequences:
        raise ResolveError("manifest has no sequences")
    canvases = _obj(sequences[0], "sequence").get("canvases")
    if not isinstance(canvases, list) or not canvases:
        raise ResolveError("manifest has no pages (zero canvases)")
    return [_obj(c, "canvas") for c in canvases]


def _text(value: object) -> str | None:
    """IIIF text: a plain string or a list of strings / {"@value": ...} entries."""
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, dict):
        return _text(value.get("@value"))
    if isinstance(value, list):
        parts = [t for t in (_text(v) for v in value) if t]
        return "; ".join(parts) or None
    return None


def _title(manifest: Obj, ark: str) -> str:
    metadata = manifest.get("metadata")
    if isinstance(metadata, list):
        for entry in metadata:
            if isinstance(entry, dict) and _text(entry.get("label")) == "Title":
                title = _text(entry.get("value"))
                if title:
                    return title
    return _text(manifest.get("label")) or ark


def _width(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _page(position: int, canvas: Obj) -> Page:
    images = canvas.get("images")
    if not isinstance(images, list) or not images:
        raise ResolveError(f"canvas {position} has no image")
    resource = _obj(_obj(images[0], "image").get("resource"), "image resource")
    service = _obj(resource.get("service"), "image service").get("@id")
    if not isinstance(service, str) or not service:
        raise ResolveError(f"canvas {position} has no image service id")
    width = _width(canvas.get("width")) or _width(resource.get("width"))
    if width is None:
        raise ResolveError(f"canvas {position} has no width")
    label = _text(canvas.get("label")) or str(position)
    image = f"{service.rstrip('/')}/full/{width},/0/native"
    return Page(index=position, label=label, url=f"{image}.jpg", lossless=Variant(f"{image}.png", "png"))


class GallicaProvider(BaseProvider):
    name = "gallica"

    def matches(self, url: str) -> bool:
        return _ark_of(url) is not None

    def resolve(self, url: str, http: HttpClient) -> Document:
        ark = _ark_of(url)
        if ark is None:
            raise ResolveError(f"not a Gallica ark URL: {url}")
        response = http.get(_MANIFEST.format(ark=ark))
        if response.status != 200:
            raise HttpStatusError(f"manifest request failed with HTTP {response.status}", response.status)
        try:
            manifest = _obj(json.loads(response.content), "root")
        except (ValueError, UnicodeDecodeError) as exc:
            raise ResolveError(f"manifest is not valid JSON: {exc}") from exc
        pages = tuple(_page(i, c) for i, c in enumerate(_first_canvases(manifest), start=1))
        return Document(self.name, ark, _title(manifest, ark), url.strip(), pages)


PROVIDER = GallicaProvider()
