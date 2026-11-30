import pytest

from scandl.naming import render_name
from scandl.types import Document


def _doc(title: str, doc_id: str = "btv1b1") -> Document:
    return Document("gallica", doc_id, title, "https://x", ())


T = "{title}_{doc_id}"


def test_illegal_characters_removed() -> None:
    name = render_name(T, _doc('A<b>:"c"/d\\e|f?g*h\x01'))
    assert not any(ch in name for ch in '<>:"/\\|?*\x01')
    assert name.endswith("_btv1b1")


@pytest.mark.parametrize("title", ["CON", "nul", "com1", "LPT9"])
def test_reserved_names_are_defused(title: str) -> None:
    name = render_name("{title}", _doc(title))
    assert name.upper() != title.upper()
    assert name.upper().lstrip("_") == title.upper()


def test_trailing_dot_and_space_stripped() -> None:
    assert not render_name("{title}", _doc("Hello. . ")).endswith((".", " "))


def test_whitespace_collapsed() -> None:
    assert render_name("{title}", _doc("a   b\t\nc")) == "a b c"


def test_unicode_preserved() -> None:
    assert render_name(T, _doc("Orchestre à cordes – Café 漢字")) == "Orchestre à cordes – Café 漢字_btv1b1"


def test_long_title_capped() -> None:
    assert 0 < len(render_name(T, _doc("x" * 500))) <= 120


def test_empty_title_falls_back_to_doc_id() -> None:
    assert render_name("{title}", _doc("  ?? ", "ark1")) == "ark1"


def test_unknown_placeholder_does_not_crash() -> None:
    assert render_name("{nope}-{doc_id}", _doc("t")) == "{nope}-btv1b1"


def test_provider_placeholder() -> None:
    assert render_name("{provider}/{doc_id}", _doc("t")) == "gallica btv1b1"
