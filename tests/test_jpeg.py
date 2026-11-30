from scandl.jpeg import is_valid_jpeg

_BODY = b"\x00" * 20000


def test_valid() -> None:
    assert is_valid_jpeg(b"\xff\xd8" + _BODY + b"\xff\xd9")


def test_truncated_tail() -> None:
    assert not is_valid_jpeg(b"\xff\xd8" + _BODY)


def test_tiny_payload() -> None:
    assert not is_valid_jpeg(b"\xff\xd8\xff\xd9")


def test_wrong_header() -> None:
    assert not is_valid_jpeg(b"\x89P" + _BODY + b"\xff\xd9")


def test_size_boundary() -> None:
    exact = b"\xff\xd8" + b"\x00" * 9996 + b"\xff\xd9"
    assert len(exact) == 10000
    assert not is_valid_jpeg(exact)
    assert is_valid_jpeg(exact[:-2] + b"\x00\xff\xd9")
