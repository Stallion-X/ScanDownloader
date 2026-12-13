import json
from pathlib import Path

import pytest

from scandl.errors import HttpStatusError, ResolveError
from scandl.providers.archive_org import PROVIDER
from scandl.types import HttpResponse

FIXTURES = Path(__file__).parent / "fixtures"
ITEM = "cd_centones-meae-urbi_onute-narbutaite-rigina-macite-ignas-misir"
ZIP = f"{ITEM}_jp2.zip"
METADATA = (FIXTURES / "archive_org_metadata_centones.json").read_bytes()
LISTING = (FIXTURES / "archive_org_listing_centones.html").read_bytes()
URL = f"https://archive.org/details/{ITEM}"


class FakeHttp:
    def __init__(self, metadata: bytes = METADATA, listing: bytes = LISTING, status: int = 200) -> None:
        self.metadata, self.listing, self.status = metadata, listing, status
        self.gets: list[str] = []

    def get(self, url, headers=None, timeout_s=None) -> HttpResponse:
        self.gets.append(url)
        if url == f"https://archive.org/metadata/{ITEM}":
            return HttpResponse(self.status, self.metadata)
        if url == f"https://archive.org/download/{ITEM}/{ZIP}/":
            return HttpResponse(self.status, self.listing)
        return HttpResponse(404, b"")

    def exchange(self, url, message, accept) -> str:
        raise AssertionError("not used")


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        (URL, True),
        (f"https://www.archive.org/details/{ITEM}/page/n5/mode/2up", True),
        (f"https://archive.org/download/{ITEM}/{ZIP}", True),
        ("https://archive.org/search?query=chopin", False),
        ("https://archive.org/details/", False),
        ("https://web.archive.org/web/2020/https://example.com/", False),
        (f"https://archive.org.evil.com/details/{ITEM}", False),
    ],
)
def test_matches(url: str, ok: bool) -> None:
    assert PROVIDER.matches(url) is ok


def test_item_resolves_to_full_size_iiif_pages() -> None:
    http = FakeHttp()
    doc = PROVIDER.resolve(URL, http)
    assert http.gets == [f"https://archive.org/metadata/{ITEM}", f"https://archive.org/download/{ITEM}/{ZIP}/"]
    assert (doc.provider, doc.doc_id, doc.title) == ("archive.org", ITEM, "Centones Meae Urbi")
    assert [p.index for p in doc.pages] == [1, 2, 3]
    member = f"{ITEM}%2F{ZIP}%2F{ITEM}_jp2%2F{ITEM}_0000.jp2"
    assert doc.pages[0].url == f"https://iiif.archive.org/image/iiif/3/{member}/full/max/0/default.jpg"


def test_pages_follow_name_order_not_listing_order() -> None:
    backwards = "\n".join(reversed(LISTING.decode("utf-8").splitlines())).encode("utf-8")
    doc = PROVIDER.resolve(URL, FakeHttp(listing=backwards))
    assert [p.label for p in doc.pages] == [f"{ITEM}_000{n}.jp2" for n in range(3)]


def test_failures_are_typed() -> None:
    with pytest.raises(HttpStatusError):
        PROVIDER.resolve(URL, FakeHttp(status=403))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(URL, FakeHttp(metadata=b"{}"))
    no_scans = json.dumps({"files": [{"name": f"{ITEM}.pdf"}]}).encode()
    with pytest.raises(ResolveError):
        PROVIDER.resolve(URL, FakeHttp(metadata=no_scans))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(URL, FakeHttp(listing=b"<html></html>"))
