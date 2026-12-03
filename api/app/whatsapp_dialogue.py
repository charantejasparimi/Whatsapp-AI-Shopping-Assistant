"""Dialogue coordinator for the WhatsApp assistant (version 2, chunk C).

Transport-independent: no database, Groq, FastAPI or WhatsApp imports. The adapter
(`whatsapp_agent.py`), the simulator and the benchmark all call `handle_turn()` with a
`Catalogue` and an `Interpreter`.

One turn moves through the stages idle -> language -> choice -> assistant. "human" is never
passed in: the adapter stays silent for owner-handled chats.

Safety rules kept here:
- the input state is never mutated; every branch works on a deep copy, and branches that must
  not change anything (clarify, media, unrelated, failures) return an unchanged copy;
- the model only chooses a typed, sanitised `TurnAction`; every reply is rendered by
  `whatsapp_replies` from fresh catalogue facts, so model text never reaches the customer;
- product references resolve only against this chat's own results, options and delivered
  messages.

See docs/whatsapp-agent/v2-implementation-plan.md section 4.
"""

import re
from typing import Any

from app.palette import COLOUR_INFO, normalize_size
from app.whatsapp_catalogue import canonical_category, diagnose_no_match
from app.whatsapp_interpreter import sanitize
from app.whatsapp_replies import (
    label,
    render_clarify,
    render_details,
    render_no_match,
    render_policy,
    render_results,
    render_service,
    t,
)
from app.whatsapp_rules import (
    detail_topic_hint,
    greeting_or_thanks,
    is_owner_request,
    media_kind,
    norm,
    parse_language,
    resolve_quote,
    rule_action,
)
from app.whatsapp_types import (
    FILTER_FIELDS,
    ActionName,
    Catalogue,
    DeliveryRef,
    DialogueInput,
    DialogueOutput,
    DialogueState,
    FilterPatch,
    Filters,
    Interpreter,
    InterpretRequest,
    InterpretResult,
    NumberPatch,
    Language,
    OutgoingImage,
    Pending,
    ProductFacts,
    ServiceFields,
    TextPatch,
    TurnAction,
)

MAX_REFS = 10
MAX_IMAGES = 3
MAX_HISTORY = 10
LANGUAGE_ASKS = 2  # language_again is sent while asks < 2; then a default is chosen
SHOPPING_ACTIONS = frozenset({"search", "refine", "details", "select", "service_enquiry", "policy"})

_TELUGU = re.compile(r"[ఀ-౿]")
_PLAIN_NAME = re.compile(r"[A-Za-z][A-Za-z.&'-]*(?: [A-Za-z][A-Za-z.&'-]*){0,2}")


# --------------------------------------------------------------------------- helpers


_TENGLISH = re.compile(
    r"\b(kavali|kaavali|kavalu|unda|undha|undi|unnaya|unnayi|entha|enta|enti|emiti|cheppu|cheppandi|"
    r"ivvu|ivvandi|pampu|pampandi|naku|naaku|nenu|meeru|memu|mee|sare|ledu|kuda|kooda|ekkada|takkuva|"
    r"thakkuva|chupinchu|chupinchandi|kosam|lopu|matladali|maatladali|dhara|rangu|chala|bagundi|"
    r"evaru|eppudu|ela|kottha|kotha|abbayi|ammayi|pillalu|annayya|akka|anna|garu|andi)\b",
    re.IGNORECASE,
)


def _default_language(*texts: str | None) -> Language:
    """Used only when the customer never answered the language question clearly."""
    if any(_TELUGU.search(x or "") for x in texts):
        return "te"
    if any(_TENGLISH.search(x or "") for x in texts):
        return "tenglish"
    return "en"


def _lang(state: DialogueState, text: str) -> Language:
    return state.language or _default_language(text, state.pending_enquiry)


