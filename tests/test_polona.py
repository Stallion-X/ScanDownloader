from pathlib import Path

import pytest

from scandl.errors import HttpStatusError, ResolveError
from scandl.providers.polona import PROVIDER
from scandl.types import HttpResponse, Variant

FIXTURES = Path(__file__).parent / "fixtures"
UUID = "6b015c50-60df-45d0-9249-bfd53b0f5c53"
CONTENTS = (FIXTURES / "polona_contents_6b015c50.json").read_bytes()
DETAILS = (FIXTURES / "polona_details_6b015c50.json").read_bytes()
ITEM = "https://polona.pl/item/cztery-preludia-na-fortepian-op-1-1955,MTI3NjE2NzU4/11/#info:metadata"


class FakeHttp:
    def __init__(self, contents: bytes = CONTENTS, status: int = 200) -> None:
        self.contents, self.status = contents, status
        self.gets: list[str] = []

    def get(self, url, headers=None, timeout_s=None) -> HttpResponse:
        self.gets.append(url)
        if url.endswith("/new-id/127616758"):
            return HttpResponse(self.status, f'"{UUID}"'.encode())
        if url.endswith("/front-office-details"):
            return HttpResponse(self.status, DETAILS)
        if url.endswith("/contents"):
            return HttpResponse(self.status, self.contents)
        return HttpResponse(404, b"")

    def exchange(self, url, message, accept) -> str:
        raise AssertionError("not used")


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        (ITEM, True),
        ("https://polona.pl/item/MTI3NjE2NzU4", True),
        (f"https://polona.pl/item-view/{UUID}?page=11", True),
        (f"https://polona.pl/preview/{UUID}", True),
        ("https://polona.pl/preview/not-a-uuid", False),
        ("https://polona.pl/search?query=chopin", False),
        ("https://polona.pl.evil.com/item/x,MTI3NjE2NzU4", False),
    ],
)
def test_matches(url: str, ok: bool) -> None:
    assert PROVIDER.matches(url) is ok


def test_item_url_resolves_to_full_size_iiif_pages() -> None:
    http = FakeHttp()
    doc = PROVIDER.resolve(ITEM, http)
    assert http.gets[0].endswith("/digital-objects/new-id/127616758")
    assert (doc.provider, doc.doc_id, doc.title) == ("polona", UUID, "Cztery preludia : na fortepian : op. 1 : (1955)")
    assert [p.index for p in doc.pages] == [1, 2, 3]
    assert doc.pages[0].url == "https://polona.pl/iiif/3/6a4e152c-b32c-46b7-9e39-cc411ef4e199/full/max/0/default.jpg"


@pytest.mark.parametrize("kind", ["item-view", "preview"])
def test_viewer_url_skips_the_id_lookup(kind: str) -> None:
    http = FakeHttp()
    PROVIDER.resolve(f"https://polona.pl/{kind}/{UUID}?page=2", http)
    assert not any("new-id" in u for u in http.gets)


def test_every_page_also_offers_the_lossless_png() -> None:
    first = PROVIDER.resolve(ITEM, FakeHttp()).pages[0]
    assert first.url.endswith("/full/max/0/default.jpg")
    assert first.lossless == Variant(first.url.removesuffix(".jpg") + ".png", "png")


def test_failures_are_typed() -> None:
    with pytest.raises(HttpStatusError):
        PROVIDER.resolve(ITEM, FakeHttp(status=403))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(ITEM, FakeHttp(contents=b'{"shared": false, "pages": []}'))
    with pytest.raises(ResolveError):
        PROVIDER.resolve("https://polona.pl/item/x,bm90LWEtbnVtYmVy", FakeHttp())
