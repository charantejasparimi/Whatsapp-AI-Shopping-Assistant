"""AI helpers for adding stock. They only suggest: nothing is saved until the owner taps Save.

- /ai/whatsapp-parse turns a pasted WhatsApp post into a draft for the Add model form.
- /ai/translate turns a model name from English to Telugu or back.

The model's answer is checked against the post afterwards: a brand, code or fabric that
doesn't appear in the text is dropped, so a missing field stays empty instead of invented.
"""

import json
import re
import time
from collections import defaultdict, deque
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.ai import get_ai
from app.config import get_settings
from app.palette import PALETTE, normalize_size, size_sort

router = APIRouter(prefix="/ai", tags=["ai"])

# --- simple per-client limit: the app has no login, so keep a lid on Groq spend -----------------
_calls: dict[str, deque[float]] = defaultdict(deque)
LIMIT_PER_MINUTE = 20


def _rate_limit(request: Request) -> None:
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    q = _calls[ip]
    while q and q[0] < now - 60:
        q.popleft()
    if len(q) >= LIMIT_PER_MINUTE:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many AI requests. Wait a minute.")
    q.append(now)


async def _complete(system: str, user: str, schema: dict, name: str) -> dict:
    try:
        res = await get_ai().chat.completions.create(
            model=get_settings().ai_model,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}},
            reasoning_effort="low",
            include_reasoning=False,
            temperature=0,
        )
        return json.loads(res.choices[0].message.content or "{}")
    except Exception as e:  # noqa: BLE001 - any provider failure is "AI unavailable" to the app
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"AI unavailable: {type(e).__name__}") from e


def _nullable(t: str) -> dict:
    return {"type": [t, "null"]}


# --- translate ---------------------------------------------------------------------------------
class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=200)
    to: Literal["te", "en"]


TRANSLATE_SYSTEM = """You translate clothing product names for a small shop in Andhra Pradesh, India.
Write the way shopkeepers and customers there actually say it.
- To Telugu: use Telugu script. Keep English garment words that people say in English
  (hoodie, joggers, T-shirt, jacket, polo) as Telugu transliteration, e.g. "Narrow fit joggers" -> "నారో ఫిట్ జాగర్స్".
  Translate plain words that have a common Telugu word (e.g. "shirt" may stay "షర్ట్", "white" -> "తెలుపు").
- To English: give the natural English product name.
- Brand names and codes (PUMA, F 192, S NO 2789) stay exactly as written, in Latin letters.
Return only the translated name."""


@router.post("/translate")
async def translate(body: TranslateIn, request: Request):
    _rate_limit(request)
    schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
        "additionalProperties": False,
    }
    target = "Telugu" if body.to == "te" else "English"
    out = await _complete(TRANSLATE_SYSTEM, f"Translate to {target}:\n{body.text.strip()}", schema, "translation")
    text = " ".join(str(out.get("text", "")).split())
    if not text:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "AI returned nothing")
    return {"text": text[:120], "to": body.to}


# --- WhatsApp post parsing -----------------------------------------------------------------------
class ParseIn(BaseModel):
    text: str = Field(min_length=3, max_length=4000)


PARSE_SYSTEM = f"""You read WhatsApp posts that a clothing wholesaler or brand sends to a small shop, and
pull out the product details for the shop's stock list.

Rules:
- Only use what is written in the post. If something is not there, return null (or an empty list).
  Never guess a brand, price, fabric or code.
- brand: the brand or label name as written (e.g. "PUMA", "RB TEES"). A famous name followed by
  "style", "type", "copy", "inspired" or "look" (e.g. "LEVIS STYLE") is a description, not the brand: null.
- code: the style/article number as written, including its prefix, e.g. "S NO 2789", "F 192", "ART 55".
- title_en: a short English product name from the post, e.g. "Narrow fit joggers", "Hoodie with print".
  If the post names no product type, null.
- fabric: as written, e.g. "Loop knit", "Cotton", "Fleece".
- price: the per-piece price in rupees as a number. If the post says "market price", "MRP on request" or
  similar, price is null and market_price is true. Ignore MRP if a separate selling/wholesale rate is given.
- sizes: each size listed, as written in the post (e.g. "M", "L", "XL", "XXL", "2XL", "32").
  Expand ranges like "M to XXL" or "S-XL" into each size. "Free size" is the size "FREE SIZE".
- colours: colour words in the post, mapped to these keys only: {", ".join(PALETTE)}.
  Leave out colours that don't fit any key.
- min_order: a minimum quantity if stated (e.g. "min 6 pcs"), else null.
"""