def _out(
    reply: str | None,
    stage: str,
    state: DialogueState,
    action: ActionName,
    resolved_by: str,
    **kw: Any,
) -> DialogueOutput:
    return DialogueOutput(reply=reply, stage=stage, state=state, action=action, resolved_by=resolved_by, **kw)  # type: ignore[arg-type]


def _shopping_patch(p: FilterPatch) -> bool:
    return any(getattr(p, f).op == "set" for f in FILTER_FIELDS)


def apply_patch(f: Filters, p: FilterPatch, new_request: bool) -> Filters:
    """Apply a sanitised patch. keep -> unchanged, set -> value, clear -> None.
    new_request starts from empty Filters() and applies only the sets (clears are moot).
    Values that would not validate (non-palette colour, too long, bad budget) are ignored."""
    data = {} if new_request else f.model_dump()
    for field in FILTER_FIELDS:
        patch = getattr(p, field)
        if patch.op == "clear":
            data[field] = None
        elif patch.op == "set" and patch.value is not None:
            value: Any = patch.value
            if field == "size":
                value = normalize_size(str(value))
            elif field == "colour" and value not in COLOUR_INFO:
                continue
            candidate = {**data, field: value}
            try:
                Filters.model_validate(candidate)
            except ValueError:
                continue
            data[field] = value
    return Filters.model_validate(data)


def record_delivery(
    state: DialogueState,
    *,
    epoch: str,
    shown_ids: list[int],
    colour: str | None,
    text_message_id: str | None,
    references: list[dict[str, Any]],
) -> DialogueState:
    """Remember which WhatsApp messages showed which products, so a later quoted reply can be
    resolved. Only for the current epoch; image references only for products the reply showed.
    Deduplicated by message id (newest wins), at most 10 kept, newest last. Never mutates."""
    new = state.model_copy(deep=True)
    if epoch != state.epoch:
        return new
    shown = [int(i) for i in shown_ids][:3]
    incoming: list[DeliveryRef] = []
    if text_message_id and shown:
        try:
            incoming.append(DeliveryRef(m=text_message_id, p=shown, c=colour if len(shown) == 1 else None))
        except ValueError:
            pass
    for ref in references or []:
        m = ref.get("message_id") or ref.get("m")
        pid = ref.get("product_id")
        if not m or not isinstance(pid, int) or pid not in shown:
            continue
        try:
            incoming.append(DeliveryRef(m=str(m), p=[pid], c=ref.get("colour_key")))
        except ValueError:
            continue
    if not incoming:
        return new
    refs = list(new.refs)
    for r in incoming:  # newest wins, newest last
        refs = [x for x in refs if x.m != r.m]
        refs.append(r)
    new.refs = refs[-MAX_REFS:]
    return new


async def _facts(catalogue: Catalogue, ids: list[int]) -> dict[int, ProductFacts]:
    ids = list(dict.fromkeys(i for i in ids if i is not None))
    if not ids:
        return {}
    return {p.id: p for p in await catalogue.get(ids)}


def _image(p: ProductFacts, f: Filters, lang: Language, prefer_colour: str | None = None) -> OutgoingImage | None:
    """The first photo of the product among its in-stock variants (matching the filters)."""
    variants = p.available(f.size, f.colour)
    if prefer_colour:
        variants = sorted(variants, key=lambda v: v.colour_key != prefer_colour)
    for v in variants:
        if v.photo_key:
            return OutgoingImage(product_id=p.id, colour_key=v.colour_key, object_key=v.photo_key, caption=label(p, lang))
    return None


def _single_colour(p: ProductFacts, f: Filters) -> str | None:
    keys = {v.colour_key for v in p.available(f.size, f.colour)}
    return next(iter(keys)) if len(keys) == 1 else None


# --------------------------------------------------------------------------- model call


