"""Shared contract for the WhatsApp dialogue (version 2).

Pure types only: no database, Groq or FastAPI imports, so the dialogue can run offline
(tests, benchmark, simulator) with fake catalogues and fake interpreters.
See docs/whatsapp-agent/v2-implementation-plan.md section 2.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, Field, ValidationError

Language = Literal["en", "te", "tenglish"]
Stage = Literal["idle", "language", "choice", "assistant", "human"]
ActionName = Literal[
    "greeting",
    "thanks",
    "language_choice",
    "assistant_choice",
    "owner_choice",
    "search",
    "refine",
    "details",
    "select",
    "clarify",
    "service_enquiry",
    "policy",
    "unrelated",
    "unsupported_media",
]
FilterField = Literal["category", "brand", "audience", "size", "colour", "fabric", "budget", "style"]
DetailTopic = Literal["general", "price", "fabric", "sizes", "colours", "availability", "photo", "measurements"]
PolicyTopic = Literal["discount", "delivery", "returns", "payment", "location", "hours", "other"]
ClarifyReason = Literal["unclear", "ambiguous_reference", "missing_item", "other"]
FILTER_FIELDS: tuple[str, ...] = ("category", "brand", "audience", "size", "colour", "fabric", "budget", "style")


class Filters(BaseModel):
    """Only validated, normalised values. Missing means "no constraint"."""

    category: str | None = Field(None, max_length=40)  # canonical singular, e.g. "shirt"
    brand: str | None = Field(None, max_length=40)
    audience: str | None = Field(None, max_length=40)
    size: str | None = Field(None, max_length=12)  # normalize_size() output
    colour: str | None = Field(None, max_length=30)  # palette key (COLOUR_INFO)
    fabric: str | None = Field(None, max_length=40)
    budget: float | None = Field(None, gt=0, le=10_000_000)  # maximum price in rupees
    # Style/kind words matched in the product name: "formal", "checked", "striped", "vest",
    # "trunk", "puffer", "hooded", "polo"... (round 3: "formal shirt", "banian = vest").
    style: str | None = Field(None, max_length=30)

    def is_empty(self) -> bool:
        return all(getattr(self, f) is None for f in FILTER_FIELDS)


class TextPatch(BaseModel):
    op: Literal["keep", "set", "clear"] = "keep"
    value: str | None = Field(None, max_length=40)


class NumberPatch(BaseModel):
    op: Literal["keep", "set", "clear"] = "keep"
    value: float | None = None


class FilterPatch(BaseModel):
    category: TextPatch = Field(default_factory=TextPatch)
    brand: TextPatch = Field(default_factory=TextPatch)
    audience: TextPatch = Field(default_factory=TextPatch)
    size: TextPatch = Field(default_factory=TextPatch)
    colour: TextPatch = Field(default_factory=TextPatch)
    fabric: TextPatch = Field(default_factory=TextPatch)
    budget: NumberPatch = Field(default_factory=NumberPatch)
    style: TextPatch = Field(default_factory=TextPatch)

    def all_keep(self) -> bool:
        return all(getattr(self, f).op == "keep" for f in FILTER_FIELDS)


class Reference(BaseModel):
    kind: Literal["none", "this", "position", "name", "product_id"] = "none"
    position: int | None = Field(None, ge=1, le=3)
    product_id: int | None = None
    name: str | None = Field(None, max_length=60)


class ServiceFields(BaseModel):
    kind: Literal["printing", "tailoring", "custom"] | None = None
    design: str | None = Field(None, max_length=80)
    sizes: str | None = Field(None, max_length=80)
    date: str | None = Field(None, max_length=80)
    quantity: int | None = Field(None, ge=1, le=10_000)
    notes: list[str] = Field(default_factory=list, max_length=8)  # free text that fits no field


class TurnAction(BaseModel):
    """What the model (or the rules) decided. Never reply text."""

    action: ActionName
    language: Language | None = None
    new_request: bool = False
    filters: FilterPatch = Field(default_factory=FilterPatch)
    reference: Reference = Field(default_factory=Reference)
    detail_topic: DetailTopic | None = None
    service: ServiceFields = Field(default_factory=ServiceFields)
    policy_topic: PolicyTopic | None = None
    clarify_reason: ClarifyReason | None = None


class DeliveryRef(BaseModel):
    """A WhatsApp message this chat actually received, and the products it showed."""

    m: str = Field(max_length=150)  # WhatsApp message id
    p: list[int] = Field(max_length=3)  # product ids shown in that message
    c: str | None = Field(None, max_length=30)  # colour key, when one colour was shown


class Pending(BaseModel):
    # photo: we offered "photo kavala?" (options = product ids with a photo);
    # question: we asked size/colour (field) or "more details?" (field None, options = product);
    # more: we asked "Inka chupinchala?" after a browse page.
    # quantity: we asked "Enni kavali?" before an order summary (product = state.selected);
    # resume: a returning customer was asked "continue or start new?" (their message is kept in
    # state.pending_enquiry, the message they replied to in reply_to/quoted).
    kind: Literal["language", "choice", "reference", "relax", "owner_offer", "service", "photo", "question", "more",
                  "quantity", "resume"]
    options: list[int] = Field(default_factory=list, max_length=3)  # product ids, kind=reference/photo/question
    field: FilterField | None = None  # kind=relax: the constraint we asked to relax
    asks: int = Field(0, ge=0, le=5)
    size: str | None = Field(None, max_length=12)  # kind=quantity/owner_offer: the size already chosen
    quantity: int | None = Field(None, ge=1, le=999)  # kind=owner_offer: a quantity already said
    reply_to: str | None = Field(None, max_length=150)  # kind=resume: the quoted message id
    quoted: str | None = Field(None, max_length=300)  # kind=resume: the quoted message text


class Expect(BaseModel):
    """What the bot's last question waits for, so "haa"/"ok"/"M"/"2" can be resolved (v3)."""

    kind: Literal["size", "colour", "which", "photo", "owner", "order", "service_field", "more"]
    product_ids: list[int] = Field(default_factory=list, max_length=3)
    field: str | None = Field(None, max_length=30)


