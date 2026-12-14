"""QueueRunner: multi-document concurrency, cancellation and event emission."""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Sequence
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import assert_never

from scandl import naming, variants
from scandl.engine import (
    BLOCKED_RETRIES,
    COOKIE_HINT,
    DownloadCancelled,
    DownloadPlan,
    EngineContext,
    default_backoff,
    download_document,
)
from scandl.errors import HttpStatusError, NetworkError, ResolveError, ScanDlError
from scandl.provider_api import Provider
from scandl.types import (
    Cancelled,
    Config,
    Document,
    EngineEvent,
    Failed,
    Finished,
    HttpClient,
    Job,
    LogLine,
    Packager,
    Packaging,
    PackageRequest,
    ProxyMode,
    ProxySetting,
    Queued,
    Resolved,
    proxy_host_port,
)

_log = logging.getLogger("scandl.runner")
_POLL_S = 0.1
_MAX_RESOLVE_RETRIES = 3
_TERMINAL = (Finished, Failed, Cancelled)


@dataclass(frozen=True, slots=True)
class RunnerDeps:
    find: Callable[[str], Provider]
    make_client: Callable[[ProxySetting, int], HttpClient]
    packager: Packager
    backoff_s: Callable[[int], float] = default_backoff


@dataclass(frozen=True, slots=True)
class _Run:
    """State of one start(): its jobs, config, cancel flag and terminal-event bookkeeping."""

    jobs: tuple[Job, ...]
    cfg: Config
    cancel: threading.Event
    out: queue.Queue[EngineEvent]
    terminal: set[int]
    lock: threading.Lock

    def emit(self, event: EngineEvent) -> None:
        """Forward an event; a job gets exactly one terminal event and nothing after it."""
        with self.lock:
            if not isinstance(event, LogLine):
                if event.job_id in self.terminal:
                    return
                if isinstance(event, _TERMINAL):
                    self.terminal.add(event.job_id)
            self.out.put(event)


class QueueRunner:
    def __init__(self, deps: RunnerDeps) -> None:
        self._deps = deps
        self._events: queue.Queue[EngineEvent] = queue.Queue()
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._coordinator: threading.Thread | None = None

    def events(self) -> queue.Queue[EngineEvent]:
        return self._events

    def cancel(self) -> None:
        with self._lock:
            self._cancel.set()

    def start(self, jobs: Sequence[Job], cfg: Config) -> None:
        with self._lock:
            if self._coordinator is not None and self._coordinator.is_alive():
                self._events.put(LogLine("warning", "a run is already active; start ignored"))
                return
            self._cancel = threading.Event()
            run = _Run(tuple(jobs), cfg, self._cancel, self._events, set(), threading.Lock())
            for job in run.jobs:
                run.emit(Queued(job.job_id, job.url))
            self._coordinator = threading.Thread(
                target=self._coordinate, args=(run,), name="scandl-runner", daemon=True
            )
            self._coordinator.start()

    def _coordinate(self, run: _Run) -> None:
        pool = ThreadPoolExecutor(max(1, run.cfg.doc_workers), thread_name_prefix="scandl-doc")
        try:
            pending = {pool.submit(_JobRunner(self._deps, run, job).execute) for job in run.jobs}
            while pending and not run.cancel.is_set():
                _, pending = wait(pending, timeout=_POLL_S, return_when=FIRST_COMPLETED)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        if run.cancel.is_set():
            for job in run.jobs:
                run.emit(Cancelled(job.job_id))


class _JobRunner:
    def __init__(self, deps: RunnerDeps, run: _Run, job: Job) -> None:
        self._deps = deps
        self._run = run
        self._job = job

    def execute(self) -> None:
        """Run the job; the single place where exceptions become terminal events."""
        run, job = self._run, self._job
        try:
            output = self._process()
        except DownloadCancelled:
            run.emit(Cancelled(job.job_id))
        except ScanDlError as exc:
            if run.cancel.is_set():
                run.emit(Cancelled(job.job_id))
            else:
                run.emit(Failed(job.job_id, exc.message, exc.kind))
        except (Exception, SystemExit) as exc:  # job boundary (plugin code may sys.exit): logged and reported
            _log.exception("job %s crashed", job.job_id)
            run.emit(Failed(job.job_id, f"{type(exc).__name__}: {exc}", "internal"))
        else:
            run.emit(Finished(job.job_id, output))

    def _process(self) -> Path:
        run, job, deps = self._run, self._job, self._deps
        cfg = run.cfg
        if run.cancel.is_set():
            raise DownloadCancelled
        provider = deps.find(job.url)
        client = deps.make_client(cfg.proxy, cfg.timeout_s)
        doc = variants.preferred(self._resolve(provider, client), cfg)
        if not doc.pages:
            raise ResolveError(f"{provider.name}: the document has no pages")
        run.emit(Resolved(job.job_id, doc.title, len(doc.pages)))
        name = naming.render_name(job.name or cfg.name_template, doc)
        plan = DownloadPlan(doc, cfg.output_dir / f"{name}_pages", provider.validate_page)
        ctx = EngineContext(cfg, client, run.cancel, run.emit, job.job_id, deps.backoff_s)
        pages_dir = download_document(plan, ctx)
        run.emit(Packaging(job.job_id))
        return deps.packager(PackageRequest(doc, pages_dir, cfg.output_dir, name, cfg.fmt, cfg.keep_pages))

    def _resolve(self, provider: Provider, client: HttpClient) -> Document:
        run, cfg = self._run, self._run.cfg
        extra = min(cfg.retries, _MAX_RESOLVE_RETRIES)
        for attempt in range(1, extra + 2):
            try:
                return provider.resolve(self._job.url, client)
            except (NetworkError, HttpStatusError) as exc:
                limit = BLOCKED_RETRIES if isinstance(exc, HttpStatusError) and exc.blocked else extra
                if attempt > min(limit, extra):
                    raise self._explain(exc) from exc
                run.emit(LogLine("warning", f"resolve: {exc.message}; retry {attempt}/{extra}"))
                if run.cancel.wait(self._deps.backoff_s(attempt)):
                    raise DownloadCancelled from exc
        raise AssertionError("unreachable: resolve loop always returns or raises")

    def _explain(self, exc: NetworkError | HttpStatusError) -> NetworkError | HttpStatusError:
        """Add what the user can do: the proxy that failed, or re-importing a blocked site's cookies."""
        proxy = self._run.cfg.proxy
        match exc:
            case NetworkError():
                if proxy.mode is ProxyMode.CUSTOM:
                    return NetworkError(f"{exc.message} (proxy: {proxy_host_port(proxy.url)})")
                return exc
            case HttpStatusError():
                if exc.blocked:
                    return HttpStatusError(f"{exc.message} {COOKIE_HINT}", exc.status)
                return exc
            case _:
                assert_never(exc)