async def _ask_model(
    inp: DialogueInput,
    state: DialogueState,
    stage: str,
    catalogue: Catalogue,
    interpret: Interpreter,
    quoted_ids: list[int] | None = None,
) -> InterpretResult:
    lang = state.language
    facts = await _facts(catalogue, [*state.last_results, *([state.selected] if state.selected else [])])
    label_lang: Language = lang or "en"
    last = [
        {"position": n, "id": pid, "label": label(facts[pid], label_lang) if pid in facts else ""}
        for n, pid in enumerate(state.last_results, 1)
    ]
    selected = None
    if state.selected is not None:
        sp = facts.get(state.selected)
        selected = {"id": state.selected, "label": label(sp, label_lang) if sp else ""}
    quoted = None
    if inp.quoted_text or inp.reply_to_id:
        quoted = {"text": (inp.quoted_text or "")[:300], "resolved_ids": list(quoted_ids or [])}
    req = InterpretRequest(
        stage=stage,  # type: ignore[arg-type]
        language=lang,
        filters=state.filters.model_dump(exclude_none=True),
        last_results=last,
        selected=selected,
        pending=state.pending.model_dump() if state.pending else None,
        quoted=quoted,
        forwarded=inp.is_forwarded,
        recent=list(inp.history[-MAX_HISTORY:]),
        message=inp.text,
    )
    try:
        result = await interpret(req)
    except Exception:  # noqa: BLE001 - an interpreter must never raise; treat it as a provider failure
        return InterpretResult(action=None, error="provider")
    if result.action is not None:
        try:
            result = InterpretResult(action=sanitize(result.action, state), error=None, latency_ms=result.latency_ms)
        except Exception:  # noqa: BLE001
            return InterpretResult(action=None, error="schema", latency_ms=result.latency_ms)
    return result


# --------------------------------------------------------------------------- entry point


async def handle_turn(inp: DialogueInput, catalogue: Catalogue, interpret: Interpreter) -> DialogueOutput:
    if inp.stage == "idle":
        return _idle(inp)
    if inp.stage == "language":
        return await _language(inp, catalogue, interpret)
    if inp.stage == "choice":
        return await _choice(inp, catalogue, interpret)
    if inp.stage == "assistant":
        return await _assistant(inp, inp.state.model_copy(deep=True), catalogue, interpret)
    # "human" is never passed; stay silent if it is.
    return _out(None, inp.stage, inp.state.model_copy(deep=True), "owner_choice", "rule")


# --------------------------------------------------------------------------- 1. idle


def _handover(state: DialogueState, lang: Language, resolved_by: str = "rule", **kw: Any) -> DialogueOutput:
    state.pending = None
    return _out(t("handover", lang), "human", state, "owner_choice", resolved_by, handover=True, **kw)


def _idle(inp: DialogueInput) -> DialogueOutput:
    state = DialogueState()
    text = inp.text or ""
    if is_owner_request(text):
        return _handover(state, _default_language(text))
    lang = parse_language(text, "idle")
    if lang:
        state.language = lang
        state.pending = Pending(kind="choice")
        return _out(t("choice", lang), "choice", state, "language_choice", "rule")
    if not (greeting_or_thanks(text) or media_kind(text)) and text.strip():
        state.pending_enquiry = text.strip()[:500]
    state.pending = Pending(kind="language")
    return _out(t("welcome_language", "en"), "language", state, "greeting", "rule")


# --------------------------------------------------------------------------- 2. language


