import pytest

from app.palette import PALETTE, normalize_size, size_sort


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("xxl", "2XL"), (" L ", "L"), ("XXXL", "3XL"), ("2xl", "2XL"), ("32", "32"), ("free  size", "FREE SIZE")],
)
def test_sizes_are_normalized(raw, expected):
    assert normalize_size(raw) == expected


def test_sizes_sort_in_wearing_order_then_numbers():
    labels = ["2XL", "32", "S", "FREE SIZE", "XL", "28", "M"]
    assert sorted(labels, key=size_sort) == ["S", "M", "XL", "2XL", "28", "32", "FREE SIZE"]


def test_every_colour_has_english_telugu_and_hex():
    for key, (en, te, hex_) in PALETTE.items():
        assert en and te and hex_.startswith("#") and len(hex_) == 7, key


def test_untagged_is_a_colour_key_but_not_offered_in_the_palette():
    import asyncio

    from app.palette import COLOUR_INFO, UNTAGGED
    from app.stock import palette

    keys = [c["key"] for c in asyncio.run(palette())]
    assert UNTAGGED not in keys and UNTAGGED in COLOUR_INFO
    assert COLOUR_INFO[UNTAGGED][0] == "No colour"
