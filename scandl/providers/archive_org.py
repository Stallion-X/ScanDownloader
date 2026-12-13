"""archive.org provider: item URL -> the page scans in its *_jp2.zip / *_jp2.tar, as full-size IIIF JPEGs."""

from __future__ import annotations

import json
import re
from urllib.parse import quote, unquote

from scandl.errors import HttpStatusError, ResolveError
from scandl.provider_api import BaseProvider
from scandl.types import Document, HttpClient, Page

_URL_RE = re.compile(
    r"^https?://(?:www\.)?archive\.org/(?:details|download|embed|stream)/([A-Za-z0-9._-]+)", re.IGNORECASE
)
_SCAN_ARCHIVE = re.compile(r"_jp2\.(?:zip|tar)$")
_IMAGE = "https://iiif.archive.org/image/iiif/3/{path}/full/max/0/default.jpg"


def _identifier(url: str) -> str | None:
    found = _URL_RE.match(url.strip())
    return found.group(1) if found else None


def _get(http: HttpClient, url: str, what: str) -> bytes:
    response = http.get(url)
    if response.status != 200:
        raise HttpStatusError(f"{what} request failed with HTTP {response.status}", response.status)
    return response.content


def _metadata(http: HttpClient, item: str) -> dict[str, object]:
    try:
        data = json.loads(_get(http, f"https://archive.org/metadata/{item}", "item metadata"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ResolveError(f"item metadata is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or not data.get("files"):
        raise ResolveError(f"archive.org has no item {item}")
    return data


def _title(data: dict[str, object], item: str) -> str:
    metadata = data.get("metadata")
    title = metadata.get("title") if isinstance(metadata, dict) else None
    if isinstance(title, list):
        title = next((t for t in title if isinstance(t, str)), None)
    return title.strip() if isinstance(title, str) and title.strip() else item


def _scan_archives(data: dict[str, object]) -> list[str]:
    files = data.get("files")
    names = [f.get("name") for f in files if isinstance(f, dict)] if isinstance(files, list) else []
    archives = sorted(n for n in names if isinstance(n, str) and _SCAN_ARCHIVE.search(n))
    if not archives:
        raise ResolveError("this archive.org item has no page scans (no *_jp2.zip)")
    return archives


def _members(http: HttpClient, item: str, archive: str) -> list[str]:
    """Image files inside the archive, from archive.org's listing page, in name order."""
    listing = _get(http, f"https://archive.org/download/{item}/{archive}/", "scan listing").decode("utf-8", "replace")
    prefix = f"/download/{item}/{archive}/"
    found = {unquote(h.split(prefix, 1)[1]) for h in re.findall(r'href="([^"]+\.jp2)"', listing) if prefix in h}
    return sorted(found)


class ArchiveOrgProvider(BaseProvider):
    name = "archive.org"

    def matches(self, url: str) -> bool:
        return _identifier(url) is not None

    def resolve(self, url: str, http: HttpClient) -> Document:
        item = _identifier(url)
        if item is None:
            raise ResolveError(f"not an archive.org item URL: {url}")
        data = _metadata(http, item)
        pages: list[Page] = []
        for archive in _scan_archives(data):
            for member in _members(http, item, archive):
                path = quote(f"{item}/{archive}/{member}", safe="")
                pages.append(Page(len(pages) + 1, member.rsplit("/", 1)[-1], _IMAGE.format(path=path)))
        if not pages:
            raise ResolveError("the scan archive lists no page images")
        return Document(self.name, item, _title(data, item), url.strip(), tuple(pages))


PROVIDER = ArchiveOrgProvider()