async def _language(inp: DialogueInput, catalogue: Catalogue, interpret: Interpreter) -> DialogueOutput:
    state = inp.state.model_copy(deep=True)
    text = inp.text or ""
    if media_kind(text):
        return _out(t("language_again", "en"), "language", state, "unsupported_media", "rule")
    if is_owner_request(text):
        return _handover(state, _default_language(text, state.pending_enquiry))

    action = rule_action(inp)
    resolved_by = "rule"
    provider_error = None
    if action is None:
        result = await _ask_model(inp, state, "language", catalogue, interpret)
        action, provider_error = result.action, result.error
        resolved_by = "model" if action else "fallback"

    if action is not None and action.action == "owner_choice":
        return _handover(state, _default_language(text, state.pending_enquiry), resolved_by, provider_error=provider_error)
    if action is not None and action.action == "language_choice" and action.language:
        state.language = action.language
        if _shopping_patch(action.filters):
            state.pending_enquiry = text.strip()[:500]
        state.pending = Pending(kind="choice")
        return _out(t("choice", action.language), "choice", state, "language_choice", resolved_by, provider_error=provider_error)

    if action is not None and action.action in SHOPPING_ACTIONS and text.strip():
        state.pending_enquiry = text.strip()[:500]
    asks = (state.pending.asks if state.pending and state.pending.kind == "language" else 0) + 1
    if asks < LANGUAGE_ASKS:
        state.pending = Pending(kind="language", asks=asks)
        return _out(t("language_again", "en"), "language", state, "language_choice", resolved_by, provider_error=provider_error)
    lang = _default_language(text, state.pending_enquiry)
    state.language = lang
    state.pending = Pending(kind="choice")
    return _out(t("choice", lang), "choice", state, "language_choice", resolved_by, provider_error=provider_error)


# --------------------------------------------------------------------------- 3. choice


async def _choice(inp: DialogueInput, catalogue: Catalogue, interpret: Interpreter) -> DialogueOutput:
    state = inp.state.model_copy(deep=True)
    text = inp.text or ""
    lang = _lang(state, text)
    if media_kind(text):
        return _out(t("choice_again", lang), "choice", state, "unsupported_media", "rule")

    action = rule_action(inp)
    resolved_by = "rule"
    provider_error = None
    if action is None:
        result = await _ask_model(inp, state, "choice", catalogue, interpret)
        action, provider_error = result.action, result.error
        resolved_by = "model" if action else "fallback"

    if action is None:
        return _out(t("choice_again", lang), "choice", state, "assistant_choice", "fallback", provider_error=provider_error)
    if action.action == "owner_choice":
        return _handover(state, lang, resolved_by, provider_error=provider_error)
    if action.action == "language_choice" and action.language:
        state.language = action.language
        return _out(t("choice", action.language), "choice", state, "language_choice", resolved_by, provider_error=provider_error)

    if action.action == "assistant_choice":
        carried = _shopping_patch(action.filters)
        enquiry = text if carried else state.pending_enquiry
        state.pending_enquiry = None
        state.pending = None
        if state.language is None:
            state.language = lang
        if enquiry and enquiry.strip():
            follow = DialogueInput(
                text=enquiry,
                stage="assistant",
                state=state,
                history=inp.history,
                is_forwarded=inp.is_forwarded,
            )
            return await _assistant(follow, state, catalogue, interpret)
        return _out(t("open_question", state.language), "assistant", state, "assistant_choice", resolved_by, provider_error=provider_error)

    if action.action in SHOPPING_ACTIONS:
        # Many customers just say what they want instead of picking 1/2. That clearly means
        # the assistant; asking the menu again only frustrates them. "Owner" works any time.
        state.pending_enquiry = None
        state.pending = None
        if state.language is None:
            state.language = lang
        follow = DialogueInput(text=text, stage="assistant", state=state, history=inp.history,
                               reply_to_id=inp.reply_to_id, quoted_text=inp.quoted_text, is_forwarded=inp.is_forwarded)
        return await _assistant(follow, state, catalogue, interpret)

    # greeting, thanks, clarify, unrelated, ...: ask again, nothing changes.
    return _out(t("choice_again", lang), "choice", state, "assistant_choice", resolved_by, provider_error=provider_error)


# --------------------------------------------------------------------------- 4. assistant


