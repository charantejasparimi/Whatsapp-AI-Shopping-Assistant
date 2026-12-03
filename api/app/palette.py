"""The fixed colour list and size rules.

Colours come from this list (not free text) so a later "red shirts from this brand" search
means one thing. Sizes are normalised so "XXL" and "2XL" are the same size.
"""

import re

# key: (English, Telugu, hex)
PALETTE: dict[str, tuple[str, str, str]] = {
    "black": ("Black", "నలుపు", "#1C1B1A"),
    "white": ("White", "తెలుపు", "#FFFFFF"),
    "grey": ("Grey", "బూడిద", "#BDBDBD"),
    "charcoal": ("Charcoal", "చార్‌కోల్", "#3C3C3C"),
    "grey-melange": ("Grey melange", "బూడిద మెలంజ్", "#A7A9AC"),
    "navy": ("Navy", "నేవీ", "#1F2A5C"),
    "blue": ("Blue", "నీలం", "#2A5FAF"),
    "sky-blue": ("Sky blue", "ఆకాశ నీలం", "#7FB2E5"),
    "blue-melange": ("Blue melange", "నీలం మెలంజ్", "#2F4A7A"),
    "teal": ("Teal", "టీల్", "#1F7A7A"),
    "green": ("Green", "ఆకుపచ్చ", "#2E7D32"),
    "bottle-green": ("Bottle green", "బాటిల్ గ్రీన్", "#1E4D2B"),
    "olive": ("Olive", "ఆలివ్", "#6B7A3A"),
    "red": ("Red", "ఎరుపు", "#C62828"),
    "maroon": ("Maroon", "మెరూన్", "#7B1E2B"),
    "wine": ("Wine", "వైన్", "#5E1A33"),
    "pink": ("Pink", "గులాబీ", "#E91E63"),
    "peach": ("Peach", "పీచ్", "#F4B59A"),
    "orange": ("Orange", "నారింజ", "#EF6C00"),
    "yellow": ("Yellow", "పసుపు", "#F9D22F"),
    "mustard": ("Mustard", "మస్టర్డ్", "#C99A0E"),
    "purple": ("Purple", "ఊదా", "#6A3D9A"),
    "lavender": ("Lavender", "లావెండర్", "#B9A6D9"),
    "brown": ("Brown", "గోధుమ", "#6D4C33"),
    "tan": ("Tan", "టాన్", "#A35A17"),
    "beige": ("Beige", "బీజ్", "#D8C7A6"),
    "cream": ("Cream", "క్రీమ్", "#F1E8D2"),
}

# Photos uploaded without choosing a colour go to this special colour of the model.
# It is a valid key for a model's colours but is not offered in the palette.
UNTAGGED = "untagged"
UNTAGGED_INFO = ("No colour", "రంగు ఇవ్వలేదు", "#D8D3C7")

# Every key a model's colour can have: the palette plus "untagged".
COLOUR_INFO: dict[str, tuple[str, str, str]] = {UNTAGGED: UNTAGGED_INFO, **PALETTE}

_LETTER_ORDER = ["XXS", "XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL", "6XL"]
_X_RUN = re.compile(r"^(X{2,6})L$")


def normalize_size(raw: str) -> str:
    """'xxl' -> '2XL', ' l ' -> 'L', '32' -> '32', 'Free size' -> 'FREE SIZE'."""
    s = re.sub(r"\s+", " ", raw.strip().upper())
    m = _X_RUN.match(s)
    if m:
        s = f"{len(m.group(1))}XL"
    return s


def size_sort(label: str) -> int:
    """Letter sizes in wearing order, then waist/chest numbers, then anything else."""
    if label in _LETTER_ORDER:
        return _LETTER_ORDER.index(label)
    if label.isdigit():
        return 100 + int(label)
    return 1000
