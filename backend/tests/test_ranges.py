import pytest

from app.ranges import RangeNotSatisfiable, parse_range


@pytest.mark.parametrize("header, expected", [
    (None, None),
    ("bytes=0-99", (0, 99)),
    ("bytes=500-", (500, 999)),
    ("bytes=-100", (900, 999)),
    ("bytes=-5000", (0, 999)),
    ("bytes=900-5000", (900, 999)),
    ("bytes=999-999", (999, 999)),
    # Not understood, so the whole file is sent.
    ("bytes=-", None),
    ("bytes=20-10", None),
    ("bytes=0-1,5-6", None),
    ("lines=0-1", None),
])
def test_ranges_of_a_1000_byte_file(header, expected):
    assert parse_range(header, 1000) == expected


@pytest.mark.parametrize("header, size", [("bytes=1000-", 1000), ("bytes=-0", 1000), ("bytes=0-", 0)])
def test_outside_the_file(header, size):
    with pytest.raises(RangeNotSatisfiable):
        parse_range(header, size)
