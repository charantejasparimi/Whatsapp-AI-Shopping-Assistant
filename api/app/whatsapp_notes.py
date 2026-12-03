"""Short adapter-level notes for WhatsApp customers, in the chat language.

Separate from `whatsapp_replies` (the dialogue's templates): these are sent by the transport
adapter around an owner handover, plus the owner-configured shop facts (address, hours,
phone, map link) from settings. Every text has en, te (Telugu script) and tenglish (Telugu in
Latin letters). Configured values are inserted verbatim; nothing is guessed.

No database, network or AI calls.
"""

import re
from typing import Literal

from pydantic import ValidationError

from app.config import get_settings
from app.whatsapp_types import Language

ShopTopic = Literal["location", "hours", "phone"]
LANGUAGES: tuple[str, ...] = ("en", "te", "tenglish")

NOTES: dict[str, dict[Language, str]] = {
    # Sent once, on the customer's first message after a handover the owner has not answered.
    # {owner}: "the BCube owner" / "the owner" (see _owner()).
    "owner_waiting": {
        "en": "I've told {owner}; they'll reply here soon.",
        "te": "{owner}కి తెలియజేశాను; వారు త్వరలో ఇక్కడే సమాధానం ఇస్తారు.",
        "tenglish": "{owner} ki cheppanu; vaaru tondaralo ikkade reply istaru.",
    },
    "hours": {
        "en": "We're open {hours}.",
        "te": "{shop} సమయాలు: {hours}.",
        "tenglish": "{shop} timings: {hours}.",
    },
    # {shop}: the shop name, or "Our shop" / "మా షాప్" / "Ma shop" (see _shop()).
    "address": {
        "en": "{shop} address: {address}.",
        "te": "{shop} అడ్రస్: {address}.",
        "tenglish": "{shop} address: {address}.",
    },
    "maps": {
        "en": "Map: {url}",
        "te": "మ్యాప్: {url}",
        "tenglish": "Map: {url}",
    },
    "phone": {
        "en": "You can call {shop} on {phone}.",
        "te": "{shop} నంబర్: {phone}. మీరు కాల్ చేయవచ్చు.",
        "tenglish": "{shop} number: {phone}. Call cheyyochu.",
    },
}

# Shop name fallbacks: (sentence start, inside a sentence) per language.
_NO_NAME: dict[Language, tuple[str, str]] = {
    "en": ("Our shop", "the shop"),
    "te": ("మా షాప్", "మా షాప్"),
    "tenglish": ("Ma shop", "ma shop"),
}
_OWNER: dict[Language, tuple[str, str]] = {
    "en": ("the {name} owner", "the owner"),
    "te": ("{name} ఓనర్‌", "ఓనర్‌"),
    "tenglish": ("{name} owner", "Owner"),
}

# Owner-approved Telugu renderings of a configured address (compared case/space-insensitively).
# Any other address is shown exactly as configured; there is no transliteration.
TELUGU_ADDRESSES: dict[str, str] = {
    "near govt college, chodavaram": "చోడవరం, ప్రభుత్వ కళాశాల దగ్గర",
}


def _lang(lang: str | None) -> Language:
    return lang if lang in LANGUAGES else "en"  # type: ignore[return-value]


def note(key: str, lang: str | None, **kw: object) -> str:
    return NOTES[key][_lang(lang)].format(**kw)


def _setting(name: str) -> str:
    """One shop setting, stripped; "" when not configured (or settings cannot load)."""
    try:
        value = getattr(get_settings(), name, "")
    except ValidationError:
        return ""
    return str(value or "").strip()[:300]


def _sentence(value: str) -> str:
    """Configured text without a trailing full stop (the template adds one)."""
    return value.rstrip(" .")


def _shop(lang: str | None, start: bool = True) -> str:
    """SHOP_NAME when configured, else a generic "our shop" in the chat language."""
    name = _setting("shop_name")
    return name or _NO_NAME[_lang(lang)][0 if start else 1]


def _owner(lang: str | None) -> str:
    named, plain = _OWNER[_lang(lang)]
    name = _setting("shop_name")
    return named.format(name=name) if name else plain


def _address(address: str, lang: str | None) -> str:
    if _lang(lang) == "te":
        key = " ".join(address.lower().split()).rstrip(" .")
        return TELUGU_ADDRESSES.get(key, address)
    return address


def shop_info_reply(topic: ShopTopic, lang: Language) -> str | None:
    """The configured shop fact for `topic` in the chat language; None when not configured."""
    if topic == "hours":
        hours = _setting("shop_hours")
        return note("hours", lang, hours=_sentence(hours), shop=_shop(lang)) if hours else None
    if topic == "phone":
        phone = _setting("shop_phone")
        return note("phone", lang, phone=phone, shop=_shop(lang, start=_lang(lang) != "en")) if phone else None
    if topic == "location":
        address, url = _setting("shop_address"), _setting("shop_maps_url")
        parts = []
        if address:
            parts.append(note("address", lang, address=_sentence(_address(address, lang)), shop=_shop(lang)))
        if url:
            parts.append(note("maps", lang, url=url))
        return "\n".join(parts) or None
    return None


def owner_waiting_note(lang: Language | None) -> str:
    """The one note sent after a handover while the owner has not replied yet."""
    text = note("owner_waiting", lang, owner=_owner(lang))
    hours = shop_info_reply("hours", _lang(lang))
    return f"{text} {hours}" if hours else text


_NUMBER_ASK = re.compile(
    r"(?:\b(?:number|numbr|nambar|nambaru|numberu|phone|fone|mobile|contact|call)\b"
    r"|నంబర్|నెంబర్|నంబరు|ఫోన్|మొబైల్)",
    re.IGNORECASE,
)


def asks_for_number(text: str | None) -> bool:
    """'owner number ivvu', 'phone number?', 'ఓనర్ నంబర్ ఇవ్వండి'."""
    return bool(_NUMBER_ASK.search(text or ""))


def with_owner_phone(reply: str, customer_text: str | None, lang: Language | None) -> str:
    """A handover reply plus the shop phone, when the customer asked for a number and
    SHOP_PHONE is configured; otherwise the reply unchanged."""
    if not asks_for_number(customer_text):
        return reply
    phone = shop_info_reply("phone", _lang(lang))
    return f"{reply}\n{phone}" if phone else reply
