"""archive.org provider: item URL -> the page scans of its JP2 archives, as IIIF images or the JP2 files themselves.

Scanned books usually carry two archives of the same pages: `*_jp2.zip` (cropped and straightened) and
`*_orig_jp2.tar` (as scanned). Pages come from the first; the second is offered as the "original" variant.
"""

from __future__ import annotations

import json
import re
from urllib.parse import quote, unquote

from scandl.errors import HttpStatusError, ResolveError
from scandl.provider_api import BaseProvider
from scandl.types import Document, HttpClient, Page, Variant

_URL_RE = re.compile(
    r"^https?://(?:www\.)?archive\.org/(?:details|download|embed|stream)/([A-Za-z0-9._-]+)", re.IGNORECASE
)
_SCAN_ARCHIVE = re.compile(r"_jp2\.(?:zip|tar)$")
_ORIGINAL_ARCHIVE = re.compile(r"_orig_jp2\.(?:zip|tar)$")
_IIIF = "https://iiif.archive.org/image/iiif/3/{path}/full/max/0/default"
_FILE = "https://archive.org/download/{item}/{archive}/{member}"

type Member = tuple[str, str]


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


def _scan_archives(data: dict[str, object]) -> tuple[list[str], list[str]]:
    """(archives the pages come from, archives the original files come from)."""
    files = data.get("files")
    names = [f.get("name") for f in files if isinstance(f, dict)] if isinstance(files, list) else []
    scans = sorted(n for n in names if isinstance(n, str) and _SCAN_ARCHIVE.search(n))
    originals = [n for n in scans if _ORIGINAL_ARCHIVE.search(n)]
    processed = [n for n in scans if n not in originals]
    if not scans:
        raise ResolveError("this archive.org item has no page scans (no *_jp2.zip)")
    return processed or originals, originals or processed


def _members(http: HttpClient, item: str, archives: list[str]) -> list[Member]:
    """(archive, image file) of every page in the archives, from archive.org's listing pages, in name order."""
    found: list[Member] = []
    for archive in archives:
        listing = _get(http, f"https://archive.org/download/{item}/{archive}/", "scan listing").decode("utf-8", "replace")
        prefix = f"/download/{item}/{archive}/"
        names = {unquote(h.split(prefix, 1)[1]) for h in re.findall(r'href="([^"]+\.jp2)"', listing) if prefix in h}
        found.extend((archive, name) for name in sorted(names))
    return found


def _pages(item: str, scans: list[Member], originals: list[Member]) -> tuple[Page, ...]:
    pages = []
    for position, (archive, member) in enumerate(scans, start=1):
        image = _IIIF.format(path=quote(f"{item}/{archive}/{member}", safe=""))
        original = None
        if originals:
            source, name = originals[position - 1]
            original = Variant(_FILE.format(item=item, archive=source, member=quote(name, safe="")), "jp2")
        label = member.rsplit("/", 1)[-1]
        pages.append(Page(position, label, f"{image}.jpg", lossless=Variant(f"{image}.png", "png"), original=original))
    return tuple(pages)


class ArchiveOrgProvider(BaseProvider):
    name = "archive.org"

    def matches(self, url: str) -> bool:
        return _identifier(url) is not None

    def resolve(self, url: str, http: HttpClient) -> Document:
        item = _identifier(url)
        if item is None:
            raise ResolveError(f"not an archive.org item URL: {url}")
        data = _metadata(http, item)
        page_archives, original_archives = _scan_archives(data)
        scans = _members(http, item, page_archives)
        if not scans:
            raise ResolveError("the scan archive lists no page images")
        originals = scans if original_archives == page_archives else _members(http, item, original_archives)
        # Pages pair with originals by position, which only means something when both archives count the same.
        pages = _pages(item, scans, originals if len(originals) == len(scans) else [])
        return Document(self.name, item, _title(data, item), url.strip(), pages)


PROVIDER = ArchiveOrgProvider()
