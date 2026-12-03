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

_TE_WORDS = {"telugu", "telgu", "thelugu", "telugulo", "teluguloo"}
_EN_WORDS = {"english", "inglish", "englis", "englishlo", "eng"}
_TG_WORDS = {"tenglish", "telglish", "tinglish", "teluglish", "tanglish", "tg"}
_SCRIPT_WORDS = {"letters", "letter", "lipi", "script", "roman", "alphabets", "mix", "mixed", "mixing"}
_TE_PREFIX = ("తెలుగు",)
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
    """A whole message asking for the owner/a human ("owner", "owner tho matladali", "ఓనర్‌తో
    మాట్లాడాలి", "talk to a human"). No digits: "2" is owner only in the choice stage."""
    toks = _tokens(text)
    if any(_assistant_token(t) for t in toks):
        return False
    return _only(toks, _owner_token, _CHOICE_FILLER)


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


def resolve_quote(
    state: DialogueState,
    reply_to_id: str | None,
    quoted_text: str | None,
    titles: Mapping[int, str | Iterable[str]] | None = None,
) -> tuple[QuoteKind, list[int]]:
    """Which of *this chat's* shown products a quoted reply points at.

    1. reply_to_id found in state.refs -> that message's product ids (single/multi).
    2. else quoted text (leading "[Photo]" removed; whole text or its first line) equals a title
       of a product in last_results/refs -> single (several equal titles -> multi).
       `titles` maps product id -> title or titles (English and Telugu); without it, step 2 is skipped.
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
        wanted.discard("")
        allowed: list[int] = list(state.last_results)
        for ref in state.refs:
            allowed.extend(ref.p)
        hits: list[int] = []
        for pid in dict.fromkeys(allowed):
            if any(norm(t) in wanted for t in _title_list(titles.get(pid))):
                hits.append(pid)
        if len(hits) == 1:
            return "single", hits
        if hits:
            return "multi", hits
    if reply_to_id:
        return "unknown", []
    return "none", []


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
    return None
