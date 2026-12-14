"""Payload checks for the page formats a download can arrive in besides JPEG."""

from __future__ import annotations

from collections.abc import Callable

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_JP2_SIGNATURE = b"\x00\x00\x00\x0cjP  \r\n\x87\n"
_JP2_CODESTREAM = b"jp2c"


def is_valid_png(data: bytes) -> bool:
    """True when data has the PNG signature and ends with the IEND chunk, which a cut-off download lacks."""
    return data.startswith(_PNG_SIGNATURE) and data.endswith(_PNG_END)


def _box(data: bytes, offset: int) -> tuple[int, bytes]:
    """(length, type) of the JP2 box at `offset`; length 0 means "to the end", 1 means a 64-bit length."""
    head = data[offset : offset + 16]
    size = int.from_bytes(head[:4], "big")
    if size == 0:
        size = len(data) - offset
    elif size == 1:
        size = int.from_bytes(head[8:16], "big")
    return size, head[4:8]


def is_valid_jp2(data: bytes) -> bool:
    """True when data is a JP2 file whose boxes add up exactly to its length and include the codestream."""
    if not data.startswith(_JP2_SIGNATURE):
        return False
    offset, kinds = 0, set()
    while offset < len(data):
        size, kind = _box(data, offset)
        if size < 8:
            return False
        kinds.add(kind)
        offset += size
    return offset == len(data) and _JP2_CODESTREAM in kinds


FORMAT_CHECKS: dict[str, Callable[[bytes], bool]] = {"png": is_valid_png, "jp2": is_valid_jp2}
