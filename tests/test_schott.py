import io
import json
import zipfile

import pytest

from scandl.errors import HttpStatusError, ResolveError
from scandl.providers.schott import PROVIDER, is_valid_xod
from scandl.types import HttpResponse

DOC = "https://schott-production.s3.eu-central-1.amazonaws.com/previews/element/151882/preview/151882.pdf"
PAGE_HTML = f"""<html><head><title>Preview&#x3A;&#x20;Sinfonie&#x20;in&#x20;E-Dur</title></head><body>
<apryse-viewer id="wc-apryse-viewer" initialdoc="{DOC}" webviewerserverurl="https://preview.schott-music.com"></apryse-viewer>
</body></html>"""
XOD_PATH = "data/Xod/Fetched/uyJSBTzBE6E4XibXZc8ASTfxKRn-YR4C6XD9ldWPW38\\u003d.pdf.xod"


class FakeHttp:
    def __init__(self, status: int = 200, html: str = PAGE_HTML, reply: str | None = None) -> None:
        self.status, self.html = status, html
        self.reply = reply or '{"t":"xod","data":{"url":"' + XOD_PATH + '"}}'
        self.gets: list[str] = []
        self.sent: list[tuple[str, str]] = []

    def get(self, url, headers=None, timeout_s=None) -> HttpResponse:
        self.gets.append(url)
        return HttpResponse(self.status, self.html.encode())

    def exchange(self, url, message, accept) -> str:
        self.sent.append((url, message))
        noise = ['{"t":"config","data":{}}', '{"t":"progress","data":{"bytes":1}}', "not json"]
        assert not any(accept(m) for m in noise)
        assert accept(self.reply)
        return self.reply


@pytest.mark.parametrize(
    ("url", "doc_id"),
    [
        ("https://www.schott-music.com/en/pdfpreview/index/view/id/151882/", "151882"),
        ("https://www.schott-music.com/de/pdfpreview/index/view/id/153017", "153017"),
        ("  https://schott-music.com/pdfpreview/index/view/id/42/#x  ", "42"),
        ("https://www.schott-music.com/en/some-score.html", None),
        ("https://evil.com/en/pdfpreview/index/view/id/1/", None),
    ],
)
def test_matches_preview_urls_only(url: str, doc_id: str | None) -> None:
    assert PROVIDER.matches(url) is (doc_id is not None)


def test_resolve_asks_the_preview_server_for_the_xod() -> None:
    http = FakeHttp()
    doc = PROVIDER.resolve("https://www.schott-music.com/de/pdfpreview/index/view/id/151882/", http)
    assert http.gets == ["https://www.schott-music.com/en/pdfpreview/index/view/id/151882/"]
    socket, message = http.sent[0]
    assert socket.startswith("wss://preview.schott-music.com/blackbox/ws?bcid=")
    sent = json.loads(message)
    assert sent["t"] == "xod" and sent["ext"] == "pdf"
    assert sent["uri"] == "https%3A%2F%2Fschott-production.s3.eu-central-1.amazonaws.com%2Fpreviews%2Felement%2F151882%2Fpreview%2F151882.pdf"
    assert (doc.provider, doc.doc_id, doc.title) == ("schott", "151882", "Sinfonie in E-Dur")
    (page,) = doc.pages
    assert page.ext == "xod"
    assert page.url == "https://preview.schott-music.com/data/Xod/Fetched/uyJSBTzBE6E4XibXZc8ASTfxKRn-YR4C6XD9ldWPW38=.pdf.xod"


def test_blocked_page_is_an_http_status_error() -> None:
    with pytest.raises(HttpStatusError) as info:
        PROVIDER.resolve("https://www.schott-music.com/en/pdfpreview/index/view/id/1/", FakeHttp(status=403))
    assert info.value.blocked


@pytest.mark.parametrize(
    "http",
    [
        FakeHttp(html="<html><title>Preview: X</title></html>"),
        FakeHttp(reply='{"t":"xod","err":"conversion failed"}'),
        FakeHttp(reply='{"t":"xod","data":{}}'),
        FakeHttp(html=PAGE_HTML.replace("https://preview", "http://preview")),
    ],
)
def test_unusable_page_or_reply_is_a_resolve_error(http: FakeHttp) -> None:
    with pytest.raises(ResolveError):
        PROVIDER.resolve("https://www.schott-music.com/en/pdfpreview/index/view/id/1/", http)


def _xod_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("FixedDocumentSequence.fdseq", "<FixedDocumentSequence/>")
        archive.writestr("Pages/1.xaml", "x" * 5000)
    return buffer.getvalue()


def test_xod_validation_rejects_truncated_and_foreign_files() -> None:
    data = _xod_bytes()
    assert is_valid_xod(data)
    assert not is_valid_xod(data[: len(data) // 2])
    assert not is_valid_xod(b"\xff\xd8" + data[2:])
    other = io.BytesIO()
    with zipfile.ZipFile(other, "w") as archive:
        archive.writestr("a.txt", "x")
    assert not is_valid_xod(other.getvalue())
