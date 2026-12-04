"""v3 reply fact checker: a drafted (LLM-written) reply is sent only if this passes.

Pure, deterministic and offline: no database or AI calls. Every claim the draft makes about
price, product, colour, size, fabric, stock count, shop details or promises must be backed by
this turn's facts; the script must match the customer's language; and the reply must be short
with at most one question. See docs/whatsapp-agent/v3-design.md (step 4).

Each problem is reported as "<code>: <detail>" where code is one of
price, product, colour, size, fabric, quantity, promise, shop, language, shape, id.
The checker is deliberately conservative (a rejected draft falls back to the safe template
reply), but tries to accept natural correct replies, including negations such as
"XL ledu" / "red is not available".
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.palette import COLOUR_INFO, UNTAGGED, normalize_size
from app.whatsapp_catalogue import CATEGORY_ALIASES
from app.whatsapp_replies import CATEGORY_TE, FABRIC_TE
from app.whatsapp_types import Language, ProductFacts

MAX_CHARS = 600
MAX_QUESTIONS = 1

TE_CHARS = "ఀ-౿"
_TE = re.compile(f"[{TE_CHARS}]")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_WORD_CHARS = f"A-Za-z0-9{TE_CHARS}"


@dataclass
class CheckResult:
    ok: bool
    problems: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- vocabularies

NEG_WORDS = frozenset(
    {
        "not", "no", "nope", "unavailable", "out", "sold", "dont", "don't", "doesnt", "doesn't",
        "isnt", "isn't", "arent", "aren't", "without", "none", "finished", "kaadu", "kadu",
        "ayipoyindi", "ayipoyayi", "aipoindi", "khali", "lekapoyina", "లేదు", "లేవు", "లేదండి",
        "లేవండి", "కాదు", "అయిపోయింది", "అయిపోయాయి", "నో",
    }
)
_NEG_PREFIXES = ("led", "lev", "లేద", "లేవ", "లేక")
POS_WORDS = frozenset(
    {
        "undi", "undhi", "unnayi", "unnai", "unnay", "unnayandi", "undandi", "available", "have",
        "has", "stock", "ready", "dorukutundi", "untundi", "untayi", "ఉంది", "ఉన్నాయి", "ఉందండి",
        "ఉన్నాయండి", "దొరుకుతుంది", "అందుబాటులో",
    }
)
# Words that end a clause for negation purposes ("XL ledu, kaani L undi").
_CLAUSE_BREAK_WORDS = frozenset({"but", "kaani", "kani", "కానీ", "కాని", "however", "ayithe", "అయితే"})
_SENTENCE_END = re.compile(r"[.!?？;\n।]")

# Common Tenglish / Telugu colour words beyond the palette names.
COLOUR_EXTRA: dict[str, str] = {
    "gray": "grey",
    "navy blue": "navy",
    "erra": "red", "erupu": "red", "errati": "red", "ఎర్ర": "red", "ఎర్రని": "red",
    "nalla": "black", "nalupu": "black", "nallati": "black", "నల్ల": "black", "నల్లని": "black",
    "tella": "white", "telupu": "white", "tellati": "white", "తెల్ల": "white", "తెల్లని": "white",
    "neeli": "blue", "neelam": "blue", "nili": "blue", "నీలి": "blue",
    "pacha": "green", "aakupacha": "green", "akupacha": "green", "pachha": "green", "పచ్చ": "green",
    "pasupu": "yellow", "gulabi": "pink", "narinja": "orange", "ooda": "purple", "goduma": "brown",
    "maroon colour": "maroon",
}

FABRIC_WORDS: dict[str, str] = {
    "cotton": "cotton", "polyester": "polyester", "poly": "polyester", "silk": "silk",
    "linen": "linen", "denim": "denim", "rayon": "rayon", "wool": "wool", "woolen": "wool",
    "woollen": "wool", "khadi": "khadi", "nylon": "nylon", "fleece": "fleece", "lycra": "lycra",
    "chiffon": "chiffon", "georgette": "georgette", "leather": "leather", "spandex": "spandex",
    "viscose": "viscose", "satin": "satin", "velvet": "velvet", "జీన్": "denim", "పత్తి": "cotton",
}
for _en, _te in FABRIC_TE.items():
    FABRIC_WORDS.setdefault(_te, "wool" if _en in ("wool", "woollen") else _en)
_FABRIC_FAMILY = {"woollen": "wool", "woolen": "wool", "poly": "polyester"}

# Aliases that are also ordinary words; never treated as a category mention.
_AMBIGUOUS_CATEGORY_WORDS = frozenset({"sari", "chira", "tee", "tees", "jersey", "jerseys", "pant", "pantu"})

TENGLISH_MARKERS = frozenset(
    {
        "andi", "undi", "unnayi", "unnai", "kavala", "kavali", "kavalante", "ledu", "levu",
        "cheppandi", "cheppu", "meeku", "meeru", "mee", "idi", "adi", "chala", "unda", "ivvandi",
        "chustara", "chudandi", "pampistha", "pampistanu", "pampandi", "ga", "lo", "ki", "ku",
        "enti", "entha", "avunu", "sare", "okka", "rangu", "matrame", "kuda", "kooda", "naa",
        "tho", "chestara", "cheyyandi", "emaina", "inka", "vere", "ante", "ayithe", "kosam",
        "kaani", "kani", "dhi", "di", "baagundi", "bagundi", "chupistanu", "cheptaru", "cheptanu",
        "garu", "nenu", "memu", "mana", "ivi", "avi", "ledhu", "undhi", "kavalaa",
    }
)

_PROMISES: list[tuple[re.Pattern[str], str, bool]] = [
    # (pattern, description, exempt when the sentence defers to the owner)
    (re.compile(r"\d+(?:\.\d+)?\s*(?:%|percent\b|per\s*cent\b|శాతం)", re.I), "discount percentage", False),
    (re.compile(r"(?<!feel )\bfree\b(?![\s-]*size)", re.I), "'free' offer", False),
    (re.compile(r"ఉచిత", re.I), "'free' offer", False),
    (
        re.compile(
            r"(deliver\w*|ship\w*|dispatch\w*|courier\w*|pamp\w*|delivery|డెలివరీ|పంప)\W+(?:\w+\W+){0,4}?"
            r"(today|tomorrow|tonight|repu|ivala|ivvala|eroju|ee\s+roju|ఈరోజు|ఈ\s*రోజు|రేపు|within\s+\d+)",
            re.I,
        ),
        "delivery time promise",
        False,
    ),
    (
        re.compile(
            r"(today|tomorrow|tonight|repu|ivala|ivvala|eroju|ఈరోజు|రేపు)\W+(?:\w+\W+){0,3}?"
            r"(deliver\w*|ship\w*|dispatch\w*|courier\w*|delivery|డెలివరీ|pampist\w*|పంపిస్త\w*)",
            re.I,
        ),
        "delivery time promise",
        False,
    ),
    (
        re.compile(
            r"\b(reserv\w*|booked|book\s+chesa\w*|kept\s+(?:it\s+)?(?:aside\s+)?for\s+you|keep\s+(?:it\s+)?for\s+you|"
            r"hold\s+(?:it\s+)?for\s+you|on\s+hold|pakkana\s+pett\w*|block\s+chesa\w*)|రిజర్వ్|బుక్\s*చేశా|పక్కన\s*పెట్ట|ఉంచాము|ఉంచాను",
            re.I,
        ),
        "reservation promise",
        True,
    ),
    (re.compile(r"\b(refund\w*|money\s+back|exchange\w*|replace\w*|return\s+policy)|రీఫండ్|ఎక్స్చేంజ్|మార్చుకో", re.I), "refund/exchange promise", True),
    (re.compile(r"\b(guarantee\w*|guaranty|warranty)|గ్యారంటీ|గ్యారెంటీ|హామీ", re.I), "guarantee", False),
]
_OWNER_DEFERRAL = re.compile(
    r"\b(owner|shop\s*keeper|confirm\w*|check\s+chesi|check\s+and|will\s+let\s+you\s+know|cheptaru|chepthar\w*)|"
    r"యజమాని|ఓనర్|నిర్ధారి|కన్ఫర్మ్|చెప్తారు|చెబుతారు",
    re.I,
)

_BUDGET_CONTEXT = re.compile(
    r"\b(under|below|within|budget|less\s+than|up\s*to|upto|max(?:imum)?|around|range|above|over|"
    r"lopu|lope|lopala|loపు|varaku|takkuva|ekkuva|paina|lo\s+pu|mee|your|you\s+said|antunnaru)\b|"
    r"లోపు|లోపల|వరకు|బడ్జెట్|తక్కువ|పైన|మీ\s",
    re.I,
)

# --------------------------------------------------------------------------- regexes

_URL = re.compile(r"(?:https?://|www\.)[^\s<>()]+", re.I)
_MD_HEADER = re.compile(r"^\s{0,3}#{1,6}\s", re.M)
_MD_LINK = re.compile(r"\[[^\]\n]+\]\([^)\n]+\)")
_PHONE = re.compile(r"(?<![\d₹,.])(?:\+\s?)?\d+(?:[ -]\d+)*(?![\d,])")
_NUM = r"(\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
_PRICE_PATTERNS = [
    re.compile(r"(?:₹|\brs\.?|\binr\b|రూ\.?)\s*" + _NUM, re.I),
    re.compile(_NUM + r"\s*(?:/-|rupees?\b|rupaay\w*|rupay\w*|\brs\b\.?|రూపాయ\w*|రూ\b)", re.I),
]
_TIME = re.compile(r"(?<![\d:])(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.?|p\.m\.?)(?![a-z])", re.I)
_PINCODE = re.compile(r"(?<!\d)\d{6}(?!\d)")
_ADDRESS_PHRASE = re.compile(
    r"([A-Za-z]{2,})\s+(road|rd|street|st|nagar|colony|bazaar|bazar|circle|complex|junction|market)\b", re.I
)
_QUANTITY = re.compile(
    r"(?<![\d₹.,/])(\d{1,4})\s*(?:pieces?\b|pcs\b|pc\b|nos\b|items?\b|left\b|undi\b|unnayi\b|unnai\b|"
    r"available\b|in\s+stock\b|ముక్కలు|పీస్\w*|పీసు\w*|ఉన్నాయి|ఉంది)",
    re.I,
)
_LETTER_SIZE_CI = re.compile(r"(?<![A-Za-z0-9'’])(XXXS|XXS|XS|XXXXXL|XXXXL|XXXL|XXL|XL|[2-6]\s?XL|[2-6]X)(?![A-Za-z0-9])", re.I)
_LETTER_SIZE_CS = re.compile(r"(?<![A-Za-z0-9'’&/.-])([SML])(?![A-Za-z0-9'’&])")
_NUM_SIZE = re.compile(r"(?<![\d₹,.])(2[6-9]|3\d|4[0-6])(?![\d,.%:])")
_SIZE_CONTEXT = re.compile(r"(?i)\b(size|sizes|waist|chest|saiju|saizu)\b|సైజ్|సైజు|సైజులు|సైజ్‌")
# Internal ids must never reach a customer: "(ID 131)", "ID 131", "id: 131", "#131".
_ID_LABEL = re.compile(r"(?<![A-Za-z0-9])(?:id|ids|product\s*id)\s*[:#=]?\s*#?\s*\d{1,6}(?![\d])|(?<![\w&])#\d{2,6}\b", re.I)
_ID_LIST = re.compile(r"(?<![\d₹.,/])(\d{2,4})(?:\s*,\s*(\d{2,4}))+(?![\d%]|[.,]\d)")
_ID_BEFORE_TITLE = re.compile(r"(?<![\d₹.,/])(\d{2,4})\s*[-:.)]?\s*$")
# Tenglish particles that never belong in an English reply.
_TENGLISH_IN_ENGLISH = re.compile(r"(?<![A-Za-z])(andi|undi|kavala|ledu)(?![A-Za-z])", re.I)
_TOKEN = re.compile(f"[{_WORD_CHARS}'’]+|[,]|[.!?？;\\n]")


# --------------------------------------------------------------------------- helpers


def _dec(raw: str) -> Decimal | None:
    try:
        return Decimal(raw.replace(",", ""))
    except InvalidOperation:
        return None


def _mask(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for s, e in spans:
        for i in range(s, e):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def _term_pattern(term: str) -> re.Pattern[str]:
    """Latin terms: word boundaries (plus short Tenglish suffixes like 'lo'/'ga').
    Telugu terms: left boundary only, so suffixed forms ('ఎరుపులో') still match."""
    esc = re.escape(term).replace(r"\ ", r"[\s-]+").replace(r"\-", r"[\s-]*")
    if _TE.search(term):
        return re.compile(f"(?<![{_WORD_CHARS}]){esc}", re.I)
    return re.compile(f"(?<![{_WORD_CHARS}]){esc}(?:s|es|lo|ga|di|dhi|lu)?(?![{_WORD_CHARS}])", re.I)


def _find_terms(text: str, terms: dict[str, str]) -> list[tuple[int, int, str, str]]:
    """Non-overlapping (start, end, matched, canonical), longest term first."""
    found: list[tuple[int, int, str, str]] = []
    taken: list[tuple[int, int]] = []
    for term in sorted(terms, key=len, reverse=True):
        for m in _term_pattern(term).finditer(text):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), m.end(), m.group(0), terms[term]))
    return sorted(found)


def _is_neg(tok: str) -> bool:
    t = tok.lower().replace("’", "'")
    return t in NEG_WORDS or t.startswith(_NEG_PREFIXES)


def _is_pos(tok: str) -> bool:
    return tok.lower() in POS_WORDS


def _clause_tokens(text: str, start: int, end: int) -> tuple[list[str], list[str]]:
    """Tokens before (nearest last) and after the span, within the same sentence/clause."""
    left_text = text[:start]
    m = None
    for m in _SENTENCE_END.finditer(left_text):
        pass
    if m:
        left_text = left_text[m.end():]
    left = [t for t in _TOKEN.findall(left_text)]
    for i in range(len(left) - 1, -1, -1):
        if left[i].lower() in _CLAUSE_BREAK_WORDS:
            left = left[i + 1:]
            break
    right_text = text[end:]
    m2 = _SENTENCE_END.search(right_text)
    if m2:
        right_text = right_text[: m2.start()]
    right: list[str] = []
    for t in _TOKEN.findall(right_text):
        if t.lower() in _CLAUSE_BREAK_WORDS:
            break
        right.append(t)
    return left, right


def _negated(text: str, start: int, end: int) -> bool:
    """True when the mention sits right next to a negation ("XL ledu", "not available in red")."""
    left, right = _clause_tokens(text, start, end)
    if any(_is_neg(t) for t in [t for t in left if t != ","][-4:]):
        return True
    content = 0
    for i, tok in enumerate(right):
        if tok == ",":
            continue
        if _is_neg(tok):
            return True
        if _is_pos(tok):
            nxt = [t for t in right[i + 1:] if t != ","][:1]
            return bool(nxt) and _is_neg(nxt[0])
        content += 1
        if content >= 4:
            break
    return False


def _sentence_of(text: str, start: int, end: int) -> str:
    s = 0
    for m in _SENTENCE_END.finditer(text[:start]):
        s = m.end()
    m2 = _SENTENCE_END.search(text, end)
    return text[s: m2.start() if m2 else len(text)]


def _clause_has_pos(text: str, start: int, end: int) -> bool:
    left, right = _clause_tokens(text, start, end)
    return any(_is_pos(t) for t in left + right)


def _norm_space(s: str) -> str:
    return re.sub(r"\s+", " ", s.casefold()).strip()


def _time_key(h: str, mnt: str | None, ap: str) -> str:
    return f"{int(h)}:{mnt or '00'}{ap.lower().replace('.', '')[0]}"


def _customer_numbers(text: str) -> set[Decimal]:
    out: set[Decimal] = set()
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)\s*(k\b)?", text, re.I):
        d = _dec(m.group(1))
        if d is None:
            continue
        out.add(d * 1000 if m.group(2) else d)
    return out


def _category_terms() -> dict[str, str]:
    terms: dict[str, str] = {}
    for canon, aliases in CATEGORY_ALIASES.items():
        terms[canon] = canon
        for a in aliases:
            if a.lower() not in _AMBIGUOUS_CATEGORY_WORDS:
                terms[a.lower()] = canon
    for canon, te in CATEGORY_TE.items():
        terms.setdefault(canon, canon)
        terms.setdefault(te, canon)
    terms.setdefault("shorts", "shorts")
    return terms


def _colour_terms() -> dict[str, str]:
    terms: dict[str, str] = {}
    for key, (en, te, _hex) in COLOUR_INFO.items():
        if key == UNTAGGED:
            continue
        terms[en.lower()] = key
        terms[key.replace("-", " ")] = key
        terms[te] = key
    terms.update(COLOUR_EXTRA)
    return terms


_CATEGORY_TERMS = _category_terms()
_COLOUR_TERMS = _colour_terms()


def _colour_ok(key: str, stocked: set[str]) -> bool:
    return any(key == k or k.startswith(key + "-") or k.endswith("-" + key) for k in stocked)


def _title_spans(text: str, titles: set[str]) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    low = text.casefold()
    for t in sorted(titles, key=len, reverse=True):
        t = _norm_space(t)
        if len(t) < 3:
            continue
        body = re.escape(t).replace("\\ ", r"\s+")
        pat = re.compile(f"(?<![{_WORD_CHARS}]){body}(?![A-Za-z0-9])", re.I)
        for m in pat.finditer(low):
            spans.append((m.start(), m.end()))
    return spans


# --------------------------------------------------------------------------- main entry


def check_reply(
    draft: str,
    lang: Language,
    facts: list[ProductFacts],
    *,
    catalogue_titles: set[str],
    budget: float | None = None,
    shop_facts: dict[str, str] | None = None,
    customer_text: str = "",
) -> CheckResult:
    """Accept `draft` only if every claim is backed by `facts`, shop facts or the customer's words."""
    problems: list[str] = []

    def add(code: str, detail: str) -> None:
        msg = f"{code}: {detail}"
        if msg not in problems:
            problems.append(msg)

    text = draft or ""
    if not text.strip():
        return CheckResult(False, ["shape: empty reply"])
    shop_values = [v for v in (shop_facts or {}).values() if v]
    shop_text = " ".join(shop_values)
    shop_norm = _norm_space(shop_text)

    # ---- shape
    if len(text) > MAX_CHARS:
        add("shape", f"too long ({len(text)} > {MAX_CHARS} chars)")
    url_spans: list[tuple[int, int]] = []
    for m in _URL.finditer(text):
        url = m.group(0).rstrip(".,!?)")
        if not any(url in v or v.strip() in url and v.strip().startswith(("http", "www")) for v in shop_values):
            add("shape", f"link not allowed: {url[:60]}")
        url_spans.append((m.start(), m.start() + len(url)))
    work = _mask(text, url_spans)
    questions = work.count("?") + work.count("？")
    if questions > MAX_QUESTIONS:
        add("shape", f"{questions} questions (max {MAX_QUESTIONS})")
    if _MD_HEADER.search(work):
        add("shape", "markdown header")
    if _MD_LINK.search(work):
        add("shape", "markdown link")

    # ---- shop facts: phone numbers
    shop_digits = [re.sub(r"\D", "", v) for v in shop_values]
    phone_spans: list[tuple[int, int]] = []
    for m in _PHONE.finditer(work):
        groups = re.findall(r"\d+", m.group(0))
        if len(re.sub(r"\D", "", m.group(0))) < 10 or max(len(g) for g in groups) < 4:
            continue  # e.g. a list of sizes "32 34 36 38 40"
        # Trailing groups may be unrelated numbers ("9848012345 12 pieces"): try each prefix.
        known = False
        for n in range(len(groups), 0, -1):
            digits = "".join(groups[:n])
            if len(digits) < 10:
                break
            if any(digits[-10:] in d for d in shop_digits):
                known = True
                break
        if not known:
            add("shop", f"phone number not from shop facts: {m.group(0).strip()}")
        phone_spans.append((m.start(), m.end()))
    work = _mask(work, phone_spans)

    # ---- shop facts: hours, pincode, address phrases
    shop_times = {_time_key(*m.groups()) for m in _TIME.finditer(shop_text)}
    time_spans: list[tuple[int, int]] = []
    for m in _TIME.finditer(work):
        if _time_key(*m.groups()) not in shop_times:
            add("shop", f"hours not from shop facts: {m.group(0).strip()}")
        time_spans.append((m.start(), m.end()))
    for m in _PINCODE.finditer(work):
        if m.group(0) not in shop_text:
            add("shop", f"pincode not from shop facts: {m.group(0)}")
        time_spans.append((m.start(), m.end()))
    for m in _ADDRESS_PHRASE.finditer(work):
        if m.group(1).casefold() not in shop_norm:
            add("shop", f"address not from shop facts: {m.group(0)}")
    work = _mask(work, time_spans)

    # ---- prices
    fact_prices = {Decimal(str(p.price)) for p in facts if p.price is not None}
    customer_nums = _customer_numbers(customer_text)
    if budget is not None:
        customer_nums.add(Decimal(str(budget)))
    price_spans: list[tuple[int, int]] = []
    for pat in _PRICE_PATTERNS:
        for m in pat.finditer(work):
            if any(m.start() < e and s < m.end() for s, e in price_spans):
                continue
            price_spans.append((m.start(), m.end()))
            amount = _dec(m.group(1))
            if amount is None:
                continue
            if amount in fact_prices:
                continue
            if amount in customer_nums:
                window = work[max(0, m.start() - 30): m.end() + 30]
                if not _BUDGET_CONTEXT.search(window):
                    add("price", f"{m.group(0).strip()} is the customer's number, shown like a product price")
                continue
            add("price", f"{m.group(0).strip()} is not a price of the products shown")
    work = _mask(work, price_spans)

    # ---- quantities
    allowed_qty: set[int] = set()
    for p in facts:
        total = 0
        for v in p.variants:
            vt = sum(q for _, q in v.sizes if q > 0)
            allowed_qty.update(q for _, q in v.sizes if q > 0)
            if vt:
                allowed_qty.add(vt)
            total += vt
        if total:
            allowed_qty.add(total)
    qty_spans: list[tuple[int, int]] = []
    for m in _QUANTITY.finditer(work):
        before = work[max(0, m.start() - 12): m.start()].lower()
        if re.search(r"(size|waist|సైజ్|సైజు)\s*$", before):
            continue
        if _NUM_SIZE.fullmatch(m.group(1)) and _SIZE_CONTEXT.search(work[max(0, m.start() - 25) : m.end() + 25]):
            continue  # "waist sizes 32 34 unnayi": a size list, checked by the size rule
        n = int(m.group(1))
        if n not in allowed_qty:
            add("quantity", f"'{m.group(0).strip()}' does not match the stock count")
        qty_spans.append((m.start(), m.start() + len(m.group(1))))
    work = _mask(work, qty_spans)

    # ---- internal ids ("(ID 131)", "ID 131", "131 Printed Men Trunk", "185, 181")
    for m in _ID_LABEL.finditer(work):
        add("id", f"exposes an internal id: '{m.group(0).strip()}'")
    for m in _ID_LIST.finditer(work):
        if re.fullmatch(r"\d{1,2},\d{3}", m.group(0)):
            continue  # a formatted amount "12,999", not a list ("185,181" is a list)
        nums = [int(x) for x in re.findall(r"\d+", m.group(0))]
        window = work[max(0, m.start() - 30): m.end() + 30]
        if all(26 <= n <= 46 for n in nums) or _SIZE_CONTEXT.search(window):
            continue  # waist sizes "32, 34, 36"
        if fact_prices and all(Decimal(n) in fact_prices for n in nums):
            continue  # prices written without ₹
        add("id", f"lists internal ids: '{m.group(0).strip()}'")
    for s0, _e0 in _title_spans(work, {p.title_en for p in facts} | set(catalogue_titles)):
        m = _ID_BEFORE_TITLE.search(work[max(0, s0 - 12): s0])
        if m and not _NUM_SIZE.fullmatch(m.group(1)):
            add("id", f"number before a product name looks like an internal id: '{m.group(1)}'")

    # ---- products (titles)
    fact_titles: set[str] = set()
    for p in facts:
        fact_titles.add(p.title_en)
        if p.title_te:
            fact_titles.add(p.title_te)
    allowed_spans = _title_spans(work, fact_titles)
    fact_norm = {_norm_space(t) for t in fact_titles}
    for title in catalogue_titles:
        tn = _norm_space(title)
        if len(tn) < 3 or tn in fact_norm:
            continue
        if " " not in tn and (tn in _CATEGORY_TERMS or any(tn in f for f in fact_norm)):
            continue  # a bare generic word: the category rule covers it
        for s, e in _title_spans(work, {title}):
            if not any(a <= s and e <= b for a, b in allowed_spans):
                add("product", f"mentions '{title}', which is not among this turn's products")
                break
    brand_titles = {p.brand for p in facts if p.brand and len(p.brand) >= 2}
    work = _mask(work, allowed_spans + _title_spans(work, brand_titles))

    # ---- categories with a stock claim
    fact_cats: set[str] = set()
    for p in facts:
        if p.category:
            hits = _find_terms(p.category.lower(), _CATEGORY_TERMS)
            fact_cats.update(h[3] for h in hits)
            fact_cats.add(p.category.lower())
        for _s, _e, _m, canon in _find_terms(p.title_en, _CATEGORY_TERMS):
            fact_cats.add(canon)
    for s, e, matched, canon in _find_terms(work, _CATEGORY_TERMS):
        if canon in fact_cats or _negated(work, s, e):
            continue
        if _clause_has_pos(work, s, e):
            add("product", f"claims '{matched}' in stock, but no such product was shown")

    # ---- colours
    stocked_colours = {v.colour_key for p in facts for v in p.available() if v.colour_key != UNTAGGED}
    for s, e, matched, key in _find_terms(work, _COLOUR_TERMS):
        if _colour_ok(key, stocked_colours) or _negated(work, s, e):
            continue
        add("colour", f"'{matched}' is not an in-stock colour")

    # ---- sizes
    stocked_sizes = {normalize_size(lbl) for p in facts for v in p.available() for lbl, _ in v.sizes}
    size_hits: list[tuple[int, int, str]] = []
    for m in _LETTER_SIZE_CI.finditer(work):
        size_hits.append((m.start(), m.end(), m.group(1)))
    for m in _LETTER_SIZE_CS.finditer(work):
        if not any(s <= m.start() < e for s, e, _ in size_hits):
            size_hits.append((m.start(), m.end(), m.group(1)))
    for m in _NUM_SIZE.finditer(work):
        window = work[max(0, m.start() - 25): m.end() + 25]
        if _SIZE_CONTEXT.search(window):
            size_hits.append((m.start(), m.end(), m.group(1)))
    for s, e, raw in sorted(size_hits):
        label = normalize_size(re.sub(r"\s+", "", raw))
        if re.fullmatch(r"[2-6]X", label):
            label += "L"
        if label in stocked_sizes or _negated(work, s, e):
            continue
        add("size", f"'{raw}' is not an in-stock size")

    # ---- fabric
    fact_fabrics: set[str] = set()
    for p in facts:
        if p.fabric:
            for w in re.split(r"[\s/,&+-]+", p.fabric.lower()):
                if w:
                    fact_fabrics.add(_FABRIC_FAMILY.get(w, w))
    for s, e, matched, canon in _find_terms(work, FABRIC_WORDS):
        if any(canon == f or f.startswith(canon) or canon in f for f in fact_fabrics):
            continue
        if _negated(work, s, e):
            continue
        add("fabric", f"'{matched}' is not the recorded fabric")

    # ---- promises
    promise_text = _mask(text, url_spans)
    for pat, desc, owner_exempt in _PROMISES:
        for m in pat.finditer(promise_text):
            if owner_exempt and _OWNER_DEFERRAL.search(_sentence_of(promise_text, m.start(), m.end())):
                continue
            add("promise", f"{desc}: '{m.group(0).strip()}'")
            break

    # ---- language / script
    te_count = len(_TE.findall(text))
    if lang == "te":
        latin_text = _mask(work, _title_spans(work, {t for p in facts for t in (p.title_en,) if t}))
        latin_text = _LETTER_SIZE_CI.sub(" ", latin_text)
        latin_text = _LETTER_SIZE_CS.sub(" ", latin_text)
        latin = len(_LATIN_LETTER.findall(latin_text))
        if te_count == 0:
            add("language", "Telugu reply has no Telugu script")
        elif te_count <= latin:
            add("language", "Telugu reply is mostly English letters")
    else:
        if te_count:
            add("language", f"{lang} reply contains Telugu script")
        if lang == "en":
            for m in _TENGLISH_IN_ENGLISH.finditer(work):
                add("language", f"English reply uses the Tenglish word '{m.group(0)}'")
        if lang == "tenglish":
            words = re.findall(r"[A-Za-z']+", text)
            if len(words) > 6 and not any(w.lower() in TENGLISH_MARKERS for w in words):
                add("language", "Tenglish reply reads as plain English")

    return CheckResult(ok=not problems, problems=problems)
