import io

import pytest
from PIL import Image

from scandl.errors import InvalidPageError, NetworkError
from scandl.tiles import stitch
from scandl.types import Tiles

COLOURS = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255)]
TILES = Tiles(width=25, height=18, size=10, url="t/{x}-{y}")


def _tile(x: int, y: int) -> bytes:
    width = min(10, TILES.width - x * 10)
    height = min(10, TILES.height - y * 10)
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), COLOURS[y * 3 + x]).save(buffer, "PNG")
    return buffer.getvalue()


def _fetch(url: str) -> bytes:
    x, y = (int(v) for v in url.removeprefix("t/").split("-"))
    return _tile(x, y)


def test_tiles_are_placed_on_their_grid_cell() -> None:
    page = Image.open(io.BytesIO(stitch(TILES, _fetch))).convert("RGB")
    assert page.size == (25, 18)
    for y, row_centre in enumerate((5, 14)):
        for x, col_centre in enumerate((5, 15, 22)):
            got = page.getpixel((col_centre, row_centre))
            assert all(abs(a - b) < 40 for a, b in zip(got, COLOURS[y * 3 + x], strict=True)), (x, y, got)


def test_unreadable_tile_is_an_invalid_page() -> None:
    def broken(url: str) -> bytes:
        return b"<html>not found</html>" if url == "t/2-1" else _fetch(url)

    with pytest.raises(InvalidPageError):
        stitch(TILES, broken)


def test_failed_tile_download_propagates() -> None:
    def offline(url: str) -> bytes:
        raise NetworkError("connection failed")

    with pytest.raises(NetworkError):
        stitch(TILES, offline)
