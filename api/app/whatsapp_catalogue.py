"""Read-only catalogue tools for the WhatsApp dialogue (version 2).

Two catalogues share one exact predicate, `eligible()`:
- `SqlCatalogue` runs a bounded, coarse SQL query and post-filters with `eligible()`;
- `FixtureCatalogue` applies `eligible()` to the synthetic benchmark inventory.

Nothing here writes. Facts are built from current values; missing values stay None.
See docs/whatsapp-agent/v2-implementation-plan.md section 3.A.
"""

import re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.models import Brand, Colour, ColourSize, Model, StockOption
from app.palette import normalize_size
from app.whatsapp_types import Catalogue, FilterField, Filters, ProductFacts, Variant

SQL_CANDIDATES = 20  # coarse SQL bound before the exact post-filter
RELAX_ORDER: tuple[FilterField, ...] = ("brand", "budget", "colour", "size", "style", "audience", "fabric")

# --- Facts ----------------------------------------------------------------------------------


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    return s or None


def _name(option: Any) -> str | None:
    return _clean(getattr(option, "name_en", None)) if option is not None else None


def _load_options():
    """Everything facts_from_model reads, loaded eagerly (async sessions cannot lazy-load).
    Three statements per query: models joined with brand/audience/category (many-to-one, no row
    multiplication), colours joined with their sizes (a handful of rows per colour), photos."""
    return (
        joinedload(Model.brand),
        joinedload(Model.audience),
        joinedload(Model.category),
        selectinload(Model.colours).joinedload(Colour.sizes),
        selectinload(Model.colours).selectinload(Colour.photos),
    )


def facts_from_model(m: Model) -> ProductFacts:
    variants = []
    for c in m.colours:
        photos = getattr(c, "photos", None) or []
        variants.append(
            Variant(
                colour_key=c.key,
                sizes=tuple((normalize_size(s.size_label), int(s.qty or 0)) for s in c.sizes),
                photo_key=photos[0].object_key if photos else None,
            )
        )
    return ProductFacts(
        id=m.id,
        title_en=(m.title_en or "").strip(),
        title_te=_clean(m.title_te),
        brand=_name(m.brand),
        category=_name(m.category),
        audience=_name(m.audience),
        fabric=_clean(m.fabric),
        price=Decimal(m.price) if m.price is not None else None,
        archived=m.archived_at is not None,
        variants=tuple(variants),
    )


def facts_from_fixture(row: dict[str, Any]) -> ProductFacts:
    """One inventory row of api/tests/fixtures/whatsapp_conversations.json.
    Rows carry one colour ("colour" + "sizes"); a "colours" list of {key, sizes, photo} also works."""
    colours = row.get("colours") or [{"key": row["colour"], "sizes": row.get("sizes") or {}, "photo": row.get("photo")}]
    variants = tuple(
        Variant(
            colour_key=c["key"],
            sizes=tuple((normalize_size(s), int(q)) for s, q in (c.get("sizes") or {}).items()),
            photo_key=_clean(c.get("photo")),
        )
        for c in colours
    )
    price = row.get("price")
    return ProductFacts(
        id=int(row["id"]),
        title_en=(row.get("title") or row.get("title_en") or "").strip(),
        title_te=_clean(row.get("title_te")),
        brand=_clean(row.get("brand")),
        category=_clean(row.get("category")),
        audience=_clean(row.get("audience")),
        fabric=_clean(row.get("fabric")),
        price=Decimal(str(price)) if price is not None else None,
        archived=bool(row.get("archived")),
        variants=variants,
    )


# --- Categories -----------------------------------------------------------------------------

