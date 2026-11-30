"""Windows-safe output names."""

import re

from scandl.types import Document, Page

_MAX_LEN = 120
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def _sanitize(text: str) -> str:
    text = _ILLEGAL.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = text[:_MAX_LEN].strip(" .")
    if text.split(".")[0].strip().upper() in _RESERVED:
        text = "_" + text
    return text


def render_name(template: str, doc: Document) -> str:
    """Render template with {title} {doc_id} {provider}, then make it Windows-safe.

    Unknown placeholders are left in the text verbatim (their braces are kept).
    Never returns an empty string: falls back to the sanitised doc_id, then "document".
    """
    values = {"title": doc.title, "doc_id": doc.doc_id, "provider": doc.provider}

    def substitute(match: re.Match[str]) -> str:
        return values.get(match.group(1), match.group(0))

    name = _sanitize(_PLACEHOLDER.sub(substitute, template))
    return name or _sanitize(doc.doc_id) or "document"


def page_filename(page: Page) -> str:
    """The one on-disk name of a page, shared by the engine and the packager."""
    return f"p{page.index:03d}.{page.ext}"
