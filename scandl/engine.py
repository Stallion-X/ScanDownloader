"""Per-document page downloader: worker pool, retry, resume, atomic writes, cancellation."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path

from scandl.errors import DownloadFailed, HttpStatusError, InvalidPageError, NetworkError
from scandl.formats import FORMAT_CHECKS
from scandl.naming import page_filename
from scandl.tiles import stitch
from scandl.types import Config, Document, EngineEvent, HttpClient, LogLine, Page, PageDone

_POLL_S = 0.1
_WAIT_SLICE_S = 0.2
_RETRYABLE = (NetworkError, HttpStatusError, InvalidPageError)
# A blocked client stays blocked; hammering on only extends the block.
BLOCKED_RETRIES = 2
# A dropped tile connection is retried quickly: a page needs every one of its tiles.
TILE_ATTEMPTS = 6
TILE_PAUSE_S = 2.0
COOKIE_HINT = (
    '(网站拒绝访问, 可能被 Cloudflare 拦截: 请在浏览器打开该网站并通过验证, 然后点"导入浏览器 Cookie"重新导入)'
)


class DownloadCancelled(Exception):
    """Internal signal: the user cancelled. Never a failure; the runner emits Cancelled."""


def default_backoff(attempt: int) -> float:
    return float(min(5 * attempt, 30))


@dataclass(frozen=True, slots=True)
class EngineContext:
    cfg: Config
    http: HttpClient
    cancel: threading.Event
    emit: Callable[[EngineEvent], None]
    job_id: int
    backoff_s: Callable[[int], float] = default_backoff


@dataclass(frozen=True, slots=True)
class DownloadPlan:
    doc: Document
    pages_dir: Path
    validate: Callable[[bytes], bool]


def download_document(plan: DownloadPlan, ctx: EngineContext) -> Path:
    """Download every page into plan.pages_dir and return it.

    Raises DownloadFailed when a page exhausts its retries and DownloadCancelled when
    ctx.cancel is set. Pages already written stay on disk for resume.
    """
    try:
        plan.pages_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise DownloadFailed(f"cannot create {plan.pages_dir}: {exc}") from exc
    return _PageDownload(plan, ctx).run()


class _PageDownload:
    def __init__(self, plan: DownloadPlan, ctx: EngineContext) -> None:
        self._plan = plan
        self._ctx = ctx
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._done = 0

    def run(self) -> Path:
        pool = ThreadPoolExecutor(
            max_workers=max(1, self._ctx.cfg.page_workers), thread_name_prefix="scandl-page"
        )
        try:
            self._await([pool.submit(self._fetch, page) for page in self._plan.doc.pages])
        finally:
            self._stop.set()
            pool.shutdown(wait=False, cancel_futures=True)
        if self._ctx.cancel.is_set():
            raise DownloadCancelled
        return self._plan.pages_dir

    def _await(self, futures: list[Future[None]]) -> None:
        pending = set(futures)
        while pending and not self._ctx.cancel.is_set():
            finished, pending = wait(pending, timeout=_POLL_S, return_when=FIRST_COMPLETED)
            for future in finished:
                future.result()

    def _halted(self) -> bool:
        return self._stop.is_set() or self._ctx.cancel.is_set()

    def _pause(self, seconds: float) -> bool:
        """Cancellable backoff wait; True when the download was halted meanwhile."""
        deadline = time.monotonic() + seconds
        while not self._halted():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            self._ctx.cancel.wait(min(remaining, _WAIT_SLICE_S))
        return True

    def _fetch(self, page: Page) -> None:
        path = self._plan.pages_dir / page_filename(page)
        if self._ctx.cfg.resume and self._is_cached(path, page):
            self._page_done(cached=True)
            return
        retries = self._ctx.cfg.retries
        reason = "no attempt made"
        blocked = 0
        last_blocked = False
        for attempt in range(1, retries + 2):
            if self._halted():
                return
            try:
                data = self._get(page)
            except _RETRYABLE as exc:
                reason = exc.message
                last_blocked = isinstance(exc, HttpStatusError) and exc.blocked
                blocked += last_blocked
            else:
                self._store(path, data, page)
                return
            if blocked > BLOCKED_RETRIES or (last_blocked and attempt > retries):
                raise DownloadFailed(f"page {page.index}: {reason} {COOKIE_HINT}")
            if attempt > retries:
                break
            self._ctx.emit(LogLine("warning", f"page {page.index}: {reason}; retry {attempt}/{retries}"))
            if self._pause(self._ctx.backoff_s(attempt)):
                return
        raise DownloadFailed(f"page {page.index}: {reason}")

    def _get(self, page: Page) -> bytes:
        data = stitch(page.tiles, self._download_tile) if page.tiles else self._download(page.url)
        if not self._valid(page, data):
            raise InvalidPageError("invalid or truncated image data")
        return data

    def _valid(self, page: Page, data: bytes) -> bool:
        check = FORMAT_CHECKS.get(page.ext)
        return check(data) if check else self._plan.validate(data)

    def _download_tile(self, url: str) -> bytes:
        """A page has dozens of tiles: retry each one on its own so one dropped connection
        does not throw away the whole grid."""
        for attempt in range(1, TILE_ATTEMPTS):
            try:
                return self._download(url)
            except (NetworkError, HttpStatusError) as exc:
                if isinstance(exc, HttpStatusError) and exc.blocked:
                    raise
                if self._pause(min(self._ctx.backoff_s(attempt), TILE_PAUSE_S)):
                    raise DownloadCancelled from exc
        return self._download(url)

    def _download(self, url: str) -> bytes:
        if self._halted():
            raise DownloadCancelled
        response = self._ctx.http.get(url, self._plan.doc.headers, self._ctx.cfg.timeout_s)
        if response.status != 200:
            raise HttpStatusError(f"HTTP {response.status}", response.status)
        return response.content

    def _is_cached(self, path: Path, page: Page) -> bool:
        try:
            return path.is_file() and self._valid(page, path.read_bytes())
        except OSError:
            return False

    def _store(self, path: Path, data: bytes, page: Page) -> None:
        if self._halted():
            return
        part = path.with_name(path.name + ".part")
        try:
            part.write_bytes(data)
            if self._halted():
                part.unlink(missing_ok=True)
                return
            os.replace(part, path)
        except OSError as exc:
            raise DownloadFailed(f"page {page.index}: cannot write {path.name}: {exc}") from exc
        self._page_done(cached=False)

    def _page_done(self, *, cached: bool) -> None:
        with self._lock:
            self._done += 1
            total = len(self._plan.doc.pages)
            self._ctx.emit(PageDone(self._ctx.job_id, self._done, total, cached))