# canonical singular -> aliases (English plurals/variants, common misspellings, Tenglish, Telugu
# script). Low-literacy spellings ("shrt", "jens", "ఫ్యాంట్") are listed here; anything else
# within a small edit distance of an alias is caught by `_fuzzy_category`.
CATEGORY_ALIASES: dict[str, set[str]] = {
    "hoodie": {"hoodies", "hoody", "hoodi", "hudi", "hudie", "hudy", "hoodey", "హూడీ", "హుడీ", "హుడి"},
    "shirt": {
        "shirts", "shirtu", "shrt", "sirt", "shrit", "shirut", "chokka", "chokkalu",
        "చొక్కా", "చొక్కాలు", "షర్ట్", "షర్టు", "షర్టులు",
    },
    "t-shirt": {
        "t-shirts", "tshirt", "tshirts", "t shirt", "tshrt", "t shrt", "tee", "tees", "jersey", "jerseys",
        "టీ షర్ట్", "టీషర్ట్", "జెర్సీ",
    },
    "jeans": {"jean", "jens", "jeens", "jeanse", "jeansu", "denims", "జీన్స్"},
    # The shop's own clothing types (Manage dropdowns): trousers, tracks, shorts, inners, jackets.
    "trousers": {
        "trouser", "pant", "pants", "pyant", "pyants", "pantu", "formal pant", "formal pants", "chino", "chinos",
        "ప్యాంట్", "ప్యాంటు", "ఫ్యాంట్", "ఫ్యాంటు", "ట్రౌజర్",
    },
    "tracks": {
        "track", "track pant", "track pants", "trackpant", "trackpants", "jogger", "joggers", "lower", "lowers",
        "ట్రాక్", "ట్రాక్ ప్యాంట్", "ట్రాక్స్",
    },
    "shorts": {"short", "half pant", "half pants", "bermuda", "bermudas", "nikkar", "nicker", "nikar", "షార్ట్", "షార్ట్స్", "నిక్కర్"},
    "inners": {
        "inner", "innerwear", "inner wear", "vest", "vests", "banian", "baniyan", "banyan", "banian",
        "brief", "briefs", "trunk", "trunks", "underwear", "drawer", "బనియన్", "బనీను", "డ్రాయర్", "ఇన్నర్",
    },
    "jacket": {"jackets", "jaket", "jakit", "jerkin", "జాకెట్"},
    "raincoat": {
        "raincoats", "rain coat", "rain coats", "raincot", "rain cot", "రెయిన్ కోట్", "రెయిన్‌కోట్", "రైన్ కోట్", "రైన్‌కోట్",
    },
    "sweater": {"sweaters", "swetter", "sweter", "swetar", "sweatar", "sweatshirt", "స్వెటర్"},
    "saree": {"sarees", "sari", "saris", "cheera", "cheeralu", "chira", "చీర", "చీరలు"},
    "kurta": {"kurtas", "kurti", "kurtis", "kurthi", "kurtha", "కుర్తా", "కుర్తీ", "కుర్తి"},
    "chudidar": {
        "chudidars", "churidar", "churidars", "chudidhar", "churidhar", "చుడిదార్", "చూడిదార్",
    },
    "blouse": {"blouses", "blouz", "blous", "jacket blouse", "బ్లౌజ్", "బ్లౌజులు", "రవిక"},
    "uniform": {"uniforms", "uniforam", "yuniform", "యూనిఫాం", "యూనిఫారం", "యూనిఫామ్"},
}

# Vague needs -> the categories that answer them ("chali ga undi" -> something warm).
NEED_ALIASES: dict[str, set[str]] = {
    "chali": {"sweater", "hoodie"},
    "చలి": {"sweater", "hoodie"},
    "winter": {"sweater", "hoodie"},
    "cold": {"sweater", "hoodie"},
}

_SPACE = re.compile(r"\s+")

# --- Styles ---------------------------------------------------------------------------------
# A style narrows a clothing type by words in the product name: "banian" = a vest (not a trunk),
# "formal shirt", "checks shirt". canonical style -> (words customers use, title regex).
# `strong` words name a style on their own; weak ones ("check", "lines", "plain", "print",
# "office") only count when the same message names a clothing type, so "check stock" or
# "plain question" never becomes a filter.
STYLES: dict[str, tuple[set[str], set[str], str]] = {
    # canonical: (strong words, weak words, title regex)
    "vest": ({"vest", "vests", "banian", "banians", "baniyan", "baniyans", "banyan", "baniyanu", "sando",
              "బనియన్", "బనియను", "బనీను", "బనీన్"}, {"sleeveless"}, r"vest|banian|baniyan|sleeveless"),
    "trunk": ({"trunk", "trunks"}, set(), r"trunk"),
    "brief": ({"brief", "briefs"}, set(), r"brief"),
    "formal": ({"formal", "formals", "ఫార్మల్"}, {"office"}, r"formal"),
    "casual": ({"casual", "casuals", "క్యాజువల్"}, set(), r"casual"),
    "checked": ({"checked", "checkered", "chequered", "checks", "చెక్స్", "గళ్ళ", "గడుల"},
                {"check", "gallu", "gadi", "gadulu"}, r"check(?:ed|ered|s)?|chequered"),
    "striped": ({"striped", "stripes", "stripe", "strips", "గీతల"}, {"lines", "geethalu", "gitalu"}, r"stripe[sd]?"),
    "printed": ({"printed", "graphic", "ప్రింటెడ్"}, {"print", "prints"}, r"print(?:ed)?|graphic"),
    "solid": ({"solid"}, {"plain", "సాదా"}, r"solid|plain"),
    "polo": ({"polo", "పోలో"}, {"collar"}, r"polo"),
    "hooded": ({"hooded"}, {"hood"}, r"hood(?:ed|ie)?"),
    "embroidered": ({"embroidered", "embroidery", "chikan"}, set(), r"embroider|chikan"),
    "cargo": ({"cargo", "cargos"}, set(), r"cargo"),
    "puffer": ({"puffer", "padded"}, set(), r"puffer|padded"),
}
STYLE_NAMES: dict[str, dict[str, str]] = {
    "vest": {"te": "బనియన్", "tenglish": "banian"},
    "formal": {"te": "ఫార్మల్"},
    "checked": {"te": "చెక్స్", "tenglish": "checks"},
    "striped": {"te": "గీతల"},
    "printed": {"te": "ప్రింటెడ్"},
    "solid": {"te": "ప్లెయిన్", "tenglish": "plain"},
}


