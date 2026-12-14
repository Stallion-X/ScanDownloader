from pathlib import Path

import pytest

from scandl.errors import HttpStatusError, NetworkError, ResolveError
from scandl.providers.kbr import PROVIDER, unpack
from scandl.types import HttpResponse

FIXTURE = (Path(__file__).parent / "fixtures" / "kbr_zoomload_12835711_01.txt").read_text(encoding="utf-8")
MAP = "B/2/8/3/5/7/1/1/0000-00-00_01/"
RECORD_HTML = """<html><head><title>Concerto n&#176; 2 en si mineur - Belgica</title></head><body>
<a href="https://uurl.kbr.be/1842245">Consulter</a> <a href="https://uurl.kbr.be/1842366">Consulter</a>
<a href="https://uurl.kbr.be/1842245">Consulter</a></body></html>"""


def _uurl_html(part: str) -> str:
    return f'<iframe src="https://viewerd.kbr.be/gallery.php?map=B/2/8/3/5/7/1/1/0000-00-00_{part}/"></iframe>'


class FakeHttp:
    def __init__(self, statuses: dict[str, int] | None = None) -> None:
        self.statuses = statuses or {}
        self.gets: list[str] = []

    def get(self, url, headers=None, timeout_s=None) -> HttpResponse:
        self.gets.append(url)
        status = next((s for key, s in self.statuses.items() if key in url), 200)
        if "SYRACUSE" in url:
            body = RECORD_HTML
        elif "uurl.kbr.be/1842245" in url:
            body = _uurl_html("01")
        elif "uurl.kbr.be/1842366" in url:
            body = _uurl_html("02")
        else:
            body = FIXTURE
        return HttpResponse(status, body.encode())

    def exchange(self, url, message, accept) -> str:
        raise AssertionError("not used")


def test_unpacked_viewer_data_lists_every_page() -> None:
    config = unpack(FIXTURE)
    assert config.count("'img':'BE-KBR00_B-12835711_0000-00-00_01_") == 156
    with pytest.raises(ResolveError):
        unpack("<html>no viewer here</html>")


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://belgica.kbr.be/BELGICA/doc/SYRACUSE/12835711", True),
        ("https://uurl.kbr.be/1842245", True),
        (f"https://viewerd.kbr.be/gallery.php?map={MAP}", True),
        ("https://belgica.kbr.be/BELGICA/search", False),
        ("https://uurl.kbr.be.evil.com/1", False),
    ],
)
def test_matches(url: str, ok: bool) -> None:
    assert PROVIDER.matches(url) is ok


def test_viewer_url_gives_full_resolution_tile_grids() -> None:
    doc = PROVIDER.resolve(f"https://viewerd.kbr.be/gallery.php?map={MAP}", FakeHttp())
    assert len(doc.pages) == 156 and [p.index for p in doc.pages[:3]] == [1, 2, 3]
    first = doc.pages[0].tiles
    assert first is not None and (first.width, first.height, first.size) == (3520, 4525, 768)
    assert first.url == ("https://viewerd.kbr.be/display/B/2/8/3/5/7/1/1/0000-00-00_01/zoomtiles/"
                         "BE-KBR00_B-12835711_0000-00-00_01_0001/2-{x}-{y}.jpg")
    small = next(p.tiles for p in doc.pages if p.tiles and max(p.tiles.width, p.tiles.height) < 3072)
    assert small.url.endswith("/1-{x}-{y}.jpg")


def test_record_concatenates_its_parts_in_order() -> None:
    http = FakeHttp()
    doc = PROVIDER.resolve("https://belgica.kbr.be/BELGICA/doc/SYRACUSE/12835711", http)
    assert (doc.doc_id, doc.title) == ("12835711", "Concerto n° 2 en si mineur")
    assert sum("uurl.kbr.be" in u for u in http.gets) == 2
    assert len(doc.pages) == 312 and doc.pages[-1].index == 312


def test_a_dropped_connection_is_retried_per_request() -> None:
    http = FakeHttp()
    served = http.get
    attempts: list[str] = []

    def drop_every_first_try(url, headers=None, timeout_s=None) -> HttpResponse:
        attempts.append(url)
        if attempts.count(url) == 1:
            raise NetworkError("TLS error")
        return served(url, headers, timeout_s)

    http.get = drop_every_first_try
    doc = PROVIDER.resolve("https://belgica.kbr.be/BELGICA/doc/SYRACUSE/12835711", http)
    assert len(doc.pages) == 312
    assert len(attempts) == 2 * 5


def test_a_dead_connection_gives_up_with_a_typed_error() -> None:
    http = FakeHttp()
    attempts: list[str] = []

    def always_down(url, headers=None, timeout_s=None) -> HttpResponse:
        attempts.append(url)
        raise NetworkError("TLS error")

    http.get = always_down
    with pytest.raises(NetworkError):
        PROVIDER.resolve("https://belgica.kbr.be/BELGICA/doc/SYRACUSE/12835711", http)
    assert len(attempts) == 5


def test_blocked_or_empty_record_is_reported() -> None:
    with pytest.raises(HttpStatusError):
        PROVIDER.resolve("https://belgica.kbr.be/BELGICA/doc/SYRACUSE/1", FakeHttp({"SYRACUSE": 403}))
    http = FakeHttp()
    http.get = lambda url, headers=None, timeout_s=None: HttpResponse(200, b"<html><title>x</title></html>")
    with pytest.raises(ResolveError):
        PROVIDER.resolve("https://belgica.kbr.be/BELGICA/doc/SYRACUSE/1", http)
