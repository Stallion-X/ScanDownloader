"""JPEG payload validation."""

_MIN_BYTES = 10000


def is_valid_jpeg(data: bytes) -> bool:
    """True when data is larger than 10000 bytes and has JPEG SOI/EOI markers."""
    return len(data) > _MIN_BYTES and data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9")
