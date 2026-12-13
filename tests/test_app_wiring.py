"""Wiring of config lookup, built-in providers and drop-in plugins in app.py."""

import json
from pathlib import Path

import pytest

import app
from scandl import config
from scandl.errors import UnsupportedUrl
from scandl.types import Config, OutputFormat

BUILTINS = tuple(p.name for p in app.BUILTIN_PROVIDERS)

PLUGIN = '''
from scandl.provider_api import BaseProvider
from scandl.types import Document, Page


class Dummy(BaseProvider):
    name = "dummy"

    def matches(self, url):
        return url.startswith("dummy://")

    def resolve(self, url, http):
        return Document("dummy", "d1", "Dummy", url, (Page(1, "1", "http://localhost/p1.jpg"),))


PROVIDER = Dummy()
'''


@pytest.fixture
def dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(app, "config_path", lambda: tmp_path / "config.json")
    monkeypatch.setattr(app, "providers_dir", lambda: tmp_path / "providers")
    monkeypatch.setattr(app, "cookies_path", lambda: tmp_path / "cookies.json")
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    return tmp_path


def test_plugin_is_routed_and_broken_plugin_is_reported(dirs: Path) -> None:
    plugins = dirs / "providers"
    plugins.mkdir()
    (plugins / "dummy.py").write_text(PLUGIN, encoding="utf-8")
    (plugins / "broken.py").write_text("def oops(:\n", encoding="utf-8")
    registry, notes = app._build_registry()
    assert registry.names() == (*BUILTINS, "dummy")
    assert registry.find("dummy://x").name == "dummy"
    assert registry.find("https://gallica.bnf.fr/ark:/12148/btv1b108641762").name == "gallica"
    assert len(notes) == 1 and "broken.py" in notes[0]
    with pytest.raises(UnsupportedUrl):
        registry.find("https://example.com/x")


def test_plugin_named_like_a_builtin_is_rejected(dirs: Path) -> None:
    plugins = dirs / "providers"
    plugins.mkdir()
    (plugins / "clash.py").write_text(PLUGIN.replace('"dummy"', '"gallica"', 1), encoding="utf-8")
    registry, notes = app._build_registry()
    assert registry.names() == BUILTINS
    assert len(notes) == 1


def test_unwritable_plugin_dir_does_not_stop_startup(dirs: Path) -> None:
    (dirs / "providers").write_text("a file, so the folder cannot be created", encoding="utf-8")
    registry, notes = app._build_registry()
    assert registry.names() == BUILTINS
    assert len(notes) == 1


def test_config_falls_back_to_appdata_copy(dirs: Path) -> None:
    saved = Config(retries=3, fmt=OutputFormat.FOLDER)
    fallback = config.fallback_path()
    fallback.parent.mkdir(parents=True)
    fallback.write_text(json.dumps(config.to_raw(saved)), encoding="utf-8")
    assert app._load_config().config == saved


def test_config_beside_exe_wins_over_fallback(dirs: Path) -> None:
    fallback = config.fallback_path()
    fallback.parent.mkdir(parents=True)
    fallback.write_text(json.dumps(config.to_raw(Config(retries=3))), encoding="utf-8")
    (dirs / "config.json").write_text(json.dumps(config.to_raw(Config(retries=7))), encoding="utf-8")
    assert app._load_config().config.retries == 7


def test_build_app_wires_a_working_window(dirs: Path) -> None:
    try:
        root, window = app.build_app()
    except app.tk.TclError as exc:
        pytest.skip(f"Tk is unavailable: {exc}")
    try:
        root.update()
        assert window.start_btn.instate(["!disabled"])
    finally:
        window.pump.stop()
        root.destroy()