def _epoch() -> str:
    return uuid4().hex[:12]


class DialogueState(BaseModel):
    """Stored in WhatsAppConversation.context (JSON). Version 2."""

    v: Literal[2] = 2
    epoch: str = Field(default_factory=_epoch)  # renewed on idle/reset/expiry/resume
    language: Language | None = None
    pending_enquiry: str | None = Field(None, max_length=500)  # shopping text sent during onboarding
    filters: Filters = Field(default_factory=Filters)
    last_results: list[int] = Field(default_factory=list, max_length=3)  # ordered as displayed
    last_no_match: bool = False
    selected: int | None = None
    selected_colour: str | None = Field(None, max_length=30)
    refs: list[DeliveryRef] = Field(default_factory=list, max_length=10)  # this chat only, newest last
    pending: Pending | None = None
    service: ServiceFields | None = None
    excluded: list[str] = Field(default_factory=list, max_length=5)  # categories the customer said no to
    expect: Expect | None = None  # v3: what the last bot question waits for


def load_state(raw: dict[str, Any] | None) -> DialogueState:
    """Tolerant loader. Version-1 context ({"language": "te"|"en", "initial": ..., "menu": ...})
    keeps its language and initial enquiry; everything else is dropped. Bad data -> fresh state."""
    if not raw:
        return DialogueState()
    if raw.get("v") == 2:
        try:
            return DialogueState.model_validate(raw)
        except ValidationError:
            return DialogueState()
    state = DialogueState()
    if raw.get("language") in ("en", "te", "tenglish"):
        state.language = raw["language"]
    initial = raw.get("initial")
    if isinstance(initial, str) and initial.strip():
        state.pending_enquiry = initial.strip()[:500]
    return state


@dataclass(frozen=True)
class Variant:
    colour_key: str
    sizes: tuple[tuple[str, int], ...]  # (normalised size label, quantity); empty = uncounted
    photo_key: str | None = None  # object key of the first photo of this colour


@dataclass(frozen=True)
class ProductFacts:
    """Fresh catalogue facts. Missing values stay None: never guess them."""

    id: int
    title_en: str
    title_te: str | None
    brand: str | None
    category: str | None
    audience: str | None
    fabric: str | None
    price: Decimal | None
    archived: bool
    variants: tuple[Variant, ...]

    def available(self, size: str | None = None, colour: str | None = None) -> list[Variant]:
        """Variants with at least one counted piece (qty > 0), narrowed to the size/colour.
        Each returned Variant keeps only the sizes with stock (and only `size` if given)."""
        from app.palette import (
            normalize_size,  # local import keeps this module import-light
        )

        want = normalize_size(size) if size else None
        out: list[Variant] = []
        if self.archived:
            return out
        for v in self.variants:
            if colour and v.colour_key != colour:
                continue
            sizes = tuple((label, qty) for label, qty in v.sizes if qty > 0 and (want is None or label == want))
            if sizes:
                out.append(Variant(v.colour_key, sizes, v.photo_key))
        return out


class Catalogue(Protocol):
    async def search(self, f: Filters, limit: int = 3) -> list[ProductFacts]: ...

    async def get(self, ids: Sequence[int]) -> list[ProductFacts]:
        """Same order as ids; includes archived and zero-stock products (flagged by their facts)."""
        ...

    async def incomplete_matches(self, f: Filters) -> int:
        """Stocked, non-archived items matching brand/size/colour whose category (or requested
        audience) is not recorded, so they cannot be confirmed as a match."""
        ...


