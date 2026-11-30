import logging
from pathlib import Path

import pytest

from scandl.errors import PluginLoadError, UnsupportedUrl
from scandl.plugin_loader import load_plugins
from scandl.plugin_readme import write_readme_if_missing
from scandl.provider import ProviderRegistry

PLUGIN_TEMPLATE = """
from scandl.provider_api import BaseProvider
from scandl.types import Document, Page

class P(BaseProvider):
    name = "{name}"
    def matches(self, url):
        return url.startswith("{prefix}")
    def resolve(self, url, http):
        return Document(self.name, "1", "T", url, (Page(1, "1", "http://x/1.jpg"),))

PROVIDER = P()
"""


def write(directory: Path, filename: str, body: str) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / filename).write_text(body, encoding="utf-8")


def plugin(name: str, prefix: str) -> str:
    return PLUGIN_TEMPLATE.format(name=name, prefix=prefix)


def test_valid_plugin_routes(tmp_path: Path) -> None:
    write(tmp_path, "a.py", plugin("alpha", "http://alpha/"))
    result = load_plugins(tmp_path)
    assert result.errors == ()
    registry = ProviderRegistry()
    for provider in result.providers:
        registry.register(provider)
    assert registry.find("http://alpha/doc").name == "alpha"


def test_syntax_error_isolated(tmp_path: Path) -> None:
    write(tmp_path, "a_bad.py", "def (:\n")
    write(tmp_path, "b_ok.py", plugin("ok", "http://ok/"))
    result = load_plugins(tmp_path)
    assert len(result.errors) == 1
    assert "a_bad.py" in result.errors[0].message
    assert [p.name for p in result.providers] == ["ok"]


def test_missing_module_names_module(tmp_path: Path) -> None:
    write(tmp_path, "m.py", "import no_such_module_xyz\n")
    result = load_plugins(tmp_path)
    assert len(result.errors) == 1
    assert "no_such_module_xyz" in result.errors[0].message


def test_no_entry_point(tmp_path: Path) -> None:
    write(tmp_path, "n.py", "X = 1\n")
    result = load_plugins(tmp_path)
    assert len(result.errors) == 1 and result.providers == ()


def test_register_function_supported(tmp_path: Path) -> None:
    body = PLUGIN_TEMPLATE.format(name="viafn", prefix="http://f/").replace(
        "PROVIDER = P()", "def register():\n    return P()"
    )
    write(tmp_path, "r.py", body)
    result = load_plugins(tmp_path)
    assert [p.name for p in result.providers] == ["viafn"]


def test_protocol_violation(tmp_path: Path) -> None:
    write(tmp_path, "w.py", "class X:\n    name = 'x'\nPROVIDER = X()\n")
    result = load_plugins(tmp_path)
    assert len(result.errors) == 1 and result.providers == ()


def test_empty_name_rejected(tmp_path: Path) -> None:
    write(tmp_path, "e.py", plugin("", "http://e/"))
    result = load_plugins(tmp_path)
    assert len(result.errors) == 1 and result.providers == ()


def test_sys_exit_survived(tmp_path: Path) -> None:
    write(tmp_path, "a_exit.py", "import sys\nsys.exit(3)\n")
    write(tmp_path, "b_ok.py", plugin("ok", "http://ok/"))
    result = load_plugins(tmp_path)
    assert len(result.errors) == 1
    assert [p.name for p in result.providers] == ["ok"]


def test_duplicate_names(tmp_path: Path) -> None:
    write(tmp_path, "a.py", plugin("same", "http://a/"))
    write(tmp_path, "b.py", plugin("same", "http://b/"))
    result = load_plugins(tmp_path)
    assert len(result.providers) == 1
    assert len(result.errors) == 1 and "b.py" in result.errors[0].message


def test_underscore_and_subdirs_ignored(tmp_path: Path) -> None:
    write(tmp_path, "_hidden.py", plugin("hidden", "http://h/"))
    write(tmp_path / "sub", "s.py", plugin("sub", "http://s/"))
    result = load_plugins(tmp_path)
    assert result.providers == () and result.errors == ()


def test_empty_and_missing_dir(tmp_path: Path) -> None:
    assert load_plugins(tmp_path).errors == ()
    missing = tmp_path / "providers"
    result = load_plugins(missing)
    assert missing.is_dir() and result.errors == () and result.providers == ()


def test_dataclass_in_plugin(tmp_path: Path) -> None:
    body = (
        "from dataclasses import dataclass\n"
        "@dataclass\nclass Cfg:\n    n: int = 1\n"
        + PLUGIN_TEMPLATE.format(name="dc", prefix="http://dc/")
    )
    write(tmp_path, "dc.py", body)
    result = load_plugins(tmp_path)
    assert result.errors == ()
    assert [p.name for p in result.providers] == ["dc"]


def test_matches_exception_isolated(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    body = PLUGIN_TEMPLATE.format(name="boom", prefix="x").replace(
        "return url.startswith", "raise RuntimeError('bad'); return url.startswith"
    )
    write(tmp_path, "a_boom.py", body)
    write(tmp_path, "b_ok.py", plugin("ok", "http://ok/"))
    registry = ProviderRegistry()
    for provider in load_plugins(tmp_path).providers:
        registry.register(provider)
    with caplog.at_level(logging.WARNING, logger="scandl.registry"):
        assert registry.find("http://ok/1").name == "ok"
    assert any(r.exc_info for r in caplog.records)


@pytest.mark.parametrize("url", ["", "   ", "not a url", "http://nomatch/"])
def test_unsupported_url(tmp_path: Path, url: str) -> None:
    write(tmp_path, "a.py", plugin("alpha", "http://alpha/"))
    registry = ProviderRegistry()
    for provider in load_plugins(tmp_path).providers:
        registry.register(provider)
    with pytest.raises(UnsupportedUrl):
        registry.find(url)


def test_registry_duplicate_and_priority(tmp_path: Path) -> None:
    write(tmp_path, "a.py", plugin("first", "http://"))
    write(tmp_path, "b.py", plugin("second", "http://"))
    first, second = load_plugins(tmp_path).providers
    registry = ProviderRegistry()
    registry.register(first)
    registry.register(second)
    assert registry.find("http://z").name == "first"
    assert registry.names() == ("first", "second")
    with pytest.raises(PluginLoadError):
        registry.register(first)


def test_readme_written_once(tmp_path: Path) -> None:
    write_readme_if_missing(tmp_path)
    readme = tmp_path / "README.txt"
    assert readme.read_text(encoding="utf-8").strip()
    readme.write_text("custom", encoding="utf-8")
    write_readme_if_missing(tmp_path)
    assert readme.read_text(encoding="utf-8") == "custom"
