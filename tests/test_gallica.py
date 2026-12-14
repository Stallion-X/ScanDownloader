import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from scandl.errors import HttpStatusError, ResolveError
from scandl.http import make_client
from scandl.providers.gallica import GallicaProvider
from scandl.types import HttpResponse, ProxyMode, ProxySetting, Variant

FIXTURE = Path(__file__).parent / "fixtures" / "gallica_manifest_btv1b108641762.json"
ARK = "btv1b108641762"


class FakeHttp:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body
        self.requested: list[str] = []

    def get(
        self, url: str, headers: Mapping[str, str] | None = None, timeout_s: float | None = None
    ) -> HttpResponse:
        self.requested.append(url)
        return HttpResponse(self.status, self.body)


def _fixture_http() -> FakeHttp:
    return FakeHttp(200, FIXTURE.read_bytes())


@pytest.mark.parametrize(
    ("url", "ark"),
    [
        ("https://gallica.bnf.fr/ark:/12148/btv1b525289021?rk=85837;2", "btv1b525289021"),
        ("https://gallica.bnf.fr/ark:/12148/btv1b52523707s/f8.item.r=orchestre", "btv1b52523707s"),
        ("  https://gallica.bnf.fr/ark:/12148/btv1b108641762/f1.item.r=Andr%C3%A9%20Caplet.zoom#\n", ARK),
    ],
)
def test_url_forms_resolve_the_same_ark(url: str, ark: str) -> None:
    http = _fixture_http()
    provider = GallicaProvider()
    assert provider.matches(url)
    provider.resolve(url, http)
    assert http.requested == [f"https://gallica.bnf.fr/iiif/ark:/12148/{ark}/manifest.json"]


@pytest.mark.parametrize(
    "url",
    ["", "garbage", "https://example.org/ark:/12148/btv1b108641762", "https://gallica.bnf.fr/", "https://gallica.bnf.fr/ark:/12148/"],
)
def test_rejects_foreign_or_malformed(url: str) -> None:
    assert not GallicaProvider().matches(url)


def test_resolve_fixture_builds_native_width_pages() -> None:
    manifest = json.loads(FIXTURE.read_bytes())
    canvases = manifest["sequences"][0]["canvases"]
    doc = GallicaProvider().resolve(f"https://gallica.bnf.fr/ark:/12148/{ARK}", _fixture_http())
    assert doc.provider == "gallica" and doc.doc_id == ARK
    assert doc.title and doc.title != ARK
    assert [p.index for p in doc.pages] == list(range(1, 14))
    for page, canvas in zip(doc.pages, canvases, strict=True):
        service = canvas["images"][0]["resource"]["service"]["@id"]
        assert page.url == f"{service}/full/{canvas['width']},/0/native.jpg"
        assert page.lossless == Variant(f"{service}/full/{canvas['width']},/0/native.png", "png")
        assert "/full/full/" not in page.url


def test_title_prefers_metadata_title_then_label_then_ark() -> None:
    canvas = {"width": 10, "label": "x", "images": [{"resource": {"service": {"@id": "https://h/iiif/a/f1"}}}]}
    base = {"sequences": [{"canvases": [canvas]}]}
    url = "https://gallica.bnf.fr/ark:/12148/bpt6k123"

    def title(extra: dict[str, object]) -> str:
        return GallicaProvider().resolve(url, FakeHttp(200, json.dumps({**base, **extra}).encode())).title

    listed = [{"label": "Title", "value": [{"@value": "Le Titre", "@language": "fr"}]}]
    assert title({"metadata": listed, "label": "L"}) == "Le Titre"
    assert title({"metadata": [{"label": "Title", "value": "Plain"}]}) == "Plain"
    assert title({"label": "L"}) == "L"
    assert title({}) == "bpt6k123"


def test_canvas_width_falls_back_to_image_resource_then_fails() -> None:
    def page_url(canvas: dict[str, object]) -> str:
        body = json.dumps({"sequences": [{"canvases": [canvas]}]}).encode()
        doc = GallicaProvider().resolve("https://gallica.bnf.fr/ark:/12148/bpt6k1", FakeHttp(200, body))
        return doc.pages[0].url

    service = {"@id": "https://h/iiif/a/f1/"}
    assert page_url({"images": [{"resource": {"service": service, "width": 77}}]}) == "https://h/iiif/a/f1/full/77,/0/native.jpg"
    with pytest.raises(ResolveError):
        page_url({"images": [{"resource": {"service": service}}]})


def test_non_200_raises_http_status_error() -> None:
    with pytest.raises(HttpStatusError) as info:
        GallicaProvider().resolve(f"https://gallica.bnf.fr/ark:/12148/{ARK}", FakeHttp(404, b"nope"))
    assert info.value.status == 404


@pytest.mark.parametrize(
    "body",
    [b"{not json", b"[]", b"{}", b'{"sequences": []}', b'{"sequences": [{"canvases": []}]}',
     b'{"sequences": [{"canvases": [{"width": 5, "images": [{"resource": {}}]}]}]}'],
)
def test_malformed_manifest_raises_resolve_error(body: bytes) -> None:
    with pytest.raises(ResolveError):
        GallicaProvider().resolve(f"https://gallica.bnf.fr/ark:/12148/{ARK}", FakeHttp(200, body))


@pytest.mark.live
def test_live_resolve_through_proxy() -> None:
    client = make_client(ProxySetting(ProxyMode.CUSTOM, "http://127.0.0.1:10809"), 60)
    doc = GallicaProvider().resolve(f"https://gallica.bnf.fr/ark:/12148/{ARK}", client)
    assert len(doc.pages) == 13
