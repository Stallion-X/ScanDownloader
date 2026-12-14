from __future__ import annotations

import dataclasses

import pytest
from fakeserver import (
    FakeProvider,
    Fault,
    RecordingPackager,
    UrllibClient,
    collect,
    join_threads,
)

from scandl.errors import HttpStatusError, NetworkError, UnsupportedUrl
from scandl.provider_api import Provider
from scandl.runner import QueueRunner, RunnerDeps
from scandl.types import (
    Cancelled,
    Document,
    EngineEvent,
    Failed,
    Finished,
    HttpClient,
    HttpResponse,
    Job,
    LogLine,
    Packaging,
    PageDone,
    ProxyMode,
    ProxySetting,
    Queued,
    Resolved,
    Variant,
)

_TERMINAL = (Finished, Failed, Cancelled)


def _make(provider: Provider, packager: RecordingPackager, base: str) -> QueueRunner:
    def find(url: str) -> Provider:
        if not url.startswith(base):
            raise UnsupportedUrl(f"no provider for {url}")
        return provider

    deps = RunnerDeps(find, lambda _proxy, _timeout: UrllibClient(), packager, lambda n: 0.0)
    return QueueRunner(deps)


def _terminals(events: list[EngineEvent]) -> list[EngineEvent]:
    return [e for e in events if isinstance(e, _TERMINAL)]


def _until_terminals(runner: QueueRunner, n: int, timeout: float = 10.0) -> list[EngineEvent]:
    return collect(runner.events(), lambda evs: len(_terminals(list(evs))) >= n, timeout)


def test_happy_job_event_order_and_package_request(provider, server, cfg, packager) -> None:
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/d/3", None)], cfg)
    events = [e for e in _until_terminals(runner, 1) if not isinstance(e, LogLine)]
    kinds = [type(e) for e in events]
    assert kinds == [Queued, Resolved, PageDone, PageDone, PageDone, Packaging, Finished]
    assert [e.done for e in events if isinstance(e, PageDone)] == [1, 2, 3]
    request = packager.requests[0]
    assert request.name == "Title d_d"
    assert request.pages_dir == cfg.output_dir / "Title d_d_pages"
    assert sorted(p.name for p in request.pages_dir.iterdir()) == ["p001.jpg", "p002.jpg", "p003.jpg"]
    finished = events[-1]
    assert isinstance(finished, Finished) and finished.output == cfg.output_dir / "Title d_d.zip"


class _VariantProvider(FakeProvider):
    """Every page also offers its own address as a "jpeg" file, so the chosen variant shows in the file name."""

    def resolve(self, url: str, http: HttpClient) -> Document:
        doc = super().resolve(url, http)
        pages = tuple(dataclasses.replace(p, original=Variant(p.url, "jpeg")) for p in doc.pages)
        return dataclasses.replace(doc, pages=pages)


@pytest.mark.parametrize(("original", "suffix"), [(False, ".jpg"), (True, ".jpeg")])
def test_the_requested_page_variant_is_what_gets_downloaded_and_packaged(server, cfg, packager, original, suffix) -> None:
    runner = _make(_VariantProvider(server.base), packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/d/2", None)], dataclasses.replace(cfg, original=original))
    _until_terminals(runner, 1)
    request = packager.requests[0]
    assert sorted(p.name for p in request.pages_dir.iterdir()) == [f"p001{suffix}", f"p002{suffix}"]
    assert {p.ext for p in request.doc.pages} == {suffix.lstrip(".")}


def test_unsupported_url_fails_while_next_job_finishes(provider, server, cfg, packager) -> None:
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, "http://elsewhere.invalid/x", None), Job(2, f"{server.base}/doc/d/1", None)], cfg)
    terminals = _terminals(_until_terminals(runner, 2))
    by_job = {e.job_id: e for e in terminals}
    assert isinstance(by_job[1], Failed) and by_job[1].kind == "unsupported_url"
    assert isinstance(by_job[2], Finished)