async def _assistant(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, interpret: Interpreter
) -> DialogueOutput:
    """`state` is already a private copy; `inp.state` is the untouched snapshot to fall back on."""
    original = state.model_copy(deep=True)
    text = inp.text or ""
    lang = _lang(state, text)

    # Quote resolution first (it also informs the model).
    quote_kind, quote_ids = "none", []
    if inp.reply_to_id or inp.quoted_text:
        ids = list(state.last_results) + [pid for ref in state.refs for pid in ref.p]
        facts = await _facts(catalogue, ids)
        titles = {pid: [x for x in (p.title_en, p.title_te) if x] for pid, p in facts.items()}
        quote_kind, quote_ids = resolve_quote(state, inp.reply_to_id, inp.quoted_text, titles)
    probe = DialogueInput(text=text, stage="assistant", state=state, history=inp.history,
                          reply_to_id=inp.reply_to_id, quoted_text=inp.quoted_text, is_forwarded=inp.is_forwarded)

    action = rule_action(probe) or await _cheaper_action(text, state, catalogue)
    resolved_by = "rule"
    provider_error = None
    if action is None:
        result = await _ask_model(probe, state, "assistant", catalogue, interpret, quote_ids)
        action, provider_error = result.action, result.error
        resolved_by = "model"
        if action is None:
            return await _fallback(inp, original, catalogue, lang, quote_kind, quote_ids, provider_error)

    out = await _dispatch(action, inp, state, original, catalogue, lang, quote_kind, quote_ids, resolved_by)
    out.provider_error = provider_error
    return out


_CHEAPER = re.compile(
    r"\b(cheaper|cheap|less(er)? price|low(er)? price|lower|budget less|takkuva|thakkuva|inka takkuva)\b|తక్కువ",
    re.IGNORECASE,
)


async def _cheaper_action(text: str, state: DialogueState, catalogue: Catalogue) -> TurnAction | None:
    """'Cheaper?' after results: keep every other filter and set the budget just under the
    cheapest price shown. Short messages only; a longer one goes to the model."""
    if len(text.split()) > 5 or not _CHEAPER.search(text):
        return None
    ids = state.last_results or ([state.selected] if state.selected else [])
    prices = [p.price for p in (await _facts(catalogue, ids)).values() if p.price is not None]
    if not prices or min(prices) <= 1:
        return None
    budget = float(min(prices)) - 1
    return TurnAction(action="refine", filters=FilterPatch(budget=NumberPatch(op="set", value=budget)))


async def _fallback(
    inp: DialogueInput,
    original: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    quote_kind: str,
    quote_ids: list[int],
    error: str | None,
) -> DialogueOutput:
    """Model unavailable: answer a detail question about a known product, else say so plainly."""
    topic = detail_topic_hint(inp.text)
    target = None
    if quote_kind == "single":
        target = quote_ids[0]
    elif original.selected is not None:
        target = original.selected
    elif len(original.last_results) == 1:
        target = original.last_results[0]
    if topic and target is not None:
        out = await _details(target, TurnAction(action="details", detail_topic=topic), inp, original.model_copy(deep=True), catalogue, lang, "fallback")
        out.provider_error = error
        return out
    return _out(t("temporary_failure", lang), "assistant", original.model_copy(deep=True), "clarify", "fallback", provider_error=error)


