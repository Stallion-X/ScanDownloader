from pathlib import Path

import pytest

from scandl import config as cfg_mod
from scandl.errors import ConfigError
from scandl.types import Config, OutputFormat, ProxyMode, ProxySetting


def _custom() -> Config:
    return Config(
        output_dir=Path("C:/out/scans"),
        proxy=ProxySetting(ProxyMode.SYSTEM, "http://p:1"),
        page_workers=8,
        doc_workers=3,
        retries=5,
        timeout_s=60,
        fmt=OutputFormat.PDF,
        keep_pages=False,
        resume=False,
        name_template="{provider}-{doc_id}",
        lossless=True,
        original=True,
    )


def test_round_trip_equality(tmp_path: Path) -> None:
    target = tmp_path / "config.json"
    used = cfg_mod.save(_custom(), target)
    assert used == target
    parsed = cfg_mod.load(target)
    assert parsed.config == _custom()
    assert parsed.warnings == ()


def test_missing_file_gives_defaults(tmp_path: Path) -> None:
    parsed = cfg_mod.load(tmp_path / "nope.json")
    assert parsed.config == Config()


def test_corrupt_json_gives_defaults_and_warning(tmp_path: Path) -> None:
    bad = tmp_path / "config.json"
    bad.write_text("{not json", encoding="utf-8")
    parsed = cfg_mod.load(bad)
    assert parsed.config == Config()
    assert parsed.warnings


def test_non_object_json_gives_defaults(tmp_path: Path) -> None:
    bad = tmp_path / "config.json"
    bad.write_text("[1, 2]", encoding="utf-8")
    parsed = cfg_mod.load(bad)
    assert parsed.config == Config()
    assert parsed.warnings


def test_out_of_range_values_are_clamped_with_warnings() -> None:
    raw = cfg_mod.to_raw(Config()) | {
        "page_workers": 99, "doc_workers": 0, "retries": -3, "timeout_s": 1,
    }
    parsed = cfg_mod.parse_config(raw)
    c = parsed.config
    assert (c.page_workers, c.doc_workers, c.retries, c.timeout_s) == (16, 1, 0, 5)
    assert len(parsed.warnings) == 4


def test_wrong_types_and_unknown_enums_fall_back() -> None:
    raw: dict[str, object] = cfg_mod.to_raw(Config()) | {
        "page_workers": "4", "retries": True, "keep_pages": "yes", "fmt": "RAR",
        "proxy": {"mode": "BOGUS", "url": 5}, "output_dir": 7, "lossless": "yes", "original": 1,
    }
    parsed = cfg_mod.parse_config(raw)
    assert parsed.config == Config()
    assert len(parsed.warnings) >= 8


def test_save_falls_back_to_appdata_when_dir_unwritable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    appdata = tmp_path / "appdata"
    monkeypatch.setenv("APPDATA", str(appdata))
    used = cfg_mod.save(_custom(), blocker / "config.json")
    assert used == appdata / "ScanDownloader" / "config.json"
    assert cfg_mod.load(used).config == _custom()


def test_save_without_any_location_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.delenv("APPDATA", raising=False)
    with pytest.raises(ConfigError):
        cfg_mod.save(Config(), blocker / "config.json")


def test_save_leaves_no_temp_files(tmp_path: Path) -> None:
    cfg_mod.save(Config(), tmp_path / "config.json")
    assert [p.name for p in tmp_path.iterdir()] == ["config.json"]
