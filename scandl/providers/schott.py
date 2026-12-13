"""Schott Music provider: a pdfpreview page -> the preview server's XOD of that preview PDF.

The preview viewer (Apryse WebViewer) never exposes the PDF itself. Its server converts the PDF
to XOD on request over a WebSocket and then serves the XOD file; the packager turns it into a PDF.
"""

from __future__ import annotations

import io
import json
import re
import secrets
import zipfile
from html import unescape
from urllib.parse import quote, urljoin, urlparse

from scandl.errors import HttpStatusError, ResolveError
from scandl.provider_api import BaseProvider
from scandl.types import Document, HttpClient, Page

_URL_RE = re.compile(
    r"^https?://(?:www\.)?schott-music\.com/(?:[a-z]{2}/)?pdfpreview/index/view/id/(\d+)", re.IGNORECASE
)
_PAGE = "https://www.schott-music.com/en/pdfpreview/index/view/id/{doc_id}/"
_DOC_RE = re.compile(r'initialdoc\s*[=:]\s*"([^"]+)"', re.IGNORECASE)
_SERVER_RE = re.compile(r'webviewerserverurl\s*[=:]\s*"([^"]+)"', re.IGNORECASE)
_TITLE_RE = re.compile(r"<title>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_PREVIEW_PREFIX = re.compile(r"^\s*(?:preview|vorschau|aperçu|anteprima)\s*:\s*", re.IGNORECASE)
_XOD_MARKER = "FixedDocumentSequence.fdseq"


def _doc_id(url: str) -> str | None:
    found = _URL_RE.match(url.strip())
    return found.group(1) if found else None


def _attribute(pattern: re.Pattern[str], html: str, what: str) -> str:
    found = pattern.search(html)
    if found is None:
        raise ResolveError(f"preview page has no {what}; the page layout may have changed")
    return unescape(found.group(1)).strip()


def _title(html: str, doc_id: str) -> str:
    found = _TITLE_RE.search(html)
    title = _PREVIEW_PREFIX.sub("", unescape(found.group(1))).strip() if found else ""
    return title or doc_id


def _socket_url(server: str) -> str:
    parsed = urlparse(server)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ResolveError(f"unexpected preview server address: {server}")
    return f"wss://{parsed.netloc}/blackbox/ws?bcid={secrets.token_urlsafe(6)}"


def _xod_request(doc_url: str) -> str:
    return json.dumps({
        "t": "xod",
        "uri": quote(doc_url, safe=""),
        "ext": "pdf",
        "c": {"internal": {"withCredentials": True}, "headers": {}},
    })


def _is_xod_reply(message: str) -> bool:
    try:
        reply = json.loads(message)
    except ValueError:
        return False
    return isinstance(reply, dict) and reply.get("t") == "xod"


def _xod_url(server: str, reply: str) -> str:
    answer = json.loads(reply)
    if answer.get("err"):
        raise ResolveError(f"the preview server could not convert the document: {answer['err']}")
    data = answer.get("data")
    path = data.get("url") if isinstance(data, dict) else None
    if not isinstance(path, str) or not path:
        raise ResolveError("the preview server sent no XOD address")
    return urljoin(server.rstrip("/") + "/", path)


def is_valid_xod(data: bytes) -> bool:
    """A complete XOD: a readable zip (central directory present) holding an XPS document."""
    if data[:4] != b"PK\x03\x04":
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return _XOD_MARKER in archive.namelist()
    except zipfile.BadZipFile:
        return False


class SchottProvider(BaseProvider):
    name = "schott"

    def matches(self, url: str) -> bool:
        return _doc_id(url) is not None

    def resolve(self, url: str, http: HttpClient) -> Document:
        doc_id = _doc_id(url)
        if doc_id is None:
            raise ResolveError(f"not a Schott preview URL: {url}")
        response = http.get(_PAGE.format(doc_id=doc_id))
        if response.status != 200:
            raise HttpStatusError(f"preview page request failed with HTTP {response.status}", response.status)
        html = response.content.decode("utf-8", "replace")
        doc_url = _attribute(_DOC_RE, html, "document address (initialDoc)")
        server = _attribute(_SERVER_RE, html, "preview server address")
        reply = http.exchange(_socket_url(server), _xod_request(doc_url), _is_xod_reply)
        page = Page(index=1, label="xod", url=_xod_url(server, reply), ext="xod")
        return Document(self.name, doc_id, _title(html, doc_id), url.strip(), (page,))

    def validate_page(self, data: bytes) -> bool:
        return is_valid_xod(data)


PROVIDER = SchottProvider()