async def _dispatch(
    action: TurnAction,
    inp: DialogueInput,
    state: DialogueState,
    original: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    quote_kind: str,
    quote_ids: list[int],
    resolved_by: str,
) -> DialogueOutput:
    name = action.action
    unchanged = original.model_copy(deep=True)

    if (
        name in ("details", "select", "clarify")
        and not state.last_results
        and state.selected is None
        and not quote_ids
        and _shopping_patch(action.filters)
    ):
        # "Adidas hoodie price?" as a first question: nothing was shown yet, so look it up.
        name = "search"
        action = action.model_copy(update={"action": "search", "reference": action.reference.model_copy(update={"kind": "none"})})

    if name == "greeting":
        return _out(t("greeting_active", lang), "assistant", unchanged, name, resolved_by)
    if name == "thanks":
        return _out(t("thanks", lang), "assistant", unchanged, name, resolved_by)
    if name == "unrelated":
        return _out(t("unrelated", lang), "assistant", unchanged, name, resolved_by)
    if name == "assistant_choice":
        return _out(t("open_question", lang), "assistant", unchanged, name, resolved_by)
    if name == "owner_choice":
        return _handover(unchanged, lang, resolved_by)
    if name == "unsupported_media":
        kind = media_kind(inp.text)
        key = f"media_{kind}" if kind else "clarify_unclear"
        return _out(t(key, lang), "assistant", unchanged, name, resolved_by)
    if name == "language_choice":
        if not action.language:
            return _out(t("clarify_unclear", lang), "assistant", unchanged, "clarify", resolved_by)
        state.language = action.language
        return _out(t("language_switched", action.language), "assistant", state, name, resolved_by)
    if name in ("search", "refine"):
        return await _search(action, inp, state, original, catalogue, lang, resolved_by)
    if name in ("details", "select"):
        return await _reference(action, inp, state, original, catalogue, lang, quote_kind, quote_ids, resolved_by)
    if name == "clarify":
        return await _clarify(action, state, original, catalogue, lang, resolved_by)
    if name == "service_enquiry":
        merged = (state.service or ServiceFields()).model_dump()
        merged.update({k: v for k, v in action.service.model_dump().items() if v is not None})
        state.service = ServiceFields.model_validate(merged)
        state.pending = Pending(kind="service")
        return _out(render_service(state.service, lang), "assistant", state, name, resolved_by)
    if name == "policy":
        selected = None
        if state.selected is not None:
            selected = (await _facts(catalogue, [state.selected])).get(state.selected)
        shown = [selected.id] if action.policy_topic == "discount" and selected and selected.price is not None else []
        state.pending = Pending(kind="owner_offer")
        return _out(render_policy(action.policy_topic, selected, lang), "assistant", state, name, resolved_by,
                    shown_product_ids=shown)
    return _out(t("clarify_unclear", lang), "assistant", unchanged, "clarify", resolved_by)


KNOWN_AUDIENCES = frozenset({"men", "women", "boys", "girls", "kids", "unisex"})


def _grounded(p: FilterPatch, text: str) -> FilterPatch:
    """Free-text filter values are echoed in no-match replies, so a model-set brand/fabric (or an
    unlisted category/audience) is kept only when the customer's own message contains it.
    Rules only ever clear, so this never affects them. For Telugu-script messages a short plain
    name is accepted, since the transliteration cannot be checked."""
    out = p.model_copy(deep=True)
    said = norm(text)
    telugu = bool(_TELUGU.search(text or ""))
    for field in ("brand", "fabric", "category", "audience"):
        patch = getattr(out, field)
        if patch.op != "set" or not patch.value:
            continue
        if field == "category" and canonical_category(patch.value):
            continue
        if field == "audience" and patch.value.strip().lower() in KNOWN_AUDIENCES:
            continue
        value = norm(patch.value)
        if value and value in said:
            continue
        # Telugu script ("అడిడాస్") cannot be compared with the English value; accept only a
        # short plain name (at most 3 words of letters) then.
        if telugu and _PLAIN_NAME.fullmatch(patch.value.strip()):
            continue
        setattr(out, field, TextPatch())
    return out


def _with_forward_note(text: str, inp: DialogueInput, lang: Language) -> str:
    return f"{t('forwarded_unverified', lang)}\n{text}" if inp.is_forwarded else text