def test_failing_page_fails_job_with_download_failed(provider, server, cfg, packager) -> None:
    server.faults["/d/p2"] = Fault(always_status=404)
    cfg = dataclasses.replace(cfg, page_workers=1)
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/d/2", None)], cfg)
    failed = _terminals(_until_terminals(runner, 1))[0]
    assert isinstance(failed, Failed) and failed.kind == "download_failed"
    assert "page 2" in failed.message
    assert (cfg.output_dir / "Title d_d_pages" / "p001.jpg").is_file()
    assert packager.requests == []


class _DeadClient:
    def __init__(self) -> None:
        self.calls = 0

    def get(self, url: str, headers: object = None, timeout_s: float | None = None) -> HttpResponse:
        self.calls += 1
        raise NetworkError("connection refused")


def test_dead_proxy_fails_with_capped_attempts_and_names_proxy(provider, server, cfg, packager) -> None:
    dead = _DeadClient()
    deps = RunnerDeps(lambda _url: provider, lambda _p, _t: dead, packager, lambda n: 0.0)
    proxy = "http://user:secret@127.0.0.1:1"
    cfg = dataclasses.replace(cfg, retries=12, proxy=ProxySetting(ProxyMode.CUSTOM, proxy))
    runner = QueueRunner(deps)
    runner.start([Job(1, f"{server.base}/doc/d/1", None)], cfg)
    failed = _terminals(_until_terminals(runner, 1, timeout=5.0))[0]
    assert isinstance(failed, Failed) and failed.kind == "network"
    assert "127.0.0.1:1" in failed.message
    assert "secret" not in failed.message
    assert dead.calls == 4


