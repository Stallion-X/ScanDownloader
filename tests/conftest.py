from __future__ import annotations

import dataclasses
from collections.abc import Iterator
from pathlib import Path

import pytest
from fakeserver import FakeProvider, FakeServer, RecordingPackager

from scandl.types import Config, OutputFormat, ProxyMode, ProxySetting


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """`live` tests hit the real network: run them only when selected with `-m live`."""
    if "live" in (config.getoption("-m") or ""):
        return
    skip = pytest.mark.skip(reason="live test: run with -m live")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def server() -> Iterator[FakeServer]:
    fake = FakeServer()
    yield fake
    fake.close()


@pytest.fixture
def provider(server: FakeServer) -> FakeProvider:
    return FakeProvider(server.base)


@pytest.fixture
def packager() -> RecordingPackager:
    return RecordingPackager()


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return dataclasses.replace(
        Config(),
        output_dir=tmp_path / "out",
        proxy=ProxySetting(ProxyMode.NONE, ""),
        page_workers=2,
        doc_workers=1,
        retries=3,
        timeout_s=5,
        fmt=OutputFormat.ZIP,
    )
