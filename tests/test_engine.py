from __future__ import annotations

import dataclasses
import io
import threading
from pathlib import Path

import pytest
from PIL import Image
from fakeserver import (
    VALID_JPEG,
    FakeProvider,
    FakeServer,
    Fault,
    UrllibClient,
    join_threads,
)

from scandl import jpeg
from scandl.engine import BLOCKED_RETRIES, DownloadCancelled, DownloadPlan, EngineContext, download_document
from scandl.errors import DownloadFailed
from scandl.naming import page_filename
from scandl.types import Config, Document, EngineEvent, HttpResponse, LogLine, Page, PageDone, Tiles


def _doc(provider: FakeProvider, server: FakeServer, pages: int) -> Document:
    return provider.resolve(f"{server.base}/doc/d/{pages}", UrllibClient())


def _ctx(cfg: Config, events: list[EngineEvent], cancel: threading.Event | None = None) -> EngineContext:
    return EngineContext(
        cfg, UrllibClient(), cancel or threading.Event(), events.append, 7, backoff_s=lambda n: 0.0
    )


def _plan(doc: Document, cfg: Config) -> DownloadPlan:
    return DownloadPlan(doc, cfg.output_dir / "d_pages", jpeg.is_valid_jpeg)


def test_downloads_all_pages_and_counts_done(provider, server, cfg) -> None:
    doc, events = _doc(provider, server, 4), []
    pages_dir = download_document(_plan(doc, cfg), _ctx(cfg, events))
    assert sorted(p.name for p in pages_dir.iterdir()) == [page_filename(p) for p in doc.pages]
    done = [e for e in events if isinstance(e, PageDone)]
    assert sorted(e.done for e in done) == [1, 2, 3, 4]
    assert not any(e.cached for e in done)
    assert not list(pages_dir.glob("*.part"))


@pytest.mark.parametrize("fault", [Fault(first_status=403), Fault(truncate_first=True)])
def test_retry_recovers_from_bad_first_response(provider, server, cfg, fault) -> None:
    server.faults["/d/p2"] = fault
    doc, events = _doc(provider, server, 3), []
    pages_dir = download_document(_plan(doc, cfg), _ctx(cfg, events))
    assert (pages_dir / "p002.jpg").read_bytes() == VALID_JPEG
    assert server.count("/d/p2") == 2
    assert any(isinstance(e, LogLine) and "page 2" in e.text for e in events)


def test_resume_skips_valid_pages_and_fetches_the_rest(provider, server, cfg) -> None:
    doc, events = _doc(provider, server, 4), []
    pages_dir = cfg.output_dir / "d_pages"
    pages_dir.mkdir(parents=True)
    for page in doc.pages[:2]:
        (pages_dir / page_filename(page)).write_bytes(VALID_JPEG)
    download_document(_plan(doc, cfg), _ctx(cfg, events))
    assert sorted(r for r in server.requests if r.startswith("/d/")) == ["/d/p3", "/d/p4"]
    done = [e for e in events if isinstance(e, PageDone)]
    assert sum(e.cached for e in done) == 2
    assert max(e.done for e in done) == 4


def test_corrupt_existing_page_is_redownloaded(provider, server, cfg) -> None:
    doc, events = _doc(provider, server, 2), []
    pages_dir = cfg.output_dir / "d_pages"
    pages_dir.mkdir(parents=True)
    (pages_dir / "p001.jpg").write_bytes(b"junk")
    (pages_dir / "p002.jpg.part").write_bytes(b"stale")
    download_document(_plan(doc, cfg), _ctx(cfg, events))
    assert (pages_dir / "p001.jpg").read_bytes() == VALID_JPEG
    assert server.count("/d/p1") == 1
    assert not list(pages_dir.glob("*.part"))


def test_resume_disabled_refetches_valid_pages(provider, server, cfg) -> None:
    cfg = dataclasses.replace(cfg, resume=False)
    doc = _doc(provider, server, 2)
    pages_dir = cfg.output_dir / "d_pages"
    pages_dir.mkdir(parents=True)
    (pages_dir / "p001.jpg").write_bytes(VALID_JPEG)
    download_document(_plan(doc, cfg), _ctx(cfg, []))
    assert server.count("/d/p1") == 1


