"""Frozen domain values, enums and protocols shared by every layer."""

from __future__ import annotations

import queue
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from types import MappingProxyType
from typing import Protocol
from urllib.parse import urlparse


@dataclass(frozen=True, slots=True)
class Tiles:
    """A page a site only serves as a grid of square tiles; `url` has {x} (column) and {y} (row)."""

    width: int
    height: int
    size: int
    url: str


@dataclass(frozen=True, slots=True)
class Variant:
    """The same page as another file: its address and extension ("png", "jp2")."""

    url: str
    ext: str


@dataclass(frozen=True, slots=True)
class Page:
    index: int
    label: str
    url: str
    ext: str = "jpg"
    tiles: Tiles | None = None
    lossless: Variant | None = None
    original: Variant | None = None


def _empty_headers() -> Mapping[str, str]:
    return MappingProxyType({})


@dataclass(frozen=True, slots=True)
class Document:
    provider: str
    doc_id: str
    title: str
    source_url: str
    pages: tuple[Page, ...]
    headers: Mapping[str, str] = field(default_factory=_empty_headers)


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    content: bytes


@dataclass(frozen=True, slots=True)
class SiteSession:
    """Browser identity for one site, imported from a 'Copy as cURL': cookies plus identity headers.

    Both mappings hold secrets, so they never appear in repr and are never logged.
    """

    host: str
    cookies: Mapping[str, str] = field(repr=False)
    headers: Mapping[str, str] = field(repr=False)


class HttpClient(Protocol):
    def get(
        self,
        url: str,
        headers: Mapping[str, str] | None = None,
        timeout_s: float | None = None,
    ) -> HttpResponse:
        """Raise NetworkError on connect/timeout/proxy failure; return non-200 as-is."""
        ...

    def exchange(self, url: str, message: str, accept: Callable[[str], bool]) -> str:
        """WebSocket: send `message` once connected, return the first received text `accept` takes.

        No cookies or session headers are sent. Raise NetworkError on failure, close or timeout.
        """
        ...


class OutputFormat(Enum):
    ZIP = "zip"
    FOLDER = "folder"
    PDF = "pdf"


class ProxyMode(Enum):
    NONE = "none"
    SYSTEM = "system"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class ProxySetting:
    mode: ProxyMode
    url: str


def proxy_host_port(url: str) -> str:
    """host:port of a proxy URL with any user:password removed; the only form shown or logged."""
    parsed = urlparse(url if "://" in url else f"http://{url}")
    return parsed.netloc.rsplit("@", 1)[-1]


def _default_output_dir() -> Path:
    return Path.home() / "Downloads" / "ScanDownloader"


def _default_proxy() -> ProxySetting:
    return ProxySetting(ProxyMode.CUSTOM, "http://127.0.0.1:10809")


@dataclass(frozen=True, slots=True)
class Config:
    output_dir: Path = field(default_factory=_default_output_dir)
    proxy: ProxySetting = field(default_factory=_default_proxy)
    page_workers: int = 4
    doc_workers: int = 1
    retries: int = 12
    timeout_s: int = 120
    fmt: OutputFormat = OutputFormat.ZIP
    keep_pages: bool = True
    resume: bool = True
    name_template: str = "{title}_{doc_id}"
    lossless: bool = False
    original: bool = False


@dataclass(frozen=True, slots=True)
class Job:
    job_id: int
    url: str
    name: str | None


@dataclass(frozen=True, slots=True)
class PackageRequest:
    doc: Document
    pages_dir: Path
    output_dir: Path
    name: str
    fmt: OutputFormat
    keep_pages: bool


Packager = Callable[[PackageRequest], Path]


@dataclass(frozen=True, slots=True)
class Queued:
    job_id: int
    url: str


@dataclass(frozen=True, slots=True)
class Resolved:
    job_id: int
    title: str
    total: int


@dataclass(frozen=True, slots=True)
class PageDone:
    job_id: int
    done: int
    total: int
    cached: bool


@dataclass(frozen=True, slots=True)
class Packaging:
    job_id: int


@dataclass(frozen=True, slots=True)
class Finished:
    job_id: int
    output: Path


@dataclass(frozen=True, slots=True)
class Failed:
    job_id: int
    message: str
    kind: str


@dataclass(frozen=True, slots=True)
class Cancelled:
    job_id: int


@dataclass(frozen=True, slots=True)
class LogLine:
    level: str
    text: str


EngineEvent = Queued | Resolved | PageDone | Packaging | Finished | Failed | Cancelled | LogLine


class Runner(Protocol):
    def start(self, jobs: Sequence[Job], cfg: Config) -> None: ...

    def cancel(self) -> None: ...

    def events(self) -> queue.Queue[EngineEvent]: ...


class SessionSource(Protocol):
    """Live per-site sessions: read on every request, refreshed from the site's Set-Cookie headers."""

    def lookup(self, url: str) -> SiteSession | None:
        """The session for the URL's host (or a parent domain of it), else None."""
        ...

    def refresh(self, host: str, set_cookies: Sequence[str]) -> None:
        """Apply raw Set-Cookie header values that `host` sent back."""
        ...


class SessionApi(Protocol):
    """What the GUI needs from the cookie store."""

    def import_curl(self, text: str) -> str:
        """Parse pasted 'Copy as cURL (bash)' text, store it, return a one-line status.

        Raises CookieImportError (message shown to the user) when the text is unusable.
        """
        ...

    def hosts(self) -> tuple[str, ...]:
        """Sites that currently have an imported session."""
        ...
