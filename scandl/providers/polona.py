"""Polona (Biblioteka Narodowa) provider: item URL -> digital object -> IIIF full-size page images."""

from __future__ import annotations

import base64
import binascii
import json
import re

from scandl.errors import HttpStatusError, ResolveError
from scandl.provider_api import BaseProvider
from scandl.types import Document, HttpClient, Page, Variant

_ITEM_RE = re.compile(r"^https?://(?:www\.)?polona\.pl/item/(?:[^/?#]*,)?([A-Za-z0-9+=_-]+)(?:[/?#]|$)", re.IGNORECASE)
_VIEW_RE = re.compile(
    r"^https?://(?:www\.)?polona\.pl/(?:item-view|preview)/([0-9a-f-]{36})(?:[/?#]|$)", re.IGNORECASE
)
_API = "https://polona.pl/api/library-object-query/digital-objects"

type Obj = dict[str, object]


def _object_number(token: str) -> str | None:
    """Item URLs carry the numeric id in base64 ("MTI3NjE2NzU4" -> "127616758")."""
    try:
        decoded = base64.b64decode(token + "=" * (-len(token) % 4), validate=True).decode("ascii")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    return decoded if decoded.isdigit() else None


def _json(http: HttpClient, url: str, what: str) -> object:
    response = http.get(url)
    if response.status != 200:
        raise HttpStatusError(f"{what} request failed with HTTP {response.status}", response.status)
    try:
        return json.loads(response.content)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ResolveError(f"{what} is not valid JSON: {exc}") from exc


def _obj(value: object, what: str) -> Obj:
    if not isinstance(value, dict):
        raise ResolveError(f"{what} is not an object")
    return {str(k): v for k, v in value.items()}


def _uuid_of(url: str, http: HttpClient) -> str:
    view = _VIEW_RE.match(url.strip())
    if view:
        return view.group(1).lower()
    item = _ITEM_RE.match(url.strip())
    number = _object_number(item.group(1)) if item else None
    if number is None:
        raise ResolveError(f"not a Polona item URL: {url}")
    uuid = _json(http, f"{_API}/new-id/{number}", "object id")
    if not isinstance(uuid, str) or not uuid:
        raise ResolveError(f"Polona does not know object {number}")
    return uuid


def _title(details: Obj, uuid: str) -> str:
    metadata = details.get("metadata")
    title = metadata.get("title") if isinstance(metadata, dict) else None
    return title.strip() if isinstance(title, str) and title.strip() else uuid


def _page(position: int, item: Obj) -> Page:
    info = item.get("iiifImageAPIManifest")
    if not isinstance(info, str) or not info.endswith("/info.json"):
        raise ResolveError(f"page {position} has no IIIF image service")
    label = item.get("label")
    number = label.get("pageNumber") if isinstance(label, dict) else None
    text = number.strip() if isinstance(number, str) and number.strip() else str(position)
    image = f"{info.removesuffix('/info.json')}/full/max/0/default"
    return Page(position, text, f"{image}.jpg", lossless=Variant(f"{image}.png", "png"))


def _pages(contents: Obj) -> tuple[Page, ...]:
    groups = [_obj(g, "page group") for g in contents.get("pages") or [] if isinstance(g, dict)]
    chosen = next((g for g in groups if g.get("isDefault")), groups[0] if groups else None)
    items = chosen.get("content") if chosen else None
    if not isinstance(items, list) or not items:
        hint = " (not shared online)" if contents.get("shared") is False else ""
        raise ResolveError(f"the Polona object has no pages{hint}")
    return tuple(_page(i, _obj(item, "page")) for i, item in enumerate(items, start=1))


class PolonaProvider(BaseProvider):
    name = "polona"

    def matches(self, url: str) -> bool:
        return bool(_VIEW_RE.match(url.strip()) or _ITEM_RE.match(url.strip()))

    def resolve(self, url: str, http: HttpClient) -> Document:
        uuid = _uuid_of(url, http)
        details = _obj(_json(http, f"{_API}/{uuid}/front-office-details", "object details"), "object details")
        contents = _obj(_json(http, f"{_API}/{uuid}/contents", "object contents"), "object contents")
        return Document(self.name, uuid, _title(details, uuid), url.strip(), _pages(contents))


PROVIDER = PolonaProvider()