def canonical_style(raw: str | None) -> str | None:
    """'banian' -> 'vest', 'Checks' -> 'checked'; None for anything that is not a known style."""
    if not raw:
        return None
    term = _SPACE.sub(" ", raw.strip().lower())
    if term in STYLES:
        return term
    for canon, (strong, weak, _rx) in STYLES.items():
        if term in strong or term in weak:
            return canon
    return None


def style_name(style: str, lang: str | None) -> str:
    return STYLE_NAMES.get(style, {}).get(lang or "en", style)


def style_in(text: str | None) -> str | None:
    """The style a customer's message names, if any. Weak words need a clothing type in the same
    message ("checks shirt", "plain t-shirt"); strong words ("banian", "formal") stand alone."""
    words = [w for w in re.split(r"[^\wఀ-౿-]+", (text or "").lower()) if w]
    for w in words:
        for canon, (strong, _weak, _rx) in STYLES.items():
            if w in strong:
                return canon
    if not any(canonical_category(w) for w in words):
        return None
    for w in words:
        for canon, (_strong, weak, _rx) in STYLES.items():
            if w in weak:
                return canon
    return None


def style_matches(p: ProductFacts, style: str | None) -> bool:
    canon = canonical_style(style)
    if not canon:
        return True
    rx = re.compile(r"(?<![a-z])(?:" + STYLES[canon][2] + r")", re.IGNORECASE)
    return any(rx.search(t or "") for t in (p.title_en, p.title_te))


def _style_sql_patterns(style: str) -> list[str]:
    canon = canonical_style(style)
    if not canon:
        return []
    stems = {"vest": ["vest", "banian", "baniyan", "sleeveless"], "checked": ["check", "chequered"],
             "striped": ["stripe"], "printed": ["print", "graphic"], "solid": ["solid", "plain"],
             "hooded": ["hood"], "embroidered": ["embroider", "chikan"], "puffer": ["puffer", "padded"]}
    return [f"%{s}%" for s in stems.get(canon, [canon])]

# Never fuzzy-matched to a category: colours, sizes, audiences, fabrics and everyday Tenglish /
# English words that sit one or two letters away from an alias ("skirt"/"short" vs "shirt").
_NO_FUZZ: frozenset[str] = frozenset(
    {
        # colours (palette keys and common spellings)
        "black", "white", "grey", "gray", "charcoal", "navy", "blue", "teal", "green", "olive", "red",
        "maroon", "wine", "pink", "peach", "orange", "yellow", "mustard", "purple", "lavender",
        "brown", "tan", "beige", "cream", "golden", "silver", "rangu", "colour", "color", "colours",
        # sizes and fit
        "small", "medium", "large", "free", "size", "sizes", "slim", "loose", "tight", "long",
        # audiences and fabrics
        "men", "mens", "women", "womens", "ladies", "gents", "boys", "girls", "kids", "baby", "cotton",
        "linen", "wool", "woolen", "silk", "denim", "polyester", "rayon", "fleece",
        # Tenglish everyday words
        "unda", "undi", "unnaya", "unnayi", "ledu", "levu", "kavali", "kavale", "kaavali", "kavalii",
        "enti", "entha", "emiti", "ekkada", "chupinchu", "chupu", "chupinchandi", "ivvu", "ivvandi",
        "pampu", "pampandi", "cheppu", "cheppandi", "naaku", "naku", "maaku", "makku", "meeru",
        "manchi", "inka", "inkaa", "vere", "sare", "sari", "okay", "thanks", "price", "rate", "cost",
        "photo", "photos", "pics", "owner", "shop", "menu", "hello", "hai",
        # English words near an alias
        "short", "shorts", "skirt", "skirts", "shift", "shirk", "share", "shared", "sweet", "sweets",
        "sweat", "sweats", "sweaty", "sheet", "street", "jeep", "jean's", "plant", "paint", "point",
        "print", "printed", "faint", "giant", "want", "wants", "pent", "rent", "tent", "hood", "hoods",
        "hold", "body", "hobby", "hooded", "kurt", "curt", "cart", "card", "blows", "house", "mouse",
        "rain", "coat", "coats", "unifor", "inform", "sure", "saw", "same", "save", "care", "sale",
        "chair", "cheer", "dress", "dresses", "chudi",
    }
)