async def _search(
    action: TurnAction,
    inp: DialogueInput,
    state: DialogueState,
    original: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    resolved_by: str,
) -> DialogueOutput:
    patch = _grounded(action.filters, inp.text)
    if inp.is_forwarded and patch.budget.op == "set":
        patch.budget = patch.budget.model_copy(update={"op": "keep", "value": None})  # a claimed price is not a budget
    new_request = action.new_request
    if (
        patch.category.op == "set"
        and patch.category.value
        and state.filters.category
        and patch.category.value != state.filters.category
    ):
        new_request = True  # a different clothing type never inherits category-specific details
    filters = apply_patch(state.filters, patch, new_request)
    if patch.all_keep():
        # Gibberish guard: nothing usable was said; keep everything as it was.
        reply = _with_forward_note(t("clarify_unclear", lang), inp, lang)
        return _out(reply, "assistant", original.model_copy(deep=True), "clarify", resolved_by)
    if filters.is_empty():
        # Every constraint was removed: start over with one open question instead of listing stock.
        state.filters = filters
        state.last_no_match = False
        state.pending = None
        return _out(_with_forward_note(t("open_question", lang), inp, lang), "assistant", state, action.action, resolved_by)

    previous = state.filters
    state.filters = filters
    hits = await catalogue.search(filters, 3)
    if hits:
        ids = [p.id for p in hits]
        state.last_results = ids
        state.last_no_match = False
        state.pending = None
        if len(hits) == 1:
            state.selected = ids[0]
            state.selected_colour = filters.colour or _single_colour(hits[0], filters)
        else:
            state.selected = None
            state.selected_colour = None
        images = [img for p in hits if (img := _image(p, filters, lang))][:MAX_IMAGES]
        reply = _with_forward_note(render_results(hits, filters, lang), inp, lang)
        return _out(reply, "assistant", state, action.action, resolved_by, shown_product_ids=ids, images=images)

    blocking = await diagnose_no_match(catalogue, filters)
    incomplete = await catalogue.incomplete_matches(filters)
    # The incomplete-record note is given once per unresolved search; a follow-up on the same
    # brand/category/audience moves on to the one blocking constraint instead.
    same_search = original.last_no_match and all(
        getattr(previous, f) == getattr(filters, f) for f in ("category", "brand", "audience")
    )
    if incomplete > 0 and same_search and blocking:
        incomplete = 0
    state.last_no_match = True
    if incomplete > 0:
        state.pending = Pending(kind="owner_offer")
    elif blocking:
        state.pending = Pending(kind="relax", field=blocking)
    else:
        state.pending = None
    reply = _with_forward_note(render_no_match(filters, blocking, incomplete, lang), inp, lang)
    return _out(reply, "assistant", state, action.action, resolved_by)


async def _options(catalogue: Catalogue, ids: list[int]) -> list[ProductFacts]:
    facts = await _facts(catalogue, ids)
    return [facts[i] for i in ids if i in facts]


async def _clarify_reference(
    ids: list[int], state: DialogueState, catalogue: Catalogue, lang: Language, resolved_by: str
) -> DialogueOutput:
    options = await _options(catalogue, ids)
    if not options:
        return _out(t("reference_unknown", lang), "assistant", state, "clarify", resolved_by)
    reason = "ambiguous_reference"
    state.pending = Pending(kind="reference", options=[p.id for p in options][:3])
    return _out(render_clarify(reason, options, lang), "assistant", state, "clarify", resolved_by,
                option_product_ids=[p.id for p in options][:3])


def _position_options(state: DialogueState) -> list[int]:
    if state.pending and state.pending.kind == "reference" and state.pending.options:
        return list(state.pending.options)
    return list(state.last_results)


