import pytest

from scandl.types import Config, Document, Page, Tiles, Variant
from scandl.variants import preferred

PNG = Variant("https://x/p1.png", "png")
JP2 = Variant("https://x/p1.jp2", "jp2")


def _page(**variants: Variant) -> Page:
    return Page(1, "1", "https://x/p1.jpg", **variants)


def _chosen(page: Page, **flags: bool) -> tuple[str, str]:
    doc = Document("p", "id", "t", "https://x", (page,))
    chosen = preferred(doc, Config(**flags)).pages[0]
    return chosen.url, chosen.ext


@pytest.mark.parametrize(
    ("flags", "variants", "expected"),
    [
        ({}, {"lossless": PNG, "original": JP2}, ("https://x/p1.jpg", "jpg")),
        ({"lossless": True}, {"lossless": PNG, "original": JP2}, ("https://x/p1.png", "png")),
        ({"original": True}, {"lossless": PNG, "original": JP2}, ("https://x/p1.jp2", "jp2")),
        ({"lossless": True, "original": True}, {"lossless": PNG, "original": JP2}, ("https://x/p1.jp2", "jp2")),
        ({"original": True}, {"lossless": PNG}, ("https://x/p1.jpg", "jpg")),
        ({"lossless": True, "original": True}, {"lossless": PNG}, ("https://x/p1.png", "png")),
        ({"lossless": True, "original": True}, {}, ("https://x/p1.jpg", "jpg")),
        ({"lossless": True}, {"original": JP2}, ("https://x/p1.jpg", "jpg")),
    ],
)
def test_the_page_follows_the_requested_variant_and_falls_back(flags, variants, expected) -> None:
    assert _chosen(_page(**variants), **flags) == expected


def test_a_variant_replaces_the_tile_grid() -> None:
    tiled = Page(1, "1", "https://x/p1.jpg", tiles=Tiles(100, 100, 50, "https://x/{x}-{y}"), lossless=PNG)
    doc = Document("p", "id", "t", "https://x", (tiled,))
    assert preferred(doc, Config(lossless=True)).pages[0].tiles is None
    assert preferred(doc, Config()).pages[0].tiles is not None


def test_every_page_is_decided_on_its_own() -> None:
    pages = (_page(lossless=PNG), Page(2, "2", "https://x/p2.jpg"))
    chosen = preferred(Document("p", "id", "t", "https://x", pages), Config(lossless=True)).pages
    assert [(p.index, p.ext) for p in chosen] == [(1, "png"), (2, "jpg")]
