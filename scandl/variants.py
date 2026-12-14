"""Pick, per page, the file the user asked for: the original scan, the lossless PNG, or the default."""

from __future__ import annotations

from dataclasses import replace

from scandl.types import Config, Document, Page


def _preferred(page: Page, cfg: Config) -> Page:
    if cfg.original and page.original:
        variant = page.original
    elif cfg.lossless and page.lossless:
        variant = page.lossless
    else:
        return page
    return replace(page, url=variant.url, ext=variant.ext, tiles=None)


def preferred(doc: Document, cfg: Config) -> Document:
    """Swap in the variant each page offers for `cfg`; a page without one keeps its default file."""
    return replace(doc, pages=tuple(_preferred(page, cfg) for page in doc.pages))
