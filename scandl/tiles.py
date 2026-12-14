"""Rebuild a page from its tile grid and encode it as one JPEG."""

from __future__ import annotations

import io
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from PIL import Image

from scandl.errors import InvalidPageError
from scandl.types import Tiles

_QUALITY = 95
_TILE_WORKERS = 4


def stitch(tiles: Tiles, fetch: Callable[[str], bytes]) -> bytes:
    """Fetch the tiles a few at a time, paste each at its grid position, return the page as JPEG."""
    cells = [(x, y) for y in range(math.ceil(tiles.height / tiles.size))
             for x in range(math.ceil(tiles.width / tiles.size))]
    pool = ThreadPoolExecutor(_TILE_WORKERS, thread_name_prefix="scandl-tile")
    try:
        blobs = list(pool.map(fetch, [tiles.url.format(x=x, y=y) for x, y in cells]))
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    canvas = Image.new("RGB", (tiles.width, tiles.height), "white")
    for (x, y), blob in zip(cells, blobs, strict=True):
        try:
            with Image.open(io.BytesIO(blob)) as tile:
                canvas.paste(tile.convert("RGB"), (x * tiles.size, y * tiles.size))
        except (OSError, Image.DecompressionBombError) as exc:
            raise InvalidPageError(f"tile {x},{y} is not a readable image") from exc
    out = io.BytesIO()
    canvas.save(out, "JPEG", quality=_QUALITY)
    return out.getvalue()
