import io

import pytest
from PIL import Image

from scandl.formats import is_valid_jp2, is_valid_png


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(buffer, "PNG")
    return buffer.getvalue()


def _jp2() -> bytes:
    buffer = io.BytesIO()
    Image.effect_noise((64, 64), 60).convert("RGB").save(buffer, "JPEG2000")
    return buffer.getvalue()


def _jpeg() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "white").save(buffer, "JPEG")
    return buffer.getvalue()


def test_a_whole_png_is_valid_and_a_cut_off_one_is_not() -> None:
    whole = _png()
    assert is_valid_png(whole)
    assert not is_valid_png(whole[:-12])
    assert not is_valid_png(whole[: len(whole) // 2])
    assert not is_valid_png(b"")


def test_a_jpeg_sent_in_place_of_a_png_is_rejected() -> None:
    assert not is_valid_png(_jpeg())


def test_a_whole_jp2_is_valid_and_a_cut_off_one_is_not() -> None:
    whole = _jp2()
    assert is_valid_jp2(whole)
    assert not is_valid_jp2(whole[:-1])
    assert not is_valid_jp2(whole[: len(whole) // 2])
    assert not is_valid_jp2(whole + b"junk")
    assert not is_valid_jp2(b"")


def test_a_jpeg_sent_in_place_of_a_jp2_is_rejected() -> None:
    assert not is_valid_jp2(_jpeg())


@pytest.mark.parametrize("size_field", [b"\x00\x00\x00\x00", b"\x00\x00\x00\x01"])
def test_boxes_that_run_to_the_end_or_carry_a_64_bit_length_are_followed(size_field: bytes) -> None:
    whole = _jp2()
    start = whole.index(b"jp2c") - 4
    body = whole[start + 8 :]
    if size_field == b"\x00\x00\x00\x00":
        rebuilt = whole[:start] + size_field + b"jp2c" + body
    else:
        rebuilt = whole[:start] + size_field + b"jp2c" + (len(body) + 16).to_bytes(8, "big") + body
    assert is_valid_jp2(rebuilt)
