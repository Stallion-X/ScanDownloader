import json
from pathlib import Path

import pytest

from scandl.errors import HttpStatusError, ResolveError
from scandl.providers.hgz import PROVIDER
from scandl.types import HttpResponse

MANIFEST = (Path(__file__).parent / "fixtures" / "hgz_manifest_13411.json").read_bytes()
RECORD = "https://hgz.eindigo.net/?pr=i&id=13411"
VIEWER = "https://hgz.eindigo.net/?pr=iiif.v.a&id=13411"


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
        (RECORD, True),
        (VIEWER, True),
        ("https://hgz.eindigo.net/?pr=i&id=13411&lang=hr", True),
        ("https://hgz.eindigo.net/?pr=i", False),
        ("https://hgz.eindigo.net/?pr=i&id=abc", False),
        ("https://hgz.eindigo.net/?pr=search&id=13411", False),
        ("https://hgz.eindigo.net/", False),
        ("https://hgz.eindigo.net.evil.com/?pr=i&id=13411", False),
        ("https://evil.com/?next=hgz.eindigo.net/?pr=i&id=13411", False),
    ],
)
def test_matches(url: str, ok: bool) -> None:
    assert PROVIDER.matches(url) is ok


@pytest.mark.parametrize("url", [RECORD, VIEWER])
def test_record_and_viewer_links_resolve_to_the_direct_page_images(url: str) -> None:
    http = FakeHttp()
    doc = PROVIDER.resolve(url, http)
    assert http.gets == ["https://hgz.eindigo.net/api.php?pr=iiif&id=13411"]
    assert (doc.provider, doc.doc_id) == ("hgz", "13411")
    assert doc.title == "Symphonie für grosses Orchester, I. II. u. III. Satz"
    assert [p.index for p in doc.pages] == [1, 2, 3]
    assert doc.pages[0].label == "Hgz_Dora_Pejacevic_2022_5339-5340"
    assert doc.pages[0].url == "https://hgz.eindigo.net/admin/api.php?storage=iiif.i&pi=25912"


def _manifest(**changes: object) -> bytes:
    data = json.loads(MANIFEST)
    data.update(changes)
    return json.dumps(data).encode()


def test_a_manifest_without_a_label_falls_back_to_the_record_id() -> None:
    doc = PROVIDER.resolve(RECORD, FakeHttp(_manifest(label=["not", "a", "string"])))
    assert doc.title == "13411"


def test_failures_are_typed() -> None:
    with pytest.raises(HttpStatusError):
        PROVIDER.resolve(RECORD, FakeHttp(status=403))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(RECORD, FakeHttp(b"<html>not json</html>"))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(RECORD, FakeHttp(_manifest(sequences=[{"canvases": []}])))
    with pytest.raises(ResolveError):
        PROVIDER.resolve(RECORD, FakeHttp(_manifest(sequences=[{"canvases": [{"images": []}]}])))
    with pytest.raises(ResolveError):
        PROVIDER.resolve("https://hgz.eindigo.net/?pr=i&id=x", FakeHttp())