@dataclass(frozen=True)
class HistoryLine:
    role: Literal["customer", "assistant", "owner"]
    text: str  # at most 300 characters; at most 10 lines are passed


@dataclass(frozen=True)
class DialogueInput:
    text: str
    stage: Stage
    state: DialogueState
    history: tuple[HistoryLine, ...] = ()
    reply_to_id: str | None = None
    quoted_text: str | None = None
    is_forwarded: bool = False
    # This customer's recent requests (newest first), filled by the adapter so the bot can answer
    # "what's my order status?": [{"kind","status","title","colour","size","quantity","price","created_at"}].
    customer_requests: tuple[dict[str, Any], ...] = ()
    # The chat went quiet (10+ min) but its earlier context was kept: offer "continue or start new".
    returning: bool = False


@dataclass(frozen=True)
class OutgoingImage:
    product_id: int
    colour_key: str | None
    object_key: str
    caption: str


@dataclass
class DialogueOutput:
    reply: str | None
    stage: Stage
    state: DialogueState
    action: ActionName
    resolved_by: Literal["rule", "model", "fallback"]
    shown_product_ids: list[int] = field(default_factory=list)  # products whose facts the reply states
    option_product_ids: list[int] = field(default_factory=list)  # products offered in a clarification
    images: list[OutgoingImage] = field(default_factory=list)
    handover: bool = False
    provider_error: str | None = None
    draft_used: bool = False  # v3: the planner's checked draft was sent instead of the templates
    draft_problems: list[str] = field(default_factory=list)  # v3: why the checker rejected the draft
    # Customer requests for the owner ("leads"), built from facts only, never model text:
    # {"kind": "order"|"interest"|"service", "product_id": int|None, "colour_key": str|None,
    #  "size_label": str|None, "price": Decimal|None, "note": str|None}
    leads: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class InterpretRequest:
    stage: Stage
    language: Language | None
    filters: dict[str, Any]
    last_results: list[dict[str, Any]]  # [{"position": 1, "id": 7, "label": "..."}]
    selected: dict[str, Any] | None  # {"id": 7, "label": "..."}
    pending: dict[str, Any] | None
    quoted: dict[str, Any] | None  # {"text": "...", "resolved_ids": [7]}
    forwarded: bool
    recent: list[HistoryLine]
    message: str


InterpretError = Literal["timeout", "rate_limited", "provider", "invalid_json", "schema", "no_key"]


@dataclass
class InterpretResult:
    action: TurnAction | None
    error: InterpretError | None = None
    latency_ms: float = 0.0
    provider: Literal["groq", "backup"] = "groq"  # which AI produced the action (or failed last)


Interpreter = Callable[[InterpretRequest], Awaitable[InterpretResult]]


# --------------------------------------------------------------------------- v3 planner contract
# See docs/whatsapp-agent/v3-design.md.

StepName = Literal[
    "search", "browse", "details", "photo", "order", "compare", "cheapest", "service", "policy",
    "owner", "language", "greeting", "thanks", "ack", "unrelated", "clarify", "answer_expect",
]


class Step(BaseModel):
    action: StepName
    filters: FilterPatch = Field(default_factory=FilterPatch)
    product_ids: list[int] = Field(default_factory=list, max_length=3)  # only shortlist/last_results ids
    detail_topic: DetailTopic | None = None
    policy_topics: list[PolicyTopic] = Field(default_factory=list, max_length=4)
    service: ServiceFields = Field(default_factory=ServiceFields)
    language: Language | None = None  # action=language
    answer: Literal["yes", "no"] | None = None  # action=answer_expect
    value: str | None = Field(None, max_length=40)  # answer_expect: size/colour/position/text
    new_request: bool = False


class PlanResult(BaseModel):
    steps: list[Step] = Field(min_length=1, max_length=3)
    draft_reply: str | None = Field(None, max_length=600)


@dataclass(frozen=True)
class ShortItem:
    """One shortlist line the planner sees. Facts only; never guessed."""

    id: int
    name: str
    brand: str | None
    category: str | None
    price: float | None
    stock: dict[str, list[str]]  # colour key -> in-stock sizes
    fabric: str | None
    has_photo: bool


@dataclass
class PlanRequest:
    language: Language | None
    stage: Stage
    expect: dict[str, Any] | None
    filters: dict[str, Any]
    last_results: list[dict[str, Any]]
    selected: dict[str, Any] | None
    quoted: dict[str, Any] | None
    forwarded: bool
    recent: list[HistoryLine]
    shortlist: list[ShortItem]
    policies: dict[str, str]
    message: str


@dataclass
class PlanOutcome:
    plan: PlanResult | None
    error: InterpretError | None = None
    latency_ms: float = 0.0
    provider: Literal["isoquant", "groq"] = "isoquant"


Planner = Callable[[PlanRequest], Awaitable[PlanOutcome]]