PARSE_SCHEMA = {
    "type": "object",
    "properties": {
        "brand": _nullable("string"),
        "code": _nullable("string"),
        "title_en": _nullable("string"),
        "fabric": _nullable("string"),
        "price": _nullable("number"),
        "market_price": {"type": "boolean"},
        "sizes": {"type": "array", "items": {"type": "string"}},
        "colours": {"type": "array", "items": {"type": "string", "enum": list(PALETTE)}},
        "min_order": _nullable("integer"),
    },
    "required": ["brand", "code", "title_en", "fabric", "price", "market_price", "sizes", "colours", "min_order"],
    "additionalProperties": False,
}

_SPACES = re.compile(r"[\s\-_.:#/]+")


def _squash(s: str) -> str:
    return _SPACES.sub("", s).lower()


def _appears(value: str | None, post: str) -> bool:
    """Does the value really occur in the post (ignoring case, spaces and punctuation)?"""
    return bool(value) and _squash(value) in _squash(post)


_SIZE_WORDS = ["XXXL", "XXL", "2XL", "3XL", "4XL", "XL", "XS", "S", "M", "L"]
_RANGE = re.compile(r"\b(XS|S|M|L|XL|XXL|XXXL|[2-5]XL)\s*(?:-|to|TO|–)\s*(XS|S|M|L|XL|XXL|XXXL|[2-5]XL)\b")
_LADDER = ["XS", "S", "M", "L", "XL", "2XL", "3XL", "4XL", "5XL"]


def _sizes_in_post(post: str) -> set[str]:
    """Sizes that are visibly in the post, so the model can't add ones that aren't."""
    found = {normalize_size(w) for w in re.findall(r"(?<![A-Z0-9])(XXXL|XXL|[2-5]XL|XL|XS|S|M|L)(?![A-Z0-9])", post.upper())}
    found |= set(re.findall(r"\b(2[2-9]|3[0-9]|4[0-8])\b", post))  # waist/chest numbers
    if re.search(r"free\s*size", post, re.I):
        found.add("FREE SIZE")
    for a, b in _RANGE.findall(post.upper()):
        a, b = normalize_size(a), normalize_size(b)
        if a in _LADDER and b in _LADDER and _LADDER.index(a) <= _LADDER.index(b):
            found |= set(_LADDER[_LADDER.index(a) : _LADDER.index(b) + 1])
    return found


def clean_draft(raw: dict, post: str) -> dict:
    """Keep only what the post supports, and say which fields were filled so the app can mark them."""
    draft: dict = {}
    for field in ("brand", "code", "fabric"):
        v = raw.get(field)
        draft[field] = " ".join(v.split()) if isinstance(v, str) and _appears(v, post) else None
    title = raw.get("title_en")
    draft["title_en"] = " ".join(title.split())[:120] if isinstance(title, str) and title.strip() else None

    price = raw.get("price")
    digits = {d.replace(",", "") for d in re.findall(r"\d[\d,]*", post)}
    if isinstance(price, int | float) and price > 0 and (str(int(price)) in digits or f"{price:g}" in digits):
        draft["price"] = float(price)
    else:
        draft["price"] = None
    draft["market_price"] = bool(raw.get("market_price")) and draft["price"] is None and "market" in post.lower()

    allowed = _sizes_in_post(post)
    sizes = {normalize_size(s) for s in raw.get("sizes", []) if isinstance(s, str)}
    if "FREE SIZE" in allowed:
        sizes.add("FREE SIZE")  # written plainly in the post, so keep it even if the model skipped it
    draft["sizes"] = sorted((s for s in sizes if s in allowed), key=size_sort)

    seen: list[str] = []
    for key in raw.get("colours", []):
        if key in PALETTE and key not in seen:
            seen.append(key)
    draft["colours"] = seen
    mo = raw.get("min_order")
    draft["min_order"] = mo if isinstance(mo, int) and mo > 0 and str(mo) in digits else None

    draft["filled"] = sorted(k for k in ("brand", "code", "title_en", "fabric", "price") if draft[k] is not None)
    return draft


@router.post("/whatsapp-parse")
async def whatsapp_parse(body: ParseIn, request: Request):
    _rate_limit(request)
    raw = await _complete(PARSE_SYSTEM, body.text, PARSE_SCHEMA, "stock_post")
    return clean_draft(raw, body.text)