def test_page_that_always_fails_raises_and_keeps_other_pages(provider, server, cfg) -> None:
    cfg = dataclasses.replace(cfg, page_workers=1)
    server.faults["/d/p3"] = Fault(always_status=404)
    doc = _doc(provider, server, 3)
    with pytest.raises(DownloadFailed, match="page 3.*404"):
        download_document(_plan(doc, cfg), _ctx(cfg, []))
    assert server.count("/d/p3") == cfg.retries + 1
    pages_dir = cfg.output_dir / "d_pages"
    assert sorted(p.name for p in pages_dir.iterdir()) == ["p001.jpg", "p002.jpg"]


@pytest.mark.parametrize(("retries", "attempts"), [(12, BLOCKED_RETRIES + 1), (0, 1)])
def test_blocked_page_stops_early_with_cookie_hint(provider, server, cfg, retries, attempts) -> None:
    cfg = dataclasses.replace(cfg, page_workers=1, retries=retries)
    server.faults["/d/p2"] = Fault(always_status=403)
    doc = _doc(provider, server, 2)
    with pytest.raises(DownloadFailed, match="page 2.*403.*导入浏览器 Cookie"):
        download_document(_plan(doc, cfg), _ctx(cfg, []))
    assert server.count("/d/p2") == attempts


def test_cancel_with_blocked_page_returns_fast_and_writes_nothing(provider, server, cfg) -> None:
    server.faults["/d/p1"] = Fault(block=True)
    doc, cancel, outcome = _doc(provider, server, 1), threading.Event(), []

    def work() -> None:
        try:
            download_document(_plan(doc, cfg), _ctx(cfg, [], cancel))
        except DownloadCancelled as exc:
            outcome.append(exc)

    caller = threading.Thread(target=work, name="engine-caller")
    caller.start()
    assert server.wait_blocked(1)
    cancel.set()
    caller.join(3)
    assert not caller.is_alive()
    assert len(outcome) == 1
    server.release.set()
    assert join_threads("scandl-page") == []
    pages_dir = cfg.output_dir / "d_pages"
    assert list(pages_dir.iterdir()) == []


class _TileClient:
    """Serves 50-pixel noise tiles for t/{x}-{y}; the tile listed in `missing` answers 404 once."""

    def __init__(self, missing: str | None = None) -> None:
        self.missing = missing
        self.requests: list[str] = []

    def get(self, url, headers=None, timeout_s=None) -> HttpResponse:
        self.requests.append(url)
        if url == self.missing:
            self.missing = None
            return HttpResponse(404, b"")
        buffer = io.BytesIO()
        Image.effect_noise((50, 50), 90).convert("RGB").save(buffer, "PNG")
        return HttpResponse(200, buffer.getvalue())


class _FileClient:
    """Answers every address with the same body."""

    def __init__(self, body: bytes) -> None:
        self.body = body

    def get(self, url, headers=None, timeout_s=None) -> HttpResponse:
        return HttpResponse(200, self.body)


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (16, 16), "white").save(buffer, "PNG")
    return buffer.getvalue()


def _png_page_run(cfg, body: bytes) -> Path:
    doc = Document("p", "d", "t", "https://x", (Page(1, "1", "https://x/p1.png", "png"),))
    ctx = EngineContext(cfg, _FileClient(body), threading.Event(), [].append, 7, backoff_s=lambda n: 0.0)
    return download_document(DownloadPlan(doc, cfg.output_dir / "d_pages", jpeg.is_valid_jpeg), ctx)


def test_a_png_page_is_checked_as_a_png_and_stored_under_its_own_extension(cfg) -> None:
    pages_dir = _png_page_run(cfg, _png())
    assert (pages_dir / "p001.png").read_bytes() == _png()


def test_a_jpeg_answer_for_a_png_page_is_refused(cfg) -> None:
    with pytest.raises(DownloadFailed):
        _png_page_run(cfg, VALID_JPEG)
    assert not (cfg.output_dir / "d_pages" / "p001.png").exists()


def test_tiled_page_retries_only_the_failed_tile(cfg, tmp_path) -> None:
    tiles = Tiles(width=210, height=160, size=50, url="t/{x}-{y}")
    doc = Document("kbr", "d", "t", "https://x", (Page(1, "1", "https://x/p1", "jpg", tiles),))
    client = _TileClient(missing="t/3-2")
    ctx = EngineContext(cfg, client, threading.Event(), [].append, 7, backoff_s=lambda n: 0.0)
    pages_dir = download_document(DownloadPlan(doc, tmp_path / "pages", jpeg.is_valid_jpeg), ctx)
    with Image.open(pages_dir / "p001.jpg") as page:
        assert (page.format, page.size) == ("JPEG", (210, 160))
    assert client.requests.count("t/3-2") == 2
    assert len(client.requests) == 5 * 4 + 1
