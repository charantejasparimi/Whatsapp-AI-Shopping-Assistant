"""Deterministic rules that run before the model (chunk R of the v2 plan).

Pure functions only: no database, Groq or FastAPI. Every fast path matches the *whole*
message (after removing politeness/filler words), so a mixed message such as
"Hi, blue hoodie XL" is never swallowed by a rule and always reaches the model.
English, Telugu script and Tenglish (Telugu in English letters) are covered.
See docs/whatsapp-agent/v2-implementation-plan.md section 3.R.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Literal

from app.whatsapp_types import (
    DetailTopic,
    DialogueInput,
    DialogueState,
    FilterField,
    FilterPatch,
    Language,
    NumberPatch,
    Reference,
    TextPatch,
    TurnAction,
)

# ---------------------------------------------------------------- normalisation

_TELUGU = re.compile(r"[ఀ-౿]")
_REPEAT = re.compile(r"([a-z])\1{2,}")  # "hiiii" -> "hi", "okkkk" -> "ok"; "good" is untouched


def norm(text: str | None) -> str:
    """Casefolded, punctuation/emoji-free, single-spaced text. Telugu vowel signs are kept."""
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text).casefold()
    s = s.replace("‌", "").replace("‍", "")  # ZWNJ/ZWJ inside Telugu words
    s = re.sub(r"['’`´]", "", s)  # "don't" -> "dont"
    out = []
    for ch in s:
        if ch.isalnum() or ("ఀ" <= ch <= "౿"):
            out.append(ch)
        else:
            out.append(" ")
    s = _REPEAT.sub(r"\1", "".join(out))
    return " ".join(s.split())


def _tokens(text: str | None) -> list[str]:
    return norm(text).split()


def _is_telugu(text: str) -> bool:
    return bool(_TELUGU.search(text or ""))


# Politeness / address words that never change the meaning of a short message.
_BASE_FILLER = {
    "please", "pls", "plz", "plss", "sir", "madam", "mam", "maam", "anna", "akka", "bro", "brother",
    "garu", "gaaru", "andi", "ji", "boss", "dear", "friend",
    "అండి", "అన్నా", "అన్న", "గారు", "సార్", "మేడం", "అక్కా", "అక్క", "ప్లీజ్",
}


def _only(tokens: list[str], is_core, filler: set[str]) -> bool:
    """True when every token is core or filler and at least one is core."""
    core = 0
    for t in tokens:
        if is_core(t):
            core += 1
        elif t not in filler:
            return False
    return core > 0


def _starts(token: str, prefixes: Iterable[str]) -> bool:
    return any(token.startswith(p) for p in prefixes)


# ---------------------------------------------------------------- media

_MEDIA = {"[photo]": "photo", "[voice note]": "voice", "[video]": "video", "[document]": "document"}


MediaKind = Literal["photo", "voice", "video", "document"]


def media_kind(text: str | None) -> MediaKind | None:
    """The bridge's placeholders: "[Photo]" (optionally "[Photo] <caption>"), "[Voice note]",
    "[Video]", "[Document]" (whatsapp-bridge/src/messaging.js messageText)."""
    s = (text or "").strip().lower()
    for placeholder, kind in _MEDIA.items():
        if s == placeholder or (kind == "photo" and s.startswith(placeholder + " ")):
            return kind
    return None


def _bare_media(text: str | None) -> bool:
    return (text or "").strip().lower() in _MEDIA


# ---------------------------------------------------------------- language

_TE_WORDS = {"telugu", "telgu", "thelugu", "telugulo", "teluguloo", "tellugu", "telegu", "telug", "thelgu",
             "telungu", "telgulo", "tellugulo"}
_EN_WORDS = {"english", "inglish", "englis", "englishlo", "eng", "englsh", "inglis", "engilsh", "englih",
             "inglishlo"}
_TG_WORDS = {"tenglish", "telglish", "tinglish", "teluglish", "tanglish", "tg", "tenglis", "tenglsh", "tinglis"}
_SCRIPT_WORDS = {"letters", "letter", "lipi", "script", "roman", "alphabets", "mix", "mixed", "mixing"}
_TE_PREFIX = ("తెలుగు", "తెలుగ్", "తెలుగ", "తెలగు")
_EN_PREFIX = ("ఇంగ్లీష్", "ఇంగ్లిష్", "ఇంగ్లీషు", "ఇంగ్లిషు")
_LANG_FILLER = _BASE_FILLER | {
    "lo", "lone", "loney", "lonu", "cheppu", "cheppandi", "chepandi", "cheppara", "chepu",
    "matladu", "matladandi", "maatladu", "maatladandi", "matladukundam", "maatladukundam",
    "matladali", "maatladali", "reply", "replies", "chey", "cheyandi", "ivvu", "ivvandi",
    "kavali", "kavalenu", "kaavali", "kavalandi", "in", "language", "lang", "bhasha", "basha",
    "use", "me", "i", "want", "prefer", "speak", "talk", "ok", "okay", "sare", "sari", "fine",
    "is", "only", "the", "can", "you", "we", "do", "would", "like", "choose", "select", "my",
    "it", "chat", "type", "write", "lets", "let", "us", "go", "with", "better", "preferred",
    "లో", "భాష", "భాషలో", "చెప్పండి", "చెప్పు", "మాట్లాడండి", "మాట్లాడు", "కావాలి", "సరే", "లోనే",
}
_SLASH = {
    "/te": "te", "/telugu": "te", "/en": "en", "/english": "en",
    "/tenglish": "tenglish", "/tg": "tenglish",
}
_LANG_DIGITS: dict[int, Language] = {1: "te", 2: "en", 3: "tenglish"}


def _digit(text: str | None) -> int | None:
    """A message that is only one number (Telugu digits and keycap emoji allowed)."""
    t = _tokens(text)
    if len(t) == 1 and t[0].isdigit() and len(t[0]) <= 2:
        try:
            return int(t[0])
        except ValueError:
            return None
    return None


def parse_language(text: str | None, stage: str) -> Language | None:
    """Whole-message language choice. Digits 1/2/3 count only in the language stage."""
    raw = (text or "").strip().lower()
    if raw in _SLASH:
        return _SLASH[raw]  # type: ignore[return-value]
    if stage == "language":
        n = _digit(text)
        if n in _LANG_DIGITS:
            return _LANG_DIGITS[n]
    toks = _tokens(text)
    # "te"/"en"/"tg" alone are too short to trust outside the slash form.
    if len(toks) == 1 and toks[0] in {"te", "en", "eng", "tg"}:
        return None
    has_te = any(t in _TE_WORDS or _starts(t, _TE_PREFIX) for t in toks)
    has_en = any(t in _EN_WORDS or _starts(t, _EN_PREFIX) for t in toks)
    has_tg = any(t in _TG_WORDS for t in toks)
    script = any(t in _SCRIPT_WORDS for t in toks)

    def core(t: str) -> bool:
        return (
            t in _TE_WORDS or t in _EN_WORDS or t in _TG_WORDS or t in _SCRIPT_WORDS
            or _starts(t, _TE_PREFIX) or _starts(t, _EN_PREFIX)
        )

    if not _only(toks, core, _LANG_FILLER) or not (has_te or has_en or has_tg):
        return None
    if has_tg or (has_te and has_en) or (has_en and script):
        return "tenglish"
    if has_te:
        return "te"
    return "en"


# Loose spellings that still clearly name a language ("tellugu lo", "inglish", "tinglish").
_LANG_MENTION_PREFIX = ("telu", "telg", "tellu", "thelu", "tele", "tengl", "tingl", "telgl", "engl", "ingl")


def mentions_language(text: str | None) -> bool:
    """True when the message names a language at all (a model-chosen language is trusted only
    then: "shirt" is never a language choice)."""
    if parse_language(text, "language"):
        return True
    for t in _tokens(text):
        if t in _TE_WORDS or t in _EN_WORDS or t in _TG_WORDS:
            return True
        if _starts(t, _TE_PREFIX) or _starts(t, _EN_PREFIX) or _starts(t, _LANG_MENTION_PREFIX):
            return True
    return False


# ---------------------------------------------------------------- assistant / owner choice

_ASSISTANT_WORDS = {
    "bot", "assistant", "asistant", "assistent", "assist", "ai", "automated", "chatbot", "robot",
    "బాట్", "అసిస్టెంట్", "అసిస్టెంట్‌",
}
_OWNER_WORDS = {"owner", "ownr", "oner", "human", "person", "manager", "malik", "yajamani"}
_OWNER_PREFIX = ("ఓనర్", "యజమాని", "యజమాను", "మనిషి")
_CHOICE_FILLER = _BASE_FILLER | {
    "is", "fine", "ok", "okay", "sare", "sari", "the", "with", "to", "tho", "thoti", "i", "want",
    "need", "kavali", "kaavali", "chalu", "enough", "continue", "go", "let", "lets", "speak",
    "talk", "chat", "matladatha", "matladali", "maatladali", "matladanu", "matladata",
    "maatladatanu", "matladtanu", "will", "prefer", "ani", "use", "help", "me", "a", "an",
    "real", "shop", "shopping", "store", "connect", "call", "can", "could", "you", "your",
    "please", "of", "just", "only", "better", "good", "live", "actual", "directly",
    "చాలు", "సరే", "కావాలి", "తో", "మాట్లాడతాను", "మాట్లాడాలి", "షాప్", "షాపింగ్", "తోనే",
    "హెల్ప్", "నేను", "కి", "గారితో",
}


def _owner_token(t: str) -> bool:
    return t in _OWNER_WORDS or _starts(t, _OWNER_PREFIX)


def _assistant_token(t: str) -> bool:
    return t in _ASSISTANT_WORDS or _starts(t, ("అసిస్టెంట్", "బాట్"))


def is_owner_request(text: str | None) -> bool:
    """A message asking for the owner/a human ("owner", "owner tho matladali", "ఓనర్‌తో
    మాట్లాడాలి", "talk to a human", or any message of up to 8 words naming the owner).
    No digits: "2" is owner only in the choice stage."""
    toks = _tokens(text)
    if any(_assistant_token(t) for t in toks):
        return False
    if _only(toks, _owner_token, _CHOICE_FILLER):
        return True
    # Short messages that name the owner anywhere: "owner number ivvu bro", "anna owner tho
    # matladali". (A phone-number request is answered by the dialogue when SHOP_PHONE is set.)
    # A shopping question that merely mentions the owner ("owner, what is the price?") is not one.
    return (
        0 < len(toks) <= 8
        and any(_owner_token(t) for t in toks)
        and not any(t in _NO_WORDS for t in toks)
        and detail_topic_hint(text) is None
    )


def parse_choice(text: str | None, stage: str) -> Literal["assistant", "owner"] | None:
    """"assistant" | "owner" | None. Digits 1/2 count only in the choice stage."""
    if stage == "choice":
        n = _digit(text)
        if n == 1:
            return "assistant"
        if n == 2:
            return "owner"
    if is_owner_request(text):
        return "owner"
    toks = _tokens(text)
    if any(_owner_token(t) for t in toks):
        return None
    if _only(toks, _assistant_token, _CHOICE_FILLER):
        return "assistant"
    return None


# ---------------------------------------------------------------- greeting / thanks

_GREETING_WORDS = {
    "hi", "hii", "hiya", "hai", "hello", "helo", "hellow", "hallo", "hey", "heyy", "hlo", "hloo",
    "namaskaram", "namaskaaram", "namaskar", "namaste", "namasthe", "namasthey", "vanakkam",
    "gm", "morning", "evening", "afternoon",
    "హాయ్", "హలో", "నమస్కారం", "నమస్తే", "నమస్కారాలు",
}
_THANKS_WORDS = {
    "thanks", "thank", "thanku", "thankyou", "thx", "thnx", "tnx", "tq", "ty", "tqs", "thnks",
    "dhanyavadalu", "dhanyavaadalu", "dhanyavaadaalu", "danyavadalu", "dhanyavad", "dhanyawad",
    "ధన్యవాదాలు", "ధన్యవాదం", "థాంక్స్", "థాంక్యూ", "థ్యాంక్స్",
}
_GREETING_FILLER = _BASE_FILLER | {"there", "all", "everyone", "good", "you", "u", "so", "much", "very",
                                   "a", "lot", "ok", "okay", "sare", "andi", "again", "and"}
# Closing a chat: "that's it", "nothing", "ok bye", "chaalu", "సరిపోతుంది". Each core word means
# "done" on its own; "inka emi vaddu" / "ఇంకేమీ వద్దు" (nothing more) is checked as a phrase.
_CLOSING_WORDS = {"thats", "nothing", "bye", "byee", "byebye", "tata", "chaalu", "chalu", "saripotundi",
                  "saripothundi", "saripoyindi", "సరిపోతుంది", "చాలు", "బై"}
_CLOSING_FILLER = _GREETING_FILLER | _THANKS_WORDS | {"it", "is", "all", "else", "no", "nope", "for", "now",
                                                      "today", "that", "inka", "ika", "ఇంక", "ఇంకా"}
_NOTHING_MORE = {"emi", "emee", "em", "yemi", "emiyu", "edi", "ఏమీ", "ఏం", "ఇంకేమీ", "ఇంకేం"}


def is_closing(text: str | None) -> bool:
    """"that's it", "thats it thank you", "nothing", "no thanks", "ok bye", "inka emi vaddu",
    "chaalu", "ఇంకేమీ వద్దు", "సరిపోతుంది": the customer is done for now."""
    toks = _tokens(text)
    if not toks:
        return False
    if _only(toks, lambda t: t in _CLOSING_WORDS, _CLOSING_FILLER):
        return True
    # "no thanks" / "no thank you": a refusal that closes politely.
    if any(t in _NO_WORDS for t in toks) and any(t in _THANKS_WORDS for t in toks) and \
            _only(toks, lambda t: t in _THANKS_WORDS, _CLOSING_FILLER | _NO_WORDS):
        return True
    # "inka emi vaddu" / "ఇంకేమీ వద్దు": nothing (more) + a no-word.
    return any(t in _NOTHING_MORE for t in toks) and any(t in _NO_WORDS for t in toks) and \
        _only(toks, lambda t: t in _NOTHING_MORE, _CLOSING_FILLER | _NO_WORDS)


def greeting_or_thanks(text: str | None) -> Literal["greeting", "thanks"] | None:
    """"greeting" | "thanks" for a pure greeting/thanks message, else None."""
    raw = (text or "").strip()
    if raw and all(ch in "🙏 " for ch in raw):
        return "thanks"
    toks = _tokens(text)
    if not toks:
        return None
    # "good" alone is not a greeting; "good morning" is.
    if _only(toks, lambda t: t in _THANKS_WORDS, _GREETING_FILLER):
        return "thanks"
    if _only(toks, lambda t: t in _GREETING_WORDS, _GREETING_FILLER) and toks != ["good"]:
        return "greeting"
    if is_closing(text):
        return "thanks"
    return None


# ---------------------------------------------------------------- positions

_POSITION_WORDS: dict[str, int] = {
    "first": 1, "1st": 1, "one": 1, "modati": 1, "modhati": 1, "modatidi": 1, "modatidhi": 1,
    "modatadi": 1, "modatidhe": 1, "modhatidi": 1, "fst": 1,
    "second": 2, "2nd": 2, "two": 2, "rendo": 2, "rendodi": 2, "rendodhi": 2, "rendava": 2,
    "rendavadi": 2, "rendavadhi": 2, "rendovadi": 2, "rendoo": 2,
    "third": 3, "3rd": 3, "three": 3, "moodo": 3, "mudo": 3, "moododi": 3, "mudodi": 3,
    "moodavadi": 3, "mudavadi": 3, "moododhi": 3, "muudo": 3,
}
_POSITION_PREFIX: tuple[tuple[str, int], ...] = (("మొదట", 1), ("రెండో", 2), ("రెండవ", 2), ("మూడో", 3), ("మూడవ", 3))
_POSITION_FILLER = _BASE_FILLER | {
    "the", "one", "di", "dhi", "item", "product", "option", "number", "no", "num", "nu", "that",
    "show", "it", "this", "is", "ok", "okay", "i", "want", "like", "take", "choose", "select",
    "kavali", "kaavali", "chupinchu", "chupinchandi", "chupandi", "choopinchu", "idi", "adi",
    "dress", "piece", "pick", "go", "with", "for", "me", "sare",
    "ది", "దాన్ని", "కావాలి", "చూపించండి", "చూపించు", "అది", "ఐటమ్", "నంబర్",
}


def _position_of(token: str) -> int | None:
    if token.isdigit() and len(token) <= 2:
        try:
            n = int(token)
        except ValueError:
            return None
        return n if n >= 1 else None
    if token in _POSITION_WORDS:
        return _POSITION_WORDS[token]
    for prefix, n in _POSITION_PREFIX:
        if token.startswith(prefix):
            return n
    return None


def parse_position(text: str | None) -> int | None:
    """"1", "first", "2nd one", "second", "rendo di", "రెండో", "modati", "option 3" -> 1..99."""
    toks = _tokens(text)
    found = [p for t in toks if (p := _position_of(t)) is not None]
    # "one" is both a position word and filler ("2nd one"): drop it when another position exists.
    if len(found) > 1 and "one" in toks:
        toks = [t for t in toks if t != "one"]
        found = [p for t in toks if (p := _position_of(t)) is not None]
    if len(set(found)) != 1:
        return None
    if not _only(toks, lambda t: _position_of(t) is not None, _POSITION_FILLER):
        return None
    return found[0]


# ---------------------------------------------------------------- yes / no

_YES_WORDS = {
    "yes", "yeah", "yea", "yep", "yup", "ya", "yaa", "yah", "yess", "haa", "haan", "ha", "han",
    "ok", "okay", "okey", "okk", "k", "kk", "sure", "fine", "sare", "sari", "sarey",
    "avunu", "aunu", "avnu", "alright", "correct", "done", "right", "please", "pls", "ahead",
    "అవును", "సరే", "హా", "ఓకే", "ఔను", "హాం",
}
_YES_FILLER = _BASE_FILLER | {"do", "it", "that", "is", "go", "thanks", "thank", "you", "ji",
                              "andi", "check", "cheyandi", "cheyyandi", "chey", "the", "a", "good",
                              "చేయండి", "చెయ్యండి"}
_NO_WORDS = {
    "no", "nope", "nah", "na", "noo", "not", "dont", "vaddu", "vadhu", "vaddhu", "vaddule",
    "ledu", "kaadu", "kadu", "nahi", "nahin", "never",
    "వద్దు", "లేదు", "కాదు", "వద్దులే", "అక్కర్లేదు",
}
_NO_FILLER = _BASE_FILLER | {"thanks", "thank", "you", "needed", "need", "want", "it", "that", "ok",
                             "okay", "now", "for", "andi", "its", "fine", "required", "necessary"}


def is_affirmative(text: str | None) -> bool:
    raw = (text or "").strip()
    if raw and all(ch in "👍✅👌🙂😊 ️" for ch in raw) and any(ch in "👍✅👌" for ch in raw):
        return True
    toks = _tokens(text)
    if any(t in _NO_WORDS for t in toks):
        return False
    return _only(toks, lambda t: t in _YES_WORDS, _YES_FILLER)


def is_negative(text: str | None) -> bool:
    raw = (text or "").strip()
    if raw and all(ch in "👎❌ ️" for ch in raw):
        return True
    toks = _tokens(text)
    return _only(toks, lambda t: t in _NO_WORDS, _NO_FILLER)


# ---------------------------------------------------------------- explicit clears

_FIELD_WORDS: dict[str, FilterField] = {
    "brand": "brand", "brands": "brand", "brnd": "brand", "company": "brand",
    "size": "size", "sizes": "size", "saiz": "size",
    "colour": "colour", "color": "colour", "colours": "colour", "colors": "colour", "rang": "colour",
    "rangu": "colour", "rangulu": "colour", "ranglu": "colour", "clr": "colour",
    "fabric": "fabric", "material": "fabric", "cloth": "fabric",
    "budget": "budget", "price": "budget", "rate": "budget", "dhara": "budget", "cost": "budget",
    "range": "budget", "limit": "budget",
}
_FIELD_PREFIX: tuple[tuple[str, FilterField], ...] = (
    ("బ్రాండ్", "brand"), ("సైజ్", "size"), ("సైజు", "size"), ("రంగు", "colour"), ("రంగ", "colour"),
    ("కలర్", "colour"), ("ఫ్యాబ్రిక్", "fabric"), ("మెటీరియల్", "fabric"), ("ధర", "budget"),
    ("బడ్జెట్", "budget"), ("రేటు", "budget"), ("రేట్", "budget"),
)
_CLEAR_MARKERS = {
    "any", "anything", "edaina", "edhaina", "yedaina", "emaina", "aina", "ayina", "ayna", "ainaa",
    "parledu", "paravaledu", "parvaledu", "paravaaledu", "matter", "matters", "doesnt", "remove",
    "without", "ignore", "forget", "skip", "care", "whatever", "irrespective", "regardless",
    "ఏదైనా", "ఏ", "అయినా", "పర్లేదు", "పరవాలేదు", "తీసేయండి", "తీసేయి", "ఏమైనా",
}
_CLEAR_FILLER = _BASE_FILLER | {
    "is", "ok", "okay", "fine", "sare", "also", "too", "show", "chupinchu", "chupinchandi",
    "chupandi", "me", "of", "the", "a", "preference", "it", "choodandi", "chudandi", "lo", "and",
    "i", "dont", "no", "kadu", "kaadu", "ledu", "will", "do", "works", "work", "filter", "ye",
    "e", "chalu", "about", "anything", "just", "then", "for", "ఉన్నా", "చూపించండి", "సరే", "లేదు",
}


def _field_of(token: str) -> FilterField | None:
    if token in _FIELD_WORDS:
        return _FIELD_WORDS[token]
    for prefix, field in _FIELD_PREFIX:
        if token.startswith(prefix):
            return field
    return None


def explicit_clears(text: str | None) -> set[FilterField]:
    """Fields the customer says no longer matter: "any brand", "edaina brand", "size edaina
    parledu", "ఏ బ్రాండ్ అయినా", "no budget". A marker must be within 3 words of the field."""
    toks = _tokens(text)
    out: set[FilterField] = set()
    for i, t in enumerate(toks):
        field = _field_of(t)
        if field is None:
            continue
        # Look up to 3 words either side, but never past another field word ("any brand, budget 200").
        window: list[str] = []
        for j in range(i - 1, max(-1, i - 4), -1):
            if _field_of(toks[j]):
                break
            window.append(toks[j])
        for j in range(i + 1, min(len(toks), i + 4)):
            if _field_of(toks[j]):
                break
            window.append(toks[j])
        if any(w in _CLEAR_MARKERS or w.startswith("అయినా") or w.startswith("ఏదైనా") for w in window):
            out.add(field)
        elif field == "budget" and i > 0 and toks[i - 1] == "no":
            out.add(field)  # "no budget" / "no price limit"
    return out


def _only_clears(text: str | None) -> set[FilterField]:
    """explicit_clears(), but only when the message says nothing else."""
    fields = explicit_clears(text)
    if not fields:
        return set()
    toks = _tokens(text)

    def core(t: str) -> bool:
        return _field_of(t) is not None or t in _CLEAR_MARKERS or t.startswith("అయినా") or t.startswith("ఏదైనా")

    return fields if _only(toks, core, _CLEAR_FILLER) else set()


# ---------------------------------------------------------------- detail topic (fallback only)

_TOPIC_RULES: tuple[tuple[DetailTopic, set[str], tuple[str, ...]], ...] = (
    ("measurements", {"measurement", "measurements", "length", "chest", "width", "waist", "kolathalu",
                      "kolatalu", "dimensions", "inches", "inch"}, ("కొలత", "పొడవు")),
    ("photo", {"photo", "photos", "pic", "pics", "picture", "pictures", "image", "images", "foto",
               "fotos", "snap"}, ("ఫోటో", "ఫొటో", "పిక్")),
    ("price", {"price", "rate", "cost", "dhara", "dhar", "entha", "enta", "enthaa", "rs", "rupees",
               "mrp", "prize"}, ("ధర", "ఎంత", "రేటు", "రేట్", "రూపాయ")),
    ("fabric", {"fabric", "material", "cloth", "batta", "fabrik", "quality"}, ("బట్ట", "మెటీరియల్", "ఫ్యాబ్రిక్", "క్లాత్")),
    ("sizes", {"size", "sizes", "saiz", "fit", "fitting"}, ("సైజ్", "సైజు")),
    ("colours", {"colour", "color", "colours", "colors", "rangu", "rangulu", "ranglu", "shades",
                 "shade"}, ("రంగు", "రంగులు", "కలర్")),
    ("availability", {"available", "availability", "stock", "unda", "undha", "undaa", "instock"},
     ("ఉందా", "స్టాక్", "దొరుకు")),
    ("general", {"details", "detail", "info", "information", "vivaralu", "about", "more"}, ("వివరాలు", "వివరం")),
)


def detail_topic_hint(text: str | None) -> DetailTopic | None:
    """A rough topic for the model-failure fallback. Not used to pick an action on its own."""
    toks = _tokens(text)
    if "how" in toks and "much" in toks:
        return "price"
    for topic, words, prefixes in _TOPIC_RULES:
        if any(t in words or _starts(t, prefixes) for t in toks):
            return topic
    return None


# ---------------------------------------------------------------- quoted replies

QuoteKind = Literal["none", "single", "multi", "unknown"]


def _title_list(value: str | Iterable[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return [v for v in value if v]


_CAPTION = re.compile(
    r"^(?P<title>.*?)\s*(?:\((?P<colour>[^()]{1,40})\))?\s*"
    r"(?:(?:₹|\brs\.?|\binr\b)\s*(?P<amount>\d[\d,]*(?:\.\d+)?)(?:\s*/-)?)?\s*$",
    re.IGNORECASE,
)


def caption_parts(quoted_text: str | None) -> tuple[str, str | None, float | None]:
    """A product photo caption split into (title, colour, amount):
    "Printed Men Trunk (blue) ₹86" -> ("Printed Men Trunk", "blue", 86.0);
    "Solid Men Trunk ₹80" -> ("Solid Men Trunk", None, 80.0). A leading "[Photo]" and any lines
    after the first are ignored. Text that is not caption-shaped comes back whole as the title."""
    q = (quoted_text or "").strip()
    if q.lower().startswith("[photo]"):
        q = q[len("[photo]"):].strip()
    lines = [line.strip() for line in q.splitlines() if line.strip()]
    first = lines[0] if lines else ""
    m = _CAPTION.match(first)
    if not m or not m.group("title").strip():
        return first, None, None
    amount = None
    if m.group("amount"):
        try:
            amount = float(m.group("amount").replace(",", ""))
        except ValueError:
            amount = None
    colour = (m.group("colour") or "").strip() or None
    return m.group("title").strip(" -·,"), colour, amount


def is_caption(quoted_text: str | None) -> bool:
    """Looks like one of our product photo captions: a title followed by a ₹ amount, or a
    "[Photo]" quote."""
    q = (quoted_text or "").strip()
    if q.lower().startswith("[photo]"):
        return True
    _title, _colour, amount = caption_parts(q)
    return amount is not None


def _title_match(title: str, wanted: set[str], prefix: str | None) -> bool:
    n = norm(title)
    if not n:
        return False
    if n in wanted:
        return True
    return bool(prefix) and len(prefix) >= 6 and n.startswith(prefix)  # a "…"-shortened caption


def resolve_quote(
    state: DialogueState,
    reply_to_id: str | None,
    quoted_text: str | None,
    titles: Mapping[int, str | Iterable[str]] | None = None,
    *,
    prices: Mapping[int, float | None] | None = None,
    colours: Mapping[int, Iterable[str]] | None = None,
    extra_ids: Iterable[int] = (),
) -> tuple[QuoteKind, list[int]]:
    """Which of *this chat's* shown products a quoted reply points at.

    1. reply_to_id found in state.refs -> that message's product ids (single/multi).
    2. else quoted text (leading "[Photo]" removed; whole text, its first line, or the caption
       title with a trailing "(colour)" and "₹amount" removed) equals a title of a product in
       last_results/refs -> single (several equal titles -> multi). `titles` maps product id ->
       title or titles (English and Telugu); without it, step 2 is skipped. When nothing in this
       chat matches, the caller's `extra_ids` (the chat's catalogue shortlist) are tried.
       Several products with the caption's title are narrowed by the ₹ amount (`prices`) and
       then the colour (`colours`: id -> colour keys/names).
    3. reply_to_id present but unmatched -> ("unknown", []). Other chats are never searched.
    Otherwise ("none", []).
    """
    if reply_to_id:
        for ref in reversed(state.refs):
            if ref.m == reply_to_id:
                ids = list(dict.fromkeys(ref.p))
                if len(ids) == 1:
                    return "single", ids
                if ids:
                    return "multi", ids
                break
    if quoted_text and titles:
        q = quoted_text.strip()
        if q.lower().startswith("[photo]"):
            q = q[len("[photo]"):].strip()
        lines = [line for line in q.splitlines() if line.strip()]
        wanted = {norm(q)} | ({norm(lines[0])} if lines else set())
        title, colour, amount = caption_parts(q)
        prefix = None
        if title:
            if title.endswith(("…", "...")):
                prefix = norm(title.rstrip(".…"))
            else:
                wanted.add(norm(title))
                if colour:
                    wanted.add(norm(f"{title} {colour}"))  # "Shirt (slim fit) ₹500": the parens are the name
        wanted.discard("")
        allowed: list[int] = list(state.last_results)
        for ref in state.refs:
            allowed.extend(ref.p)
        hits: list[int] = []
        for pool in (allowed, list(extra_ids)):
            hits = [
                pid for pid in dict.fromkeys(pool)
                if any(_title_match(t, wanted, prefix) for t in _title_list(titles.get(pid)))
            ]
            if hits:
                break
        if len(hits) > 1 and amount is not None and prices:
            by_price = [pid for pid in hits if prices.get(pid) is not None and float(prices[pid]) == amount]
            hits = by_price or hits
        if len(hits) > 1 and colour and colours:
            c = norm(colour)
            by_colour = [pid for pid in hits if any(norm(x) == c for x in colours.get(pid) or ())]
            hits = by_colour or hits
        if len(hits) == 1:
            return "single", hits
        if hits:
            return "multi", hits
    if reply_to_id:
        return "unknown", []
    return "none", []


# ---------------------------------------------------------------- acknowledgements

_ACK_WORDS = {
    "ok", "okay", "okey", "okk", "k", "kk", "haa", "ha", "haan", "han", "hmm", "hm", "sare", "sari",
    "sarey", "alright", "fine", "sorry", "sry", "achha", "acha", "oh", "ohh", "accha",
    "ఓకే", "సరే", "హా", "హాం", "సారీ", "అలాగే",
}
_ACK_EMOJI = "👍👌🙂😊✅🙏 ️"


def is_acknowledgement(text: str | None) -> bool:
    """A bare "ok"/"haa"/"sare"/"hmm"/"👍"/"సరే"/"sorry": acknowledges, asks nothing.
    (With a pending owner offer or relax question the dialogue still reads it as yes.)"""
    raw = (text or "").strip()
    if raw and all(ch in _ACK_EMOJI for ch in raw) and any(ch in "👍👌🙂😊✅" for ch in raw):
        return True
    toks = _tokens(text)
    return _only(toks, lambda t: t in _ACK_WORDS, _BASE_FILLER | {"andi", "ji"})


# ---------------------------------------------------------------- purchase intent

_BUY_WORDS = {
    "teesukuntanu", "teesukunta", "tisukuntanu", "tisukunta", "theesukuntanu", "theesukunta",
    "thesukuntanu", "tesukuntanu", "teeskuntanu", "teeskunta", "tiskunta", "kontanu", "konta",
    "konukuntanu", "book", "booking", "order", "confirm", "confirmed", "buy", "purchase", "final",
    "fix", "pack", "parcel", "తీసుకుంటాను", "తీసుకుంటా", "కొంటాను", "బుక్", "ఆర్డర్", "కన్ఫర్మ్",
}
_BUY_THIS = {"idi", "idhi", "adi", "adhi", "this", "that", "it", "dheeni", "deeni", "ఇది", "అది", "దీన్ని", "దాన్ని"}
_BUY_ALSO = {"kuda", "kooda", "kudaa", "also", "too", "కూడా"}
_BUY_ANOTHER = {"inkoti", "inkokati", "inkokkati", "inkokkati", "inkoka", "another", "ఇంకోటి", "ఇంకొకటి", "ఇంకొక్కటి"}
_BUY_WANT = {"kavali", "kaavali", "kavalandi", "want", "take", "need", "కావాలి", "తీసుకుంటాను"}
_BUY_FILLER = _BASE_FILLER | {
    "naaku", "naku", "nenu", "i", "ill", "will", "me", "my", "for", "cheyyandi", "cheyandi", "chey",
    "cheyi", "cheyyi", "chesukuntanu", "cheyandii", "now", "ippude", "one", "piece", "same", "it",
    "this", "do", "can", "you", "please", "the", "item", "ok", "okay", "sare", "lets", "let", "us",
    "go", "with", "ahead", "నాకు", "నేను", "చేయండి", "చెయ్యండి", "సరే", "ఇదే", "అదే", "idhe", "ade",
}


def is_purchase_intent(text: str | None) -> bool:
    """Whole-message "I'll take it": "teesukuntanu", "idi kavali", "naaku idi kavali", "I'll take
    it", "book cheyyandi", "order", "confirm", "తీసుకుంటాను", "ఇది కావాలి"."""
    toks = _tokens(text)
    if not toks:
        return False
    if any(t in _NO_WORDS for t in toks):
        return False
    if _only(toks, lambda t: t in _BUY_WORDS, _BUY_FILLER | _BUY_THIS | _BUY_WANT):
        return True
    has_this = any(t in _BUY_THIS or t in {"idhe", "ade", "ఇదే", "అదే"} for t in toks)
    has_want = any(t in _BUY_WANT for t in toks)
    if has_this and has_want and _only(toks, lambda t: t in _BUY_WANT, _BUY_FILLER | _BUY_THIS):
        return True
    # A further item: "idhi kuda kavali", "this also", "inkoti kavali", "ఇది కూడా కావాలి".
    has_also = any(t in _BUY_ALSO for t in toks)
    has_another = any(t in _BUY_ANOTHER for t in toks)
    if (has_this and has_also) or (has_another and has_want):
        return _only(toks, lambda t: t in _BUY_ALSO | _BUY_ANOTHER | _BUY_WANT,
                     _BUY_FILLER | _BUY_THIS | _BUY_WANT | _BUY_ALSO | _BUY_ANOTHER)
    return False


# ---------------------------------------------------------------- browse ("what do you have?")

_SHOW_WORDS = {
    "chupinchu", "chupinchandi", "choopinchu", "choopinchandi", "chupandi", "chupistara", "chupinchara",
    "chupi", "chupu", "show", "చూపించు", "చూపించండి", "చూపండి", "చూపిస్తారా",
}
_HAVE_WORDS = {"undi", "unnai", "unnayi", "unnay", "unnaye", "have", "got", "ఉన్నాయి", "ఉంది"}
_WHAT_WORDS = {"em", "emi", "emiti", "enti", "what", "ఏం", "ఏమి", "ఏమేమి", "ఏమేం"}
_WHAT_HAVE = {"emunnai", "emunnayi", "emunnay", "emundi", "ఏమున్నాయి", "ఏమేమున్నాయి", "ఏముంది"}
_MORE_WORDS = {"inka", "inkaa", "inkem", "more", "else", "other", "others", "vere", "next", "ఇంకా", "వేరే",
               "ఇంకేం", "ఇంకేమి"}
_ALL_WORDS = {"anni", "all", "everything", "items", "item", "dresses", "dress", "clothes", "stock",
              "collection", "options", "designs", "models", "అన్నీ", "అన్ని", "ఐటమ్స్"}
_BROWSE_FILLER = _BASE_FILLER | {
    "shop", "lo", "me", "you", "do", "the", "your", "in", "mee", "meeru", "daggara", "ikkada", "us",
    "available", "are", "there", "is", "a", "some", "ki", "ga", "kuda", "kooda", "can", "please",
    "షాప్", "లో", "మీ", "దగ్గర", "ఇక్కడ",
}


# Telugu-script spellings vary (and are often mistyped: "చుపించు", "ఉన్నయి"): match by stem.
_SHOW_PREFIX = ("చూపించ", "చుపించ", "చూపిం", "చుపిం", "చూపండి", "చూపు", "చుపు")
_HAVE_PREFIX = ("ఉన్నా", "ఉన్నయ", "ఉన్నై", "ఉంద", "ఉన్న")
_WHAT_HAVE_PREFIX = ("ఏమున్న", "ఏముంద", "ఏమేమున్న")
_BROWSE_EXTRA = {"everything", "evrything", "all", "products", "product", "batalu", "battalu", "బట్టలు", "దుస్తులు", "తెచ్చారు", "kottavi", "new", "kotha", "kottha", "latest", "arrivals",
                 "variety", "varieties", "range", "catalogue", "catalog", "we", "can", "see", "i", "let",
                 "please", "list", "full", "entire"}
_CLEAR_BROWSE = {"anni", "all", "everything", "evrything", "other", "others", "vere", "else", "అన్నీ", "అన్ని",
                 "వేరే", "batalu", "battalu", "బట్టలు", "దుస్తులు", "clothes", "dresses", "items",
                 "products", "full", "entire", "collection", "stock", "range", "variety"}


def _is_show(t: str) -> bool:
    return t in _SHOW_WORDS or _starts(t, _SHOW_PREFIX)


def _is_have(t: str) -> bool:
    return t in _HAVE_WORDS or _starts(t, _HAVE_PREFIX)


def _is_what_have(t: str) -> bool:
    return t in _WHAT_HAVE or _starts(t, _WHAT_HAVE_PREFIX)


def _browse_word(t: str) -> bool:
    return (
        t in _SHOW_WORDS or t in _HAVE_WORDS or t in _WHAT_WORDS or t in _WHAT_HAVE or t in _MORE_WORDS
        or t in _ALL_WORDS or t in _BROWSE_EXTRA or t in _BROWSE_FILLER
        or _is_show(t) or _is_have(t) or _is_what_have(t)
    )


def browse_request(text: str | None, allow: Iterable[str] = ()) -> Literal["all", "more"] | None:
    """A whole-message "show me what you have": "chupinchu", "anni chupinchu", "em undi",
    "shop lo em unnai", "what do you have", "what all do you have", "show everything",
    "ఏమేమి ఉన్నాయి", "అన్నీ చూపించు", "ఇంకా ఏం ఉన్నయి అన్ని చుపించు". "more" when it asks for
    more ("inka em unnai", "show more", "ఇంకా ఏమున్నాయి"). `allow`: extra tokens accepted
    (e.g. a brand name the dialogue checks against the catalogue)."""
    toks = _tokens(text)
    if not toks:
        return None
    extra = {norm(a) for a in allow}
    if not all(_browse_word(t) or t in extra for t in toks):
        return None
    shows = any(_is_show(t) or _is_what_have(t) for t in toks)
    asks = any(_is_have(t) for t in toks) and any(t in _WHAT_WORDS or t in _MORE_WORDS or t in _ALL_WORDS
                                                  or t in _CLEAR_BROWSE for t in toks)
    if not (shows or asks):
        return None
    return "more" if any(t in _MORE_WORDS for t in toks) else "all"


def browse_clears(text: str | None) -> bool:
    """A browse that asks for everything / other things ("anni", "what all", "vere batalu"):
    the current filters are dropped. A plain "inka em unnai" keeps them (next page)."""
    return any(t in _CLEAR_BROWSE for t in _tokens(text))


def browse_unknown_tokens(text: str | None) -> list[str]:
    """Tokens a browse request does not know (a possible brand: "show me all Adidas products")."""
    return [t for t in _tokens(text) if not _browse_word(t)]


# ---------------------------------------------------------------- sizes, colours, numbers

_SIZE_WORDS = {
    "xxs": "XXS", "xs": "XS", "s": "S", "m": "M", "l": "L", "xl": "XL", "xxl": "2XL", "2xl": "2XL",
    "xxxl": "3XL", "3xl": "3XL", "4xl": "4XL", "5xl": "5XL", "small": "S", "medium": "M", "large": "L",
    "smal": "S", "medum": "M", "larg": "L",
}


def size_in(text: str | None) -> str | None:
    """A clothing size named in the message ("M size unda", "XL?", "size 32"), normalised."""
    toks = _tokens(text)
    for i, t in enumerate(toks):
        if t in _SIZE_WORDS:
            # a lone "s"/"m"/"l" counts only next to the word size or as the whole message
            if t in {"s", "m", "l"} and len(toks) > 1:
                near = toks[max(0, i - 1): i + 2]
                after_in = i > 0 and toks[i - 1] in {"in", "lo"} and i == len(toks) - 1
                if not any(_field_of(w) == "size" for w in near) and len(toks) > 3 and not after_in:
                    continue
            return _SIZE_WORDS[t]
        if t.isdigit() and 22 <= int(t) <= 48 and any(_field_of(w) == "size" for w in toks[max(0, i - 1): i + 2]):
            return t
    return None


def colour_in(text: str | None) -> str | None:
    """A palette colour named in the message ("black undaa", "నలుపు?"), as its palette key."""
    from app.palette import COLOUR_INFO  # local import keeps rules import-light

    toks = _tokens(text)
    for key, info in COLOUR_INFO.items():
        if key == "untagged":
            continue
        names = {norm(key), norm(info[0]), norm(info[1])}
        names.discard("")
        joined = " ".join(toks)
        for name in names:
            if " " in name:
                if f" {name} " in f" {joined} ":
                    return key
            elif name in toks:
                return key
    return None


def budget_in(text: str | None) -> bool:
    """A price-like number (50 or more), e.g. "300 lopu", "under 800"."""
    return any(t.isdigit() and int(t) >= 50 for t in _tokens(text) if len(t) <= 7)


_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10, "okati": 1, "okkati": 1,
    "okkate": 1, "rendu": 2, "moodu": 3, "mudu": 3, "naalugu": 4, "nalugu": 4, "aidu": 5, "aaru": 6,
    "padi": 10, "ఒకటి": 1, "ఒక్కటి": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "ఆరు": 6, "పది": 10,
}
_NUMBER_FILLER = _BASE_FILLER | {"pieces", "piece", "pcs", "pc", "only", "matrame", "chalu", "కావాలి",
                                 "kavali", "పీసులు", "పీస్", "మాత్రమే", "inches", "inch", "size"}


def number_answer(text: str | None) -> int | None:
    """A message that is just a count/measurement ("1", "ఒకటి", "20 pieces", "38")."""
    toks = _tokens(text)
    nums: list[int] = []
    for t in toks:
        if t.isdigit() and len(t) <= 5:
            try:
                nums.append(int(t))
            except ValueError:
                return None
        elif t in _NUMBER_WORDS:
            nums.append(_NUMBER_WORDS[t])
        elif t not in _NUMBER_FILLER:
            return None
    return nums[0] if len(nums) == 1 else None


# ---------------------------------------------------------------- fast path

def _clear_patch(fields: Iterable[str]) -> FilterPatch:
    patch = FilterPatch()
    for f in fields:
        setattr(patch, f, NumberPatch(op="clear") if f == "budget" else TextPatch(op="clear"))
    return patch


def rule_action(inp: DialogueInput) -> TurnAction | None:
    """A TurnAction for whole-message fast paths, or None to ask the model."""
    text = inp.text or ""
    stage = inp.stage
    state = inp.state

    if _bare_media(text):
        return TurnAction(action="unsupported_media")

    if stage == "language":
        lang = parse_language(text, stage)
        if lang:
            return TurnAction(action="language_choice", language=lang)

    if stage == "choice":
        choice = parse_choice(text, stage)
        if choice == "assistant":
            return TurnAction(action="assistant_choice")
        if choice == "owner":
            return TurnAction(action="owner_choice")

    if is_owner_request(text):
        return TurnAction(action="owner_choice")

    lang = parse_language(text, stage)
    if lang:
        return TurnAction(action="language_choice", language=lang)

    kind = greeting_or_thanks(text)
    if kind:
        return TurnAction(action=kind)

    if stage != "assistant":
        return None

    pending = state.pending
    if pending and pending.kind == "owner_offer" and is_affirmative(text):
        return TurnAction(action="owner_choice")

    if pending and pending.kind == "relax":
        clears = _only_clears(text)
        if not clears and pending.field and is_affirmative(text):
            clears = {pending.field}
        if clears:
            return TurnAction(action="refine", filters=_clear_patch(clears))
    else:
        clears = _only_clears(text)
        if clears:
            return TurnAction(action="refine", filters=_clear_patch(clears))

    position = parse_position(text)
    if position is not None:
        quote, ids = resolve_quote(state, inp.reply_to_id, None)
        if quote == "multi":
            if position <= len(ids):
                return TurnAction(action="select", reference=Reference(kind="product_id", product_id=ids[position - 1]))
            return TurnAction(action="clarify", clarify_reason="ambiguous_reference")
        if quote != "none":
            return None  # single/unknown quote plus a number: let the dialogue/model decide
        options = pending.options if pending and pending.kind == "reference" and pending.options else []
        if state.last_results or options:
            if position > 3:
                return TurnAction(action="clarify", clarify_reason="ambiguous_reference")
            return TurnAction(action="select", reference=Reference(kind="position", position=position))
    if is_acknowledgement(text):
        # A bare "ok"/"haa"/"sorry" with no question pending: acknowledge (rendered as "ack").
        return TurnAction(action="thanks")
    return None


# ---------------------------------------------------------------- order intent with details

_ORDER_VERB_PREFIX = (
    "teesukunt", "tisukunt", "theesukunt", "thesukunt", "tesukunt", "teeskunt", "tiskunt", "teeskont",
    "konta", "kontanu", "konukunt", "konali", "konalani", "konukovali",
    "తీసుకుంట", "తీసుకోవాలి", "తీసుకుంటా", "కొంటా", "కొనాలి", "కొనుక్కుంట", "కొనుక్కోవాలి",
    "ఆర్డర్", "బుక్",
)
_ORDER_PHRASES = re.compile(
    r"\b(i ?ll take|i will take|i ?d like to (buy|order|take)|i want to (buy|order|purchase)|"
    r"want to (buy|order|purchase)|wanna (buy|order)|place (the |my |an )?order|confirm (the |my )?order|"
    r"book (it|this|that|the)|i ?ll buy|i will buy|let me buy|"
    r"how (do|can|should) i pay|how to pay|where do i pay|"
    r"order (chey\w*|pett\w*|ivv\w*|kavali|place)|book (chey\w*)|buy (it|this|that|chey\w*))\b",
    re.IGNORECASE,
)
_ORDER_BLOCK = {"where", "status", "track", "tracking", "cancel", "cancelled", "return", "refund", "exchange",
                "ekkada", "vachindha", "vachinda", "reached", "delivered", "received", "yet", "ఎక్కడ", "క్యాన్సిల్"}


def order_intent(text: str | None) -> bool:
    """An order with or without item details: "teal M teesukuntanu", "raincoat teesukuntanu",
    "రెయిన్ కోట్ కొంటాను", "ఆర్డర్ చేయాలి", "I'll take the blue hoodie in XL", "place the order",
    "confirm my order", "how do I pay", "kontanu", "order cheyyali". Not a negation ("vaddu",
    "don't") and not an order-status/return question."""
    if order_status_question(text):
        return False
    if is_purchase_intent(text):
        return True
    toks = _tokens(text)
    if not toks or any(t in _NO_WORDS for t in toks) or any(t in _ORDER_BLOCK for t in toks):
        return False
    if any(_starts(t, _ORDER_VERB_PREFIX) for t in toks):
        return True
    return bool(_ORDER_PHRASES.search(norm(text)))


# ---------------------------------------------------------------- bargaining

_BARGAIN = re.compile(
    r"\b(discount\w*|disc|offer\w*|bargain|negotiable|best price|last price|final price|lowest price|"
    r"kam karo|kam|thaggin\w*|taggin\w*|thaggist\w*|taggist\w*|tagginch\w*|thagginch\w*|"
    r"(takkuva|thakkuva|takuva) (chey\w*|ivv\w*|ki ivv\w*|cheyyara|chestara|pettandi)|"
    r"can you do \d+|(rate|price|dhara) (tagg\w*|thagg\w*|takkuva chey\w*))\b"
    r"|డిస్కౌంట్|తగ్గించ|తగ్గిస్త|తగ్గించండి|ఆఫర్|తక్కువ చేయ|తక్కువకి ఇవ్వ",
    re.IGNORECASE,
)


def bargain_request(text: str | None) -> bool:
    """"takkuva cheyandi", "discount", "rate taggincha", "తగ్గించండి", "any discount on this"."""
    return bool(_BARGAIN.search(norm(text) if not _is_telugu(text or "") else (text or "")))


# ---------------------------------------------------------------- restock

_RESTOCK = re.compile(
    r"\b(eppudu vast\w*|eppudu vachh?\w*|eppudu ost\w*|eppudostay\w*|when will (it|they|this|that) "
    r"(be back|come|arrive|be available|be in stock)|when (is|are) (it|they)? ?(coming|back)|"
    r"back in stock|restock\w*|notify|inform me|let me know when|new stock|stock eppudu|eppudu stock)\b"
    r"|ఎప్పుడు వస్త|ఎప్పుడు వచ్చ|స్టాక్ ఎప్పుడు",
    re.IGNORECASE,
)


def restock_request(text: str | None) -> bool:
    """"jeans eppudu vastayi", "when will it be back", "notify me", "స్టాక్ ఎప్పుడు వస్తుంది"."""
    return bool(_RESTOCK.search(text or ""))


# ---------------------------------------------------------------- fit complaints

_TOO_SMALL = {"chinnadi", "chinnadhi", "chinna", "tight", "tite", "small", "smaller", "short", "pottiga",
              "chinnaga", "చిన్నది", "చిన్నగా", "టైట్", "పొట్టిగా"}
_TOO_BIG = {"peddadi", "peddadhi", "pedda", "loose", "lose", "big", "bigger", "large", "long", "peddaga",
            "వదులు", "పెద్దది", "పెద్దగా", "లూజ్"}
_FIT_MARK = {"naku", "naaku", "too", "is", "very", "chala", "konchem", "avtundi", "avuthundi", "ayindi",
             "undi", "for", "me", "నాకు", "చాలా", "అవుతుంది", "ఉంది", "కొంచెం", "fits", "fit"}


def fit_complaint(text: str | None) -> tuple[Literal["small", "big"], str] | None:
    """"S size naku chinnadi" (S is too small) -> ("small", "S"); "XL loose" -> ("big", "XL").
    The size must be named apart from the fit word ("small"/"large" alone are sizes)."""
    toks = _tokens(text)
    if not toks or len(toks) > 10:
        return None
    size = None
    for i, t in enumerate(toks):
        if t in {"small", "large"}:
            continue  # fit words here, not the size
        if t in _SIZE_WORDS and (t not in {"s", "m", "l"} or i + 1 < len(toks) and _field_of(toks[i + 1]) == "size"
                                 or i == 0):
            size = _SIZE_WORDS[t]
            break
        if t.isdigit() and 22 <= int(t) <= 48:
            size = t
            break
    if size is None:
        return None
    small = any(t in _TOO_SMALL for t in toks)
    big = any(t in _TOO_BIG for t in toks)
    if small == big:
        return None
    if not any(t in _FIT_MARK for t in toks) and len(toks) > 3:
        return None
    return ("small" if small else "big"), size


# ---------------------------------------------------------------- language switch with a question

def split_language(text: str | None) -> tuple[Language, str] | None:
    """"ippudu English lo cheppu, any discount on this?" -> ("en", "any discount on this?").
    The language part is a whole clause (separated by , . ! ? ;) that parse_language accepts."""
    raw = text or ""
    parts = [p for p in re.split(r"[,.!?;\n]+", raw) if p.strip()]
    if len(parts) < 2:
        return None
    for i, part in enumerate(parts):
        words = [w for w in _tokens(part) if w not in {"ippudu", "ika", "inka", "now", "from", "ఇప్పుడు", "ఇక"}]
        lang = parse_language(" ".join(words), "assistant") if words else None
        if lang:
            rest = " ".join(p.strip() for j, p in enumerate(parts) if j != i).strip()
            if norm(rest):
                return lang, rest
    return None


# ---------------------------------------------------------------- comparisons over shown results

_CHEAPEST_Q = re.compile(
    r"\b(which|what|edi|yedi|edhi|evi|yevi)\b.*\b(cheap\w*|lowest|least|takkuva|thakkuva|low price)\b"
    r"|\b(cheapest|lowest price)\b|ఏది.*తక్కువ|తక్కువ.*ఏది|ఏది తక్కువ",
    re.IGNORECASE,
)
_BOTH = re.compile(r"\b(both|rendu|rendoo|rentini|rendintini|2 items)\b|రెండు|రెంటి", re.IGNORECASE)
_BOTH_VERB = re.compile(r"\b(compare|show|chupinch\w*|chupi\w*|details|price|send|difference)\b|చూపి|తేడా",
                        re.IGNORECASE)


def cheapest_question(text: str | None) -> bool:
    """"which is cheapest", "which one is cheaper", "ఏది తక్కువ", "edi takkuva"."""
    return bool(_CHEAPEST_Q.search(text or "")) and len(_tokens(text)) <= 10


def both_request(text: str | None) -> bool:
    """"compare both", "show me both", "rendu chupinchu"."""
    return bool(_BOTH.search(text or "")) and bool(_BOTH_VERB.search(text or "")) and len(_tokens(text)) <= 8


# ---------------------------------------------------------------- photo yes

_PHOTO_YES = {"chupinchu", "chupinchandi", "choopinchu", "chupandi", "pampu", "pampandi", "pampinchu", "send",
              "show", "kavali", "kaavali", "want", "need", "photo", "pic", "photos", "pls", "please",
              "పంపండి", "పంపు", "చూపించండి", "చూపించు", "కావాలి", "ఫోటో"}


def photo_yes(text: str | None) -> bool:
    """A yes to "photo kavala?": "haa", "yes", "ok", "chupinchu", "pampu", "పంపండి", "send"."""
    if is_affirmative(text) or is_acknowledgement(text):
        return True
    toks = _tokens(text)
    if any(t in _NO_WORDS for t in toks):
        return False
    return _only(toks, lambda t: t in _PHOTO_YES or t in _YES_WORDS or _is_show(t), _YES_FILLER | {"me", "it"})


# ---------------------------------------------------------------- shop questions

_SUNDAY = re.compile(
    r"\b(sunday|sundays|aadivaram|adivaram|aadivaaram|holiday|holidays|selavu|festival|pandaga)\b|ఆదివారం|సెలవు|పండగ",
    re.IGNORECASE,
)


def sunday_question(text: str | None) -> bool:
    return bool(_SUNDAY.search(text or ""))


# ---------------------------------------------------------------- follow-ups (orders, quantity, resume)

_ORDER_WORD = re.compile(r"\b(order|orders|ordr|odar|aarder)\b|ఆర్డర్", re.IGNORECASE)
_STATUS_WORD = re.compile(
    r"\b(status|staus|emaindi|emaindhi|emayindi|emaynadi|emaiyindi|enti|entii|ekkada|where|track\w*|update|"
    r"ayyinda|ayinda|aindha|ayyindha|ayindha|confirm ayy\w*|confirm aind\w*|vachinda|vachindha|reached|"
    r"delivered|confirmed|placed)\b|ఏమైంది|స్టేటస్|ఎక్కడ|అయ్యిందా|అయిందా|కన్ఫర్మ్ అయ",
    re.IGNORECASE,
)
_MY_ORDERS = re.compile(r"\b(my|naa|na|maa|ma)\s+(order|orders)\b|నా ఆర్డర్|మా ఆర్డర్", re.IGNORECASE)


def order_status_question(text: str | None) -> bool:
    """"order status", "naa order emaindi", "na order enti", "order confirm ayyinda",
    "ఆర్డర్ స్టేటస్", "నా ఆర్డర్ ఏమైంది", "where is my order", "my orders". Not a new order
    ("order cheyyandi", "confirm my order")."""
    raw = text or ""
    if not _ORDER_WORD.search(raw) or len(_tokens(raw)) > 10:
        return False
    low = norm(raw)
    if re.search(r"\bconfirm (the |my )?order\b", low) and not _STATUS_WORD.search(low.replace("confirm", "")):
        return False
    if _STATUS_WORD.search(low):
        return True
    toks = _tokens(raw)
    # "my orders" / "naa orders?" on its own.
    return bool(_MY_ORDERS.search(low)) and len(toks) <= 3


_QTY_UNIT = re.compile(
    r"(?:\b(?:x|qty|quantity)\s*(\d{1,3})\b)|(?:\b(\d{1,3})\s*(?:x|pcs?|pieces?|nos|numbers|items|"
    r"sets?|jatalu|jathalu|qty|quantity)\b)|(?:(\d{1,3})\s*(?:పీసులు|పీస్|జతలు))",
    re.IGNORECASE,
)
_QTY_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "okati": 1, "okkati": 1, "okkate": 1, "rendu": 2, "moodu": 3, "mudu": 3, "naalugu": 4, "nalugu": 4,
    "aidu": 5, "ayidu": 5, "aaru": 6, "edu": 7, "enimidi": 8, "tommidi": 9, "padi": 10,
    "ఒకటి": 1, "ఒక్కటి": 1, "రెండు": 2, "మూడు": 3, "నాలుగు": 4, "ఐదు": 5, "ఆరు": 6, "ఏడు": 7,
    "ఎనిమిది": 8, "తొమ్మిది": 9, "పది": 10,
}
_QTY_FILLER = _BASE_FILLER | {"pieces", "piece", "pcs", "pc", "only", "matrame", "chalu", "kavali", "kaavali",
                              "kavalandi", "want", "need", "nos", "of", "them", "it", "this", "idi", "idhi",
                              "ivvandi", "ivvu", "pampandi", "set", "sets", "jatalu", "items", "item", "qty",
                              "quantity", "కావాలి", "పీసులు", "పీస్", "మాత్రమే", "చాలు", "జతలు", "x",
                              # "i want 10", "give me 10", "naku 10 kavali" (answer mode only)
                              "i", "we", "me", "give", "send", "just", "total", "naku", "naaku", "maaku",
                              "నాకు"}


def quantity_in(text: str | None, answer: bool = False) -> int | None:
    """How many pieces the message asks for: "x2", "2 pieces", "rendu", "రెండు", "three",
    "2 kavali". With `answer` (we just asked "Enni kavali?") a bare number also counts ("2", "10");
    otherwise a bare digit is not a quantity ("white 32 kavali": 32 is a size)."""
    raw = norm((text or "").replace("×", " x "))
    m = _QTY_UNIT.search(raw)
    if m:
        n = int(next(g for g in m.groups() if g))
        return n if 1 <= n <= 999 else None
    m = re.search(r"\b(\d{1,2}) (kavali|kaavali|kavalandi|want|need|కావాలి)\b", raw)
    if m and 1 <= int(m.group(1)) < 22:  # 22+ reads as a waist size ("32 kavali")
        return int(m.group(1))
    toks = raw.split()
    words = [_QTY_WORDS[t] for t in toks if t in _QTY_WORDS]
    if len(set(words)) == 1:
        return words[0]
    if answer:
        nums = [int(t) for t in toks if t.isdigit() and len(t) <= 3]
        if len(nums) == 1 and 1 <= nums[0] <= 999 and all(t.isdigit() or t in _QTY_FILLER for t in toks):
            return nums[0]
    return None


_RESUME_CONTINUE = {"1", "continue", "contiue", "contnue", "continu", "cont", "same", "old", "previous", "paatadi",
                    "patadi", "mundu", "kontinue", "కొనసాగించు", "కొనసాగించండి", "పాతది", "అదే"}
_RESUME_NEW = {"2", "new", "neww", "kotha", "kottha", "kothadi", "fresh", "restart", "again", "కొత్త", "కొత్తది",
               "different", "vere", "వేరే"}
_RESUME_FILLER = _BASE_FILLER | {"cheyyi", "cheyyandi", "cheyandi", "chey", "cheddam", "search", "start", "one",
                                 "lets", "let", "us", "do", "a", "the", "please", "ok", "okay", "where", "we",
                                 "left", "off", "it", "from", "chudandi", "choodandi", "చేయండి", "చెయ్యి"}


def resume_choice(text: str | None) -> str | None:
    """Answer to "1 — Continue, 2 — New": "continue" | "new" | None (something else)."""
    toks = _tokens(text)
    if not toks:
        return None
    if _only(toks, lambda t: t in _RESUME_NEW, _RESUME_FILLER | _RESUME_CONTINUE - {"1"}) and \
            any(t in _RESUME_NEW for t in toks):
        return "new"
    if _only(toks, lambda t: t in _RESUME_CONTINUE, _RESUME_FILLER):
        return "continue"
    if is_affirmative(text):
        return "continue"
    if is_negative(text):
        return "new"
    return None
