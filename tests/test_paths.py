import sys
from pathlib import Path

import pytest

from scandl import paths


def test_frozen_uses_executable_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    exe = tmp_path / "bin" / "ScanDownloader.exe"
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    assert paths.app_dir() == exe.parent
    assert paths.config_path() == exe.parent / "config.json"
    assert paths.providers_dir() == exe.parent / "providers"


def test_source_run_uses_project_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delattr(sys, "frozen", raising=False)
    root = paths.app_dir()
    assert (root / "scandl" / "paths.py").is_file()