def _norm(raw: str) -> str:
    return _SPACE.sub(" ", raw.replace("\u200c", " ").strip().lower())


def _singular(term: str) -> str:
    if term.endswith("es") and len(term) > 4 and term[:-2] in CATEGORY_ALIASES:
        return term[:-2]
    if term.endswith("s") and len(term) > 3:
        return term[:-1]
    return term


def _exact_category(term: str) -> str | None:
    for candidate in (term, _singular(term)):
        for canon, aliases in CATEGORY_ALIASES.items():
            if candidate == canon or candidate in {_norm(a) for a in aliases}:
                return canon
    return None


def _distance(a: str, b: str, limit: int) -> int:
    """Optimal-string-alignment distance (a swap of neighbours counts once), capped at limit+1."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


def _fuzzy_category(term: str) -> str | None:
    """One Latin word within edit distance 1 (4-6 letters) or 2 (7+) of exactly one category's
    aliases. Multi-word text, Telugu script, digits and the `_NO_FUZZ` words never fuzzy-match."""
    if not (term.isascii() and term.isalpha()) or term in _NO_FUZZ or _singular(term) in _NO_FUZZ:
        return None
    if len(term) < 4:
        return None
    limit = 1 if len(term) <= 6 else 2
    best: dict[str, int] = {}
    for canon, aliases in CATEGORY_ALIASES.items():
        for alias in {canon} | {_norm(a) for a in aliases}:
            if " " in alias or "-" in alias or not alias.isascii() or len(alias) < 4:
                continue
            d = _distance(term, alias, limit)
            if d <= limit:
                best[canon] = min(d, best.get(canon, d))
    if not best:
        return None
    low = min(best.values())
    winners = [c for c, d in best.items() if d == low]
    return winners[0] if len(winners) == 1 else None  # ambiguous -> no guess


def canonical_category(raw: str | None) -> str | None:
    """'Hoodies' -> 'hoodie', 'chokka' -> 'shirt', 'tee' -> 't-shirt', 'shrt' -> 'shirt',
    'jeens' -> 'jeans'; unknown -> None."""
    if not raw or not raw.strip():
        return None
    term = _norm(raw)
    return _exact_category(term) or _fuzzy_category(term)


_LATIN_WORD = re.compile(r"[a-z]+")


def categories_for_need(text: str | None) -> set[str]:
    """Categories that answer a vague need in the text: 'chali ga undi' / 'చలి' / 'winter' /
    'cold' -> {'sweater', 'hoodie'}. Empty when no need word is present."""
    if not text:
        return set()
    t = _norm(text)
    words = set(_LATIN_WORD.findall(t))
    out: set[str] = set()
    for need, cats in NEED_ALIASES.items():
        if (need.isascii() and need in words) or (not need.isascii() and need in t):
            out |= cats
    return out


def _terms(cat: str) -> set[str]:
    canon = canonical_category(cat)
    if canon is None:
        return {_singular(_norm(cat))}
    return {canon} | {_norm(a) for a in CATEGORY_ALIASES[canon]}


def _masked(text: str, terms: set[str], canon: str | None) -> str:
    """Blank out longer aliases of *other* categories that contain one of our terms,
    so 'shirt' does not hit 'T-shirt' / 'టీ షర్ట్'."""
    for other, aliases in CATEGORY_ALIASES.items():
        if other == canon:
            continue
        for a in sorted({other} | {_norm(x) for x in aliases}, key=len, reverse=True):
            if any(t != a and t in a for t in terms):
                text = text.replace(a, " ")
    return text


def _matches_text(text: str | None, terms: set[str], canon: str | None) -> bool:
    if not text:
        return False
    hay = _masked(_norm(text), terms, canon)
    for t in terms:
        if re.search(r"(?<![a-z0-9-])" + re.escape(t) + r"(?:e?s)?(?![a-z0-9])", hay):
            return True
    return False


def category_matches(p: ProductFacts, cat: str | None) -> bool:
    """Category name or title contains the category on a word boundary ('shirt' != 'T-shirt')."""
    if not cat or not cat.strip():
        return True
    canon = canonical_category(cat)
    # A product's recorded clothing type wins: "Men Solid Black Track Pants" is a Track, not
    # "pants"/jeans, even though its title contains the word. Titles only decide when the type
    # is not recorded (or not one we recognise).
    own = canonical_category(p.category) if p.category else None
    if canon and own:
        return own == canon
    terms = _terms(cat)
    return any(_matches_text(t, terms, canon) for t in (p.category, p.title_en, p.title_te))


# --- The single exact predicate -------------------------------------------------------------


def eligible(p: ProductFacts, f: Filters) -> bool:
    if p.archived:
        return False
    if f.budget is not None and (p.price is None or p.price > Decimal(str(f.budget))):
        return False
    if f.audience and (not p.audience or p.audience.lower() != f.audience.strip().lower()):
        return False
    if f.brand and (not p.brand or f.brand.strip().lower() not in p.brand.lower()):
        return False
    if f.fabric and (not p.fabric or f.fabric.strip().lower() not in p.fabric.lower()):
        return False
    if f.category and not category_matches(p, f.category):
        return False
    if f.style and not style_matches(p, f.style):
        return False
    return bool(p.available(f.size, f.colour))


def searchable(p: ProductFacts, f: Filters) -> bool:
    """What search may show a customer: eligible, and not a placeholder record ("sdf", "item")."""
    return not is_placeholder_title(p.title_en) and eligible(p, f)


def _incomplete(p: ProductFacts, f: Filters) -> bool:
    """Could match if a requested-but-unrecorded category/audience were filled in.
    Only counted when the customer named a brand and this item is that brand: without a brand,
    every uncategorised item would "possibly match" every request (noise, not help)."""
    if not f.brand or is_placeholder_title(p.title_en):
        return False
    missing_cat = bool(f.category) and p.category is None
    missing_aud = bool(f.audience) and p.audience is None
    if not (missing_cat or missing_aud) or eligible(p, f):
        return False
    relaxed = f.model_copy(
        update={"category": None if missing_cat else f.category, "audience": None if missing_aud else f.audience}
    )
    return eligible(p, relaxed)


# --- SQL ------------------------------------------------------------------------------------


def _like(value: str) -> str:
    return value.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _size_spellings(size: str) -> list[str]:
    """Stored spellings that normalise to the requested size ('2XL' also matches 'XXL')."""
    want = normalize_size(size)
    out = {want}
    m = re.fullmatch(r"([2-6])XL", want)
    if m:
        out.add("X" * int(m.group(1)) + "L")
    return sorted(out)


def _stock_clause(f: Filters):
    size_conditions = [ColourSize.qty > 0]
    if f.size:
        size_conditions.append(func.upper(func.trim(ColourSize.size_label)).in_(_size_spellings(f.size)))
    colour_conditions = [Colour.sizes.any(and_(*size_conditions))]
    if f.colour:
        colour_conditions.append(Colour.key == f.colour)
    return Model.colours.any(and_(*colour_conditions))


def _base_where(f: Filters, *, audience: bool = True) -> list:
    where = [Model.archived_at.is_(None), _stock_clause(f)]
    if f.budget is not None:
        where += [Model.price.is_not(None), Model.price <= f.budget]
    if f.brand:
        where.append(Model.brand.has(Brand.name_en.ilike(f"%{_like(f.brand)}%", escape="\\")))
    if f.fabric:
        where.append(Model.fabric.ilike(f"%{_like(f.fabric)}%", escape="\\"))
    if audience and f.audience:
        where.append(Model.audience.has(StockOption.name_en.ilike(_like(f.audience), escape="\\")))
    if f.style:
        patterns = _style_sql_patterns(f.style)
        if patterns:
            where.append(or_(*[Model.title_en.ilike(p) for p in patterns], *[Model.title_te.ilike(p) for p in patterns]))
    return where


def build_search_query(f: Filters) -> Select:
    """Coarse but bounded: every exact constraint except the word-boundary category test,
    which `eligible()` applies afterwards."""
    where = _base_where(f)
    order: list = []
    if f.category:
        terms = sorted(_terms(f.category))
        patterns = [f"%{_like(t)}%" for t in terms]
        exact = Model.category.has(or_(*[StockOption.name_en.ilike(_like(t), escape="\\") for t in terms]))
        where.append(
            or_(
                *[Model.category.has(StockOption.name_en.ilike(p, escape="\\")) for p in patterns],
                *[Model.title_en.ilike(p, escape="\\") for p in patterns],
                *[Model.title_te.ilike(p, escape="\\") for p in patterns],
            )
        )
        # Items recorded under exactly this clothing type first: "shirt" also hits T-shirts and
        # sweatshirts by substring, and those must not fill the candidate window before real shirts.
        order.append(case((exact, 0), else_=1))
    return (
        select(Model)
        .where(*where)
        .options(*_load_options())
        .order_by(*order, Model.updated_at.desc(), Model.id.desc())
        .limit(SQL_CANDIDATES)
    )


class SqlCatalogue:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _facts(self, query: Select) -> list[ProductFacts]:
        models = (await self.db.execute(query)).scalars().unique().all()
        return [facts_from_model(m) for m in models]

    async def search(self, f: Filters, limit: int = 3) -> list[ProductFacts]:
        candidates = await self._facts(build_search_query(f))
        return [p for p in candidates if searchable(p, f)][:limit]

    async def get(self, ids: Sequence[int]) -> list[ProductFacts]:
        if not ids:
            return []
        found = {p.id: p for p in await self._facts(select(Model).where(Model.id.in_(list(ids))).options(*_load_options()))}
        return [found[i] for i in ids if i in found]

    async def incomplete_matches(self, f: Filters) -> int:
        if not f.brand:
            return 0  # see _incomplete: only a named brand makes an uncategorised item relevant
        missing = []
        if f.category:
            missing.append(Model.category_id.is_(None))
        if f.audience:
            missing.append(Model.audience_id.is_(None))
        if not missing:
            return 0
        # Requested audience still applies to rows that do have one recorded.
        where = _base_where(f, audience=False)
        query = (
            select(Model)
            .where(*where, or_(*missing))
            .options(*_load_options())
            .order_by(Model.updated_at.desc(), Model.id.desc())
            .limit(SQL_CANDIDATES)
        )
        return sum(1 for p in await self._facts(query) if _incomplete(p, f))


# --- Per-turn memo ---------------------------------------------------------------------------


class MemoCatalogue:
    """Wraps a catalogue for one turn: each product id is fetched at most once, each search
    (by filters) and incomplete-match count runs at most once. Search results also fill the
    product cache. Same protocol as the wrapped catalogue; nothing is ever written, so caching
    within a turn cannot hide a change the turn itself made."""

    def __init__(self, inner: Catalogue):
        self.inner = inner
        self._facts: dict[int, ProductFacts | None] = {}  # None = looked up, not found
        self._searches: dict[str, tuple[int, list[ProductFacts]]] = {}  # key -> (asked limit, results)
        self._incomplete: dict[str, int] = {}

    @staticmethod
    def _key(f: Filters) -> str:
        return f.model_dump_json()

    async def search(self, f: Filters, limit: int = 3) -> list[ProductFacts]:
        key = self._key(f)
        cached = self._searches.get(key)
        # Results for a smaller limit are a prefix of a larger one; a short answer is complete.
        if cached is None or (limit > cached[0] and len(cached[1]) >= cached[0]):
            asked = max(limit, SQL_CANDIDATES)  # the SQL query reads SQL_CANDIDATES rows anyway
            found = await self.inner.search(f, asked)
            self._searches[key] = cached = (asked, list(found))
            for p in found:
                self._facts[p.id] = p
        return cached[1][:limit]

    async def get(self, ids: Sequence[int]) -> list[ProductFacts]:
        missing = list(dict.fromkeys(i for i in ids if i not in self._facts))
        if missing:
            found = {p.id: p for p in await self.inner.get(missing)}
            for i in missing:
                self._facts[i] = found.get(i)
        return [p for p in (self._facts[i] for i in ids) if p is not None]

    async def incomplete_matches(self, f: Filters) -> int:
        key = self._key(f)
        if key not in self._incomplete:
            self._incomplete[key] = await self.inner.incomplete_matches(f)
        return self._incomplete[key]


# --- Fixtures -------------------------------------------------------------------------------


def _fixture_updated_at(row: dict[str, Any]) -> datetime:
    raw = row.get("updated_at")
    if isinstance(raw, str):
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    # Same synthetic clock as the benchmark: datetime(2026, 1, id).
    return datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=int(row["id"]) - 1)


class FixtureCatalogue:
    def __init__(self, rows: Iterable[dict[str, Any]]):
        ordered = sorted(rows, key=lambda r: (_fixture_updated_at(r), int(r["id"])), reverse=True)
        self.products: list[ProductFacts] = [facts_from_fixture(r) for r in ordered]
        self._by_id = {p.id: p for p in self.products}

    async def search(self, f: Filters, limit: int = 3) -> list[ProductFacts]:
        return [p for p in self.products if searchable(p, f)][:limit]

    async def get(self, ids: Sequence[int]) -> list[ProductFacts]:
        return [self._by_id[i] for i in ids if i in self._by_id]

    async def incomplete_matches(self, f: Filters) -> int:
        if not f.brand:
            return 0
        return sum(1 for p in self.products if _incomplete(p, f))


# --- Diagnosis and readiness ----------------------------------------------------------------


async def diagnose_no_match(cat: Catalogue, f: Filters) -> FilterField | None:
    """After a zero-result search: the first constraint (brand, budget, colour, size, audience,
    fabric) whose removal alone gives results. At most six extra searches."""
    for field in RELAX_ORDER:
        if getattr(f, field) is None:
            continue
        if await cat.search(f.model_copy(update={field: None}), limit=1):
            return field
    return None


_PLACEHOLDER = re.compile(r"^(item|product|new item|untitled|test)( ?#?\d+)?$|^(-+|\d+)$", re.IGNORECASE)


# Keyboard mashes typed as a title ("sdf", "yiu", "asdf"): one short word, every letter from a
# single keyboard row. Real short clothing words that happen to fit a row stay allowed.
_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
_REAL_SHORT_WORDS = {"top", "tops", "tie", "ties", "tote", "totes", "sash", "tee", "tees"}


def _keyboard_mash(t: str) -> bool:
    w = t.lower()
    if not (3 <= len(w) <= 5 and w.isascii() and w.isalpha()):
        return False
    if w in _REAL_SHORT_WORDS or canonical_category(w) is not None:
        return False
    return any(set(w) <= set(row) for row in _KEYBOARD_ROWS)


def is_placeholder_title(title: str | None) -> bool:
    t = _SPACE.sub(" ", (title or "").strip())
    return len(t) < 3 or bool(_PLACEHOLDER.match(t)) or _keyboard_mash(t)


def missing_fields(p: ProductFacts) -> list[str]:
    """Readiness codes for one product: what the assistant cannot state or match on."""
    missing = []
    if is_placeholder_title(p.title_en):
        missing.append("title")
    if p.category is None:
        missing.append("category")
    if p.audience is None:
        missing.append("audience")
    if p.price is None:
        missing.append("price")
    if not p.available():
        missing.append("sizes")
    if not any(v.photo_key for v in p.variants):
        missing.append("photo")
    if p.fabric is None:
        missing.append("fabric")
    return missing


async def readiness(db: AsyncSession, limit: int = 50) -> list[dict[str, Any]]:
    """Non-archived models with something missing, newest first. Reports only; never writes."""
    query = (
        select(Model)
        .where(Model.archived_at.is_(None))
        .options(*_load_options())
        .order_by(Model.updated_at.desc(), Model.id.desc())
    )
    out: list[dict[str, Any]] = []
    for m in (await db.execute(query)).scalars().unique().all():
        p = facts_from_model(m)
        missing = missing_fields(p)
        if missing:
            out.append({"id": p.id, "title": p.title_en, "missing": missing})
            if len(out) >= limit:
                break
    return out


# --- v3 planner shortlist -------------------------------------------------------------------
# See docs/whatsapp-agent/v3-design.md: the planner sees at most `limit` real, in-stock products.

from app.whatsapp_types import ShortItem  # noqa: E402  (v3 section kept self-contained)

SHORTLIST_CONTEXT = 5  # at most this many already-shown products come first
_SIZE_WORD = re.compile(r"^(?:xxs|xs|s|m|l|xl|xxl|xxxl|[2-6]xl|2[4-9]|3[0-9]|4[0-8])$")
_SPLIT = re.compile(r"[\s,.!?;:/()\[\]{}\"'+*&|<>=~`@#$%^]+")
# Latin words never tried as a brand name (besides _NO_FUZZ, categories and colours).
_NOT_BRAND: frozenset[str] = frozenset(
    {
        "the", "and", "for", "any", "all", "you", "your", "have", "has", "show", "one", "ones", "which",
        "what", "this", "that", "with", "from", "under", "below", "above", "cheap", "cheaper", "cheapest",
        "best", "new", "more", "less", "only", "also", "please", "pls", "plz", "sir", "andi",
        "anna", "akka", "bro", "boss", "anni", "andhi", "ivi", "idi", "adi", "avi", "lo", "lopu",
        "kosam", "ki", "ga", "naa", "maa", "mee", "dhi", "rate", "rs", "rupees", "teesukuntanu",
        "teskunta", "kontanu", "konta", "kavalandi", "unnaya", "unnava", "petti", "batalu", "battalu",
        "dress", "clothes", "bata", "want", "need", "give", "send", "buy", "take", "size",
    }
)


def _in_stock_real(p: ProductFacts) -> bool:
    return not p.archived and not is_placeholder_title(p.title_en) and bool(p.available())


def _text_words(text: str) -> list[str]:
    return [w for w in _SPLIT.split(_norm(text or "")) if w and w != "-"]


def _bigrams(words: list[str]) -> list[str]:
    return [f"{a} {b}" for a, b in zip(words, words[1:])]


def _text_categories(words: list[str], text: str) -> list[str]:
    out: list[str] = []
    for term in [*_bigrams(words), *words]:
        canon = canonical_category(term)
        if canon and canon not in out:
            out.append(canon)
    for canon in sorted(categories_for_need(text)):
        if canon not in out:
            out.append(canon)
    return out


def _text_colour(words: list[str]) -> str | None:
    from app.whatsapp_interpreter import palette_colour  # local: the interpreter imports this module

    for term in [*_bigrams(words), *words]:
        key = palette_colour(term)
        if key:
            return key
    return None


def _text_size(words: list[str]) -> str | None:
    for w in words:
        if _SIZE_WORD.match(w):
            return normalize_size(w)
    return None


def _brand_words(words: list[str], categories: list[str], colour: str | None) -> list[str]:
    from app.whatsapp_interpreter import palette_colour

    out: list[str] = []
    for w in words:
        if not (w.isascii() and w.isalpha() and len(w) >= 3) or w in _NO_FUZZ or w in _NOT_BRAND:
            continue
        if _SIZE_WORD.match(w) or canonical_category(w) or palette_colour(w) or w in NEED_ALIASES:
            continue
        if w not in out:
            out.append(w)
    return out[:2]  # at most two extra brand queries per turn


def _brand_hit(p: ProductFacts, word: str) -> bool:
    if not p.brand:
        return False
    return any(b == word or (len(word) >= 4 and b.startswith(word)) for b in _text_words(p.brand))


async def shortlist(cat: Catalogue, text: str, state: Any, limit: int = 8) -> list[ProductFacts]:
    """Up to `limit` real, in-stock products for the planner to choose from, most relevant first:
    1. what this chat already saw (last_results, selected, delivered refs; newest first);
    2. products matching the category / need / colour / size / brand words in `text`
       (typo-tolerant via canonical_category on words and word pairs), or the current
       filters when the text names no category;
    3. the newest in-stock products as fill.
    `state` is a DialogueState. Never includes archived, out-of-stock or placeholder products."""
    out: dict[int, ProductFacts] = {}

    def add(products: Iterable[ProductFacts], cap: int = limit) -> None:
        for p in products:
            if len(out) >= cap:
                return
            if p.id not in out and _in_stock_real(p):
                out[p.id] = p

    # 1. Context the customer can point at ("idi", "2nd one", a quoted photo).
    context: list[int] = []
    for i in [*getattr(state, "last_results", []), getattr(state, "selected", None)]:
        if i is not None and i not in context:
            context.append(i)
    for ref in reversed(getattr(state, "refs", None) or []):
        for i in ref.p:
            if i not in context:
                context.append(i)
    if context:
        add(await cat.get(context[: SHORTLIST_CONTEXT * 2]), cap=min(limit, SHORTLIST_CONTEXT))

    # 2. Words in the message.
    words = _text_words(text)
    categories = _text_categories(words, text or "")
    colour = _text_colour(words)
    size = _text_size(words)
    current = getattr(state, "filters", None)
    if not categories and current is not None and current.category:
        categories = [current.category]
    for c in categories[:3]:
        if colour or size:
            add(await cat.search(Filters(category=c, colour=colour, size=size), limit=limit))
        add(await cat.search(Filters(category=c), limit=limit))
    if not categories and (colour or size):
        add(await cat.search(Filters(colour=colour, size=size), limit=limit))
    for word in _brand_words(words, categories, colour):
        hits = await cat.search(Filters(brand=word), limit=limit)
        add(p for p in hits if _brand_hit(p, word))

    # 3. Newest in-stock fill.
    if len(out) < limit:
        add(await cat.search(Filters(), limit=limit + len(out)))
    return list(out.values())[:limit]


def short_item(p: ProductFacts, lang: str | None) -> ShortItem:
    """The planner's compact view of one product: name in the chat language, in-stock
    colour -> sizes, price/fabric as recorded (None = not recorded)."""
    name = (p.title_te if lang == "te" and p.title_te else p.title_en) or p.title_en
    stock = {v.colour_key: [label for label, _qty in v.sizes] for v in p.available()}
    return ShortItem(
        id=p.id,
        name=name[:60],
        brand=p.brand,
        category=canonical_category(p.category) or (p.category.lower() if p.category else None),
        price=float(p.price) if p.price is not None else None,
        stock=stock,
        fabric=p.fabric,
        has_photo=any(v.photo_key for v in p.variants),
    )