async def _reference(
    action: TurnAction,
    inp: DialogueInput,
    state: DialogueState,
    original: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    quote_kind: str,
    quote_ids: list[int],
    resolved_by: str,
) -> DialogueOutput:
    ref = action.reference
    target: int | None = None

    # 1. the quoted message
    if quote_kind == "single":
        target = quote_ids[0]
    elif quote_kind == "multi":
        if ref.kind == "product_id" and ref.product_id in quote_ids:
            target = ref.product_id
        elif ref.kind == "position" and ref.position and ref.position <= len(quote_ids):
            target = quote_ids[ref.position - 1]
        else:
            return await _clarify_reference(quote_ids, state, catalogue, lang, resolved_by)
    elif quote_kind == "unknown":
        return _out(t("reference_unknown", lang), "assistant", original.model_copy(deep=True), "clarify", resolved_by)

    # 2./4. explicit position (within the pending options, else the last results) or product id
    if target is None and ref.kind == "product_id" and ref.product_id is not None:
        target = ref.product_id
    if target is None and ref.kind == "position" and ref.position:
        options = _position_options(state)
        if ref.position <= len(options):
            target = options[ref.position - 1]
        elif len(options) == 1:
            only = await _options(catalogue, options)
            if only:
                return _out(render_clarify("ambiguous_reference", only, lang), "assistant", state, "clarify",
                            resolved_by, option_product_ids=[only[0].id])
            return _out(t("reference_unknown", lang), "assistant", state, "clarify", resolved_by)
        elif options:
            return await _clarify_reference(options, state, catalogue, lang, resolved_by)
        else:
            return _out(render_clarify("missing_item", [], lang), "assistant", state, "clarify", resolved_by)

    # 3. a name matching exactly one shown label/title
    if target is None and ref.kind == "name" and ref.name:
        wanted = norm(ref.name)
        facts = await _options(catalogue, list(state.last_results))
        hits = [
            p.id for p in facts
            if wanted and any(wanted in norm(x) for x in (label(p, lang), label(p, "en"), p.title_en, p.title_te or ""))
        ]
        if len(hits) == 1:
            target = hits[0]

    # 5. the selected product, 6. a single result
    if target is None and state.selected is not None:
        target = state.selected
    if target is None and len(state.last_results) == 1:
        target = state.last_results[0]

    # 7. ask
    if target is None:
        if state.last_results:
            return await _clarify_reference(list(state.last_results), state, catalogue, lang, resolved_by)
        return _out(render_clarify("missing_item", [], lang), "assistant", state, "clarify", resolved_by)

    return await _details(target, action, inp, state, catalogue, lang, resolved_by)


_MISSING_TOPIC = {
    "price": lambda p: p.price is None,
    "fabric": lambda p: not p.fabric,
    "measurements": lambda p: True,
    "photo": lambda p: not any(v.photo_key for v in p.variants),
}


async def _details(
    target: int,
    action: TurnAction,
    inp: DialogueInput,
    state: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    resolved_by: str,
) -> DialogueOutput:
    found = await catalogue.get([target])
    if not found:
        return _out(t("reference_unknown", lang), "assistant", state, "clarify", resolved_by)
    p = found[0]  # fresh facts: stock may have changed since it was shown
    topic = action.detail_topic or "general"
    size = action.filters.size.value if action.filters.size.op == "set" else None
    reply = _with_forward_note(render_details(p, topic, lang, size=size), inp, lang)
    images: list[OutgoingImage] = []
    available = bool(p.available()) and not p.archived
    if available:
        keep_colour = state.selected_colour if state.selected == p.id else None
        state.selected = p.id
        state.selected_colour = _single_colour(p, Filters()) or keep_colour
        if topic == "photo":
            img = _image(p, Filters(), lang, prefer_colour=state.selected_colour)
            if img:
                images = [img]
        state.pending = Pending(kind="owner_offer") if topic in _MISSING_TOPIC and _MISSING_TOPIC[topic](p) else None
    else:
        if state.selected == p.id:
            state.selected = None
            state.selected_colour = None
        state.pending = None
    return _out(reply, "assistant", state, action.action, resolved_by, shown_product_ids=[p.id], images=images)


async def _clarify(
    action: TurnAction,
    state: DialogueState,
    original: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    resolved_by: str,
) -> DialogueOutput:
    reason = action.clarify_reason or "unclear"
    if reason in ("ambiguous_reference", "missing_item"):
        ids = _position_options(state)
        if len(ids) >= 2:
            return await _clarify_reference(ids, state, catalogue, lang, resolved_by)
        options = await _options(catalogue, ids)
        return _out(render_clarify(reason, options, lang), "assistant", original.model_copy(deep=True), "clarify",
                    resolved_by, option_product_ids=[p.id for p in options])
    return _out(render_clarify(reason, [], lang), "assistant", original.model_copy(deep=True), "clarify", resolved_by)