@pytest.mark.parametrize(
    ("status", "hinted", "attempts"), [(403, True, 3), (429, True, 3), (503, False, 4), (404, False, 4)]
)
def test_blocked_resolve_stops_early_and_tells_user_to_reimport(
    server, cfg, packager, status, hinted, attempts
) -> None:
    calls: list[str] = []

    class Blocked(FakeProvider):
        def resolve(self, url: str, http: HttpClient) -> Document:
            calls.append(url)
            raise HttpStatusError(f"manifest: HTTP {status}", status)

    cfg = dataclasses.replace(cfg, retries=12)
    runner = _make(Blocked(server.base), packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/d/1", None)], cfg)
    failed = _terminals(_until_terminals(runner, 1))[0]
    assert isinstance(failed, Failed) and failed.kind == "http_status"
    assert failed.message.startswith(f"manifest: HTTP {status}")
    assert ("导入浏览器 Cookie" in failed.message) is hinted
    assert len(calls) == attempts


def test_document_without_pages_fails_instead_of_packaging(provider, server, cfg, packager) -> None:
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/d/0", None)], cfg)
    failed = _terminals(_until_terminals(runner, 1))[0]
    assert isinstance(failed, Failed) and failed.kind == "resolve"
    assert packager.requests == []


@pytest.mark.parametrize("error", [ValueError("boom"), SystemExit(3)])
def test_unexpected_exception_becomes_internal_failure(server, cfg, packager, error) -> None:
    class Broken(FakeProvider):
        def resolve(self, url: str, http: HttpClient) -> Document:
            raise error

    runner = _make(Broken(server.base), packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/d/1", None)], cfg)
    failed = _terminals(_until_terminals(runner, 1))[0]
    assert isinstance(failed, Failed) and failed.kind == "internal"
    assert type(error).__name__ in failed.message


def test_doc_workers_two_runs_jobs_concurrently(provider, server, cfg, packager) -> None:
    server.faults["/a/p1"] = Fault(block=True)
    server.faults["/b/p1"] = Fault(block=True)
    cfg = dataclasses.replace(cfg, doc_workers=2)
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/a/1", None), Job(2, f"{server.base}/doc/b/1", None)], cfg)
    assert server.wait_blocked(2)
    server.release.set()
    terminals = _terminals(_until_terminals(runner, 2))
    assert all(isinstance(e, Finished) for e in terminals)


def test_doc_workers_one_serialises_jobs(provider, server, cfg, packager) -> None:
    server.faults["/a/p1"] = Fault(block=True)
    server.faults["/b/p1"] = Fault(block=True)
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/a/1", None), Job(2, f"{server.base}/doc/b/1", None)], cfg)
    assert server.wait_blocked(1)
    assert not server.wait_blocked(2, timeout=0.5)
    server.release.set()
    _until_terminals(runner, 2)


def test_cancel_with_blocked_http_emits_cancelled_and_leaves_no_workers(
    provider, server, cfg, packager
) -> None:
    server.faults["/a/p1"] = Fault(block=True)
    cfg = dataclasses.replace(cfg, doc_workers=2)
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/a/1", None), Job(2, f"{server.base}/doc/b/1", None)], cfg)
    assert server.wait_blocked(1)
    runner.cancel()
    events = _until_terminals(runner, 2, timeout=3.0)
    terminals = {e.job_id: e for e in _terminals(events)}
    assert isinstance(terminals[1], Cancelled)
    server.release.set()
    assert join_threads("scandl-page") == []
    assert join_threads("scandl-doc") == []
    assert join_threads("scandl-runner") == []
    assert not (cfg.output_dir / "Title a_a_pages" / "p001.jpg").exists()
    again = [e for e in _drain(runner) if isinstance(e, _TERMINAL)]
    assert all(e.job_id != 1 for e in again)


def _drain(runner: QueueRunner) -> list[EngineEvent]:
    drained: list[EngineEvent] = []
    while not runner.events().empty():
        drained.append(runner.events().get_nowait())
    return drained


def test_start_while_active_warns_and_restart_after_finish_works(
    provider, server, cfg, packager
) -> None:
    server.faults["/a/p1"] = Fault(block=True)
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/a/1", None)], cfg)
    assert server.wait_blocked(1)
    runner.start([Job(9, f"{server.base}/doc/z/1", None)], cfg)
    server.release.set()
    events = _until_terminals(runner, 1)
    assert any(isinstance(e, LogLine) and e.level == "warning" for e in events)
    assert not any(isinstance(e, Queued) and e.job_id == 9 for e in events)
    assert join_threads("scandl-runner") == []
    runner.start([Job(2, f"{server.base}/doc/b/1", None)], cfg)
    second = _terminals(_until_terminals(runner, 1))[0]
    assert isinstance(second, Finished) and second.job_id == 2


def test_restart_after_cancel_gets_fresh_cancel_flag(provider, server, cfg, packager) -> None:
    server.faults["/a/p1"] = Fault(block=True)
    runner = _make(provider, packager, server.base)
    runner.start([Job(1, f"{server.base}/doc/a/1", None)], cfg)
    assert server.wait_blocked(1)
    runner.cancel()
    _until_terminals(runner, 1, timeout=3.0)
    server.release.set()
    assert join_threads("scandl-runner") == []
    runner.start([Job(2, f"{server.base}/doc/b/1", None)], cfg)
    last = _terminals(collect(runner.events(), lambda evs: any(
        isinstance(e, (Finished, Failed)) and e.job_id == 2 for e in evs)))
    assert any(isinstance(e, Finished) and e.job_id == 2 for e in last)


def test_each_job_gets_exactly_one_terminal_event(provider, server, cfg, packager) -> None:
    server.faults["/b/p1"] = Fault(always_status=404)
    cfg = dataclasses.replace(cfg, doc_workers=2)
    runner = _make(provider, packager, server.base)
    urls = [f"{server.base}/doc/a/2", f"{server.base}/doc/b/1", "http://elsewhere.invalid/"]
    runner.start([Job(i, url, None) for i, url in enumerate(urls, 1)], cfg)
    events = _until_terminals(runner, 3)
    runner_threads = join_threads("scandl-runner")
    events += _drain(runner)
    ids = sorted(e.job_id for e in _terminals(events) if not isinstance(e, LogLine))
    assert ids == [1, 2, 3]
    assert runner_threads == []

