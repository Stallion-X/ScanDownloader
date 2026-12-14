import json
from pathlib import Path

import pytest

from scandl.errors import HttpStatusError, ResolveError
from scandl.providers.digital_commonwealth import PROVIDER
from scandl.types import HttpResponse, Variant

MANIFEST = (Path(__file__).parent / "fixtures" / "digital_commonwealth_manifest_gb19kw87p.json").read_bytes()
VIEWER = "https://www.digitalcommonwealth.org/book_viewer/commonwealth:gb19kw87p#?xywh=-6434%2C-530%2C19935%2C10584"
FIRST = "commonwealth:vd671p245"


class FakeHttp:
    def __init__(self, body: bytes = MANIFEST, status: int = 200) -> None:
        self.body, self.status = body, status
        self.gets: list[str] = []

    def get(self, url, headers=None, timeout_s=None) -> HttpResponse:
        self.gets.append(url)
        return HttpResponse(self.status, self.body)

    def exchange(self, url, message, accept) -> str:
        raise AssertionError("not used")


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        (VIEWER, True),
        ("https://www.digitalcommonwealth.org/book_viewer/commonwealth:z029xj88h#?xywh=-4897%2C-298%2C14352%2C6204", True),
        ("https://www.digitalcommonwealth.org/search/commonwealth:gb19kw87p", True),
        ("https://www.digitalcommonwealth.org/search/commonwealth:gb19kw87p/manifest.json", True),
        ("https://ark.digitalcommonwealth.org/ark:/50959/gb19kw87p", True),
        ("https://digitalcommonwealth.org/search/commonwealth:gb19kw87p?q=berlioz", True),
        ("https://www.digitalcommonwealth.org/search?q=berlioz", False),
        ("https://www.digitalcommonwealth.org/search/commonwealth:short", False),
        ("https://www.digitalcommonwealth.org/search/commonwealth:gb19kw87pxx", False),
        ("https://www.digitalcommonwealth.org.evil.com/search/commonwealth:gb19kw87p", False),
        ("https://evil.com/?u=https://www.digitalcommonwealth.org/search/commonwealth:gb19kw87p", False),
    ],
)
def test_matches(url: str, ok: bool) -> None:
    assert PROVIDER.matches(url) is ok


def test_viewer_link_resolves_to_full_size_iiif_pages_with_a_jp2_original() -> None:
    http = FakeHttp()
    doc = PROVIDER.resolve(VIEWER, http)
    assert http.gets == ["https://www.digitalcommonwealth.org/search/commonwealth:gb19kw87p/manifest.json"]
    assert (doc.provider, doc.doc_id) == ("digitalcommonwealth", "gb19kw87p")
    assert doc.title == "Phantastische symphonie fu\u0308r grosses Orchester, op. 18"
    assert [p.index for p in doc.pages] == [1, 2, 3]
    first = doc.pages[0]
    assert first.url == f"https://iiif.digitalcommonwealth.org/iiif/2/{FIRST}/full/full/0/default.jpg"
    assert first.lossless is None
    assert first.original == Variant(f"https://bpldcassets.blob.core.windows.net/derivatives/images/{FIRST}/image_service.jp2", "jp2")


def test_every_page_gets_its_own_image() -> None:
    doc = PROVIDER.resolve(VIEWER, FakeHttp())
    assert len({p.url for p in doc.pages}) == 3 == len({p.original.url for p in doc.pages})


def _manifest(**changes: object) -> bytes:
    data = json.loads(MANIFEST)
    data.update(changes)
    return json.dumps(data).encode()


def test_a_manifest_without_a_label_falls_back_to_the_record_id() -> None:
    assert PROVIDER.resolve(VIEWER, FakeHttp(_manifest(label=None))).title == "gb19kw87p"


def test_failures_are_typed() -> None:
    with pytest.raises(HttpStatusError):
        PROVIDER.resolve(VIEWER, FakeHttp(status=403))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(VIEWER, FakeHttp(b"<html>Anubis</html>"))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(VIEWER, FakeHttp(_manifest(sequences=[{"canvases": []}])))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(VIEWER, FakeHttp(_manifest(sequences=[{"canvases": [{"images": []}]}])))
    with pytest.raises(ResolveError):
        PROVIDER.resolve("https://www.digitalcommonwealth.org/search?q=x", FakeHttp())
