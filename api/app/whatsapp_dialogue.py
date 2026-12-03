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
from app.whatsapp_catalogue import CATEGORY_ALIASES, canonical_category, diagnose_no_match
from app.whatsapp_interpreter import sanitize
from app.whatsapp_replies import (
    colour_name,
    label,
    price,
    render_clarify,
    render_details,
    render_no_match,
    render_policy,
    render_results,
    render_service,
    t,
)
from app.whatsapp_rules import (
    browse_request,
    budget_in,
    colour_in,
    detail_topic_hint,
    greeting_or_thanks,
    is_acknowledgement,
    is_affirmative,
    is_negative,
    is_owner_request,
    is_purchase_intent,
    media_kind,
    mentions_language,
    norm,
    number_answer,
    parse_language,
    resolve_quote,
    rule_action,
    size_in,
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
LANGUAGE_ASKS = 3  # the language question is repeated for 2 unclear replies; the 3rd picks a default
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


_ENGLISH_HINT = re.compile(r"[A-Za-z]{2,}")


def _onboarding_default(*texts: str | None) -> Language:
    """After three unclear replies to the language question: Telugu script -> te, Tenglish
    words -> tenglish, English words -> en, anything else (emoji, digits) -> te."""
    if any(_TELUGU.search(x or "") for x in texts):
        return "te"
    if any(_TENGLISH.search(x or "") for x in texts):
        return "tenglish"
    if any(_ENGLISH_HINT.search(x or "") for x in texts):
        return "en"
    return "te"


def _shop_name() -> str:
    """SHOP_NAME, or "" when unset/unavailable. Tests patch this."""
    try:
        from app.config import get_settings

        return str(getattr(get_settings(), "shop_name", "") or "").strip()[:60]
    except Exception:  # noqa: BLE001 - the welcome must never fail on settings
        return ""


def _welcome() -> str:
    text = t("welcome_language", "en")
    name = _shop_name()
    return text.replace("Welcome to our shop.", f"Welcome to {name}.", 1) if name else text


def _shop_info(topic: str, lang: Language) -> str | None:
    """Owner-configured shop facts (whatsapp_notes), or None. Tests patch this."""
    try:
        from app.whatsapp_notes import shop_info_reply
    except Exception:  # noqa: BLE001 - module absent: fall back to "not recorded"
        return None
    try:
        return shop_info_reply(topic, lang)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001
        return None


def _asks_for_number(text: str) -> bool:
    try:
        from app.whatsapp_notes import asks_for_number
    except Exception:  # noqa: BLE001
        return False
    if len(norm(text).split()) > 8 or size_in(text) or budget_in(text):
        return False
    return asks_for_number(text)


def _phone_answer(text: str, lang: Language) -> str | None:
    """The configured shop phone for "owner number ivvu" / "phone number?"; None otherwise."""
    return _shop_info("phone", lang) if _asks_for_number(text) else None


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


def _keep_enquiry(state: DialogueState, text: str) -> None:
    """Remember shopping text sent before the assistant starts; never lose an earlier one."""
    text = (text or "").strip()
    if not text or greeting_or_thanks(text) or media_kind(text) or is_acknowledgement(text):
        return
    old = state.pending_enquiry
    if old and norm(old) == norm(text):
        return
    state.pending_enquiry = (f"{old}. {text}" if old else text)[:500]


def _idle(inp: DialogueInput) -> DialogueOutput:
    state = DialogueState()
    text = inp.text or ""
    phone = _phone_answer(text, _default_language(text))
    if phone:
        state.pending = Pending(kind="language")
        return _out(f"{phone}\n{_welcome()}", "language", state, "policy", "rule")
    if is_owner_request(text) or _asks_for_number(text):
        return _handover(state, _default_language(text))
    lang = parse_language(text, "idle")
    if lang:
        state.language = lang
        state.pending = Pending(kind="choice")
        return _out(t("choice", lang), "choice", state, "language_choice", "rule")
    _keep_enquiry(state, text)
    state.pending = Pending(kind="language")
    return _out(_welcome(), "language", state, "greeting", "rule")


# --------------------------------------------------------------------------- 2. language


def _choose_language(state: DialogueState, lang: Language, resolved_by: str, provider_error: str | None) -> DialogueOutput:
    state.language = lang
    state.pending = Pending(kind="choice")
    return _out(t("choice", lang), "choice", state, "language_choice", resolved_by, provider_error=provider_error)


async def _language(inp: DialogueInput, catalogue: Catalogue, interpret: Interpreter) -> DialogueOutput:
    """The language question is mandatory. Only a message that names a language (or a digit
    1/2/3, or Telugu script) answers it; anything else is kept as the enquiry and asked again.
    After three unclear replies a default is picked from the text (never silently English)."""
    state = inp.state.model_copy(deep=True)
    text = inp.text or ""
    phone = _phone_answer(text, _default_language(text, state.pending_enquiry))
    if phone:
        return _out(f"{phone}\n{t('language_again', 'en')}", "language", state, "policy", "rule")
    if is_owner_request(text) or _asks_for_number(text):
        return _handover(state, _default_language(text, state.pending_enquiry))

    if media_kind(text):
        # A photo/voice note is not an answer; ask again without counting it as unclear.
        return _out(t("language_again", "en"), "language", state, "unsupported_media", "rule")
    action, resolved_by, provider_error = rule_action(inp), "rule", None
    telugu = bool(_TELUGU.search(text))
    if action is None and not telugu and norm(text):
        result = await _ask_model(inp, state, "language", catalogue, interpret)
        action, provider_error = result.action, result.error
        resolved_by = "model" if action else "fallback"

    if action is not None and action.action == "owner_choice":
        return _handover(state, _default_language(text, state.pending_enquiry), resolved_by, provider_error=provider_error)
    if action is not None and action.action == "language_choice" and action.language:
        if resolved_by == "rule" or mentions_language(text):
            if _shopping_patch(action.filters):
                _keep_enquiry(state, text)
            return _choose_language(state, action.language, resolved_by, provider_error)
        action = None  # "shirt" is not a language choice: keep it as the enquiry below
        _keep_enquiry(state, text)
    if telugu and (action is None or action.action != "language_choice"):
        # Telugu script that names no other language: they read Telugu.
        if action is None or action.action != "greeting":
            _keep_enquiry(state, text)
        return _choose_language(state, "te", resolved_by, provider_error)

    if action is not None and (action.action in SHOPPING_ACTIONS or _shopping_patch(action.filters)):
        _keep_enquiry(state, text)
    asks = (state.pending.asks if state.pending and state.pending.kind == "language" else 0) + 1
    if asks < LANGUAGE_ASKS:
        state.pending = Pending(kind="language", asks=asks)
        return _out(t("language_again", "en"), "language", state, "language_choice", resolved_by, provider_error=provider_error)
    return _choose_language(state, _onboarding_default(text, state.pending_enquiry), resolved_by, provider_error)


# --------------------------------------------------------------------------- 3. choice


async def _choice(inp: DialogueInput, catalogue: Catalogue, interpret: Interpreter) -> DialogueOutput:
    state = inp.state.model_copy(deep=True)
    text = inp.text or ""
    lang = _lang(state, text)
    if media_kind(text):
        return _out(t("choice_again", lang), "choice", state, "unsupported_media", "rule")
    phone = _phone_answer(text, lang)
    if phone:
        return _out(f"{phone}\n{t('choice_again', lang)}", "choice", state, "policy", "rule")
    if _asks_for_number(text):
        return _handover(state, lang)

    action = rule_action(inp)
    resolved_by = "rule"
    provider_error = None
    if action is None:
        result = await _ask_model(inp, state, "choice", catalogue, interpret)
        action, provider_error = result.action, result.error
        resolved_by = "model" if action else "fallback"

    if action is None:
        return await _start_assistant(inp, state, catalogue, interpret, lang, None)
    if action.action == "owner_choice":
        return _handover(state, lang, resolved_by, provider_error=provider_error)
    if action.action == "language_choice" and action.language and (resolved_by == "rule" or mentions_language(text)):
        state.language = action.language
        return _out(t("choice", action.language), "choice", state, "language_choice", resolved_by, provider_error=provider_error)

    if action.action == "assistant_choice":
        carried = _shopping_patch(action.filters)
        enquiry = state.pending_enquiry
        if carried:
            enquiry = f"{enquiry}. {text}" if enquiry and norm(enquiry) != norm(text) else text
        state.pending_enquiry = None
        state.pending = None
        if state.language is None:
            state.language = lang
        if enquiry and enquiry.strip():
            follow = DialogueInput(
                text=enquiry[:500],
                stage="assistant",
                state=state,
                history=inp.history,
                is_forwarded=inp.is_forwarded,
            )
            return await _assistant(follow, state, catalogue, interpret)
        return _out(t("open_question", state.language), "assistant", state, "assistant_choice", resolved_by, provider_error=provider_error)

    if action.action in SHOPPING_ACTIONS or (action.action == "language_choice" and _shopping_patch(action.filters)):
        # Many customers just say what they want instead of picking 1/2. That clearly means
        # the assistant; asking the menu again only frustrates them. "Owner" works any time.
        # Their newest words win; an earlier enquiry is used when this text adds nothing.
        enquiry = state.pending_enquiry
        own = _shopping_patch(action.filters) or action.action in ("service_enquiry", "policy")
        run = text if own or not enquiry else enquiry
        state.pending_enquiry = None
        state.pending = None
        if state.language is None:
            state.language = lang
        follow = DialogueInput(text=run, stage="assistant", state=state, history=inp.history,
                               reply_to_id=inp.reply_to_id, quoted_text=inp.quoted_text, is_forwarded=inp.is_forwarded)
        return await _assistant(follow, state, catalogue, interpret)

    # Anything else ("ok", "hi", "chupinchu", "inka takkuva lo", unclear text): the customer did
    # not ask for the owner, so start the assistant instead of repeating the 1/2 menu. Basic
    # users rarely answer menus; repeating one is the loop they get stuck in.
    return await _start_assistant(inp, state, catalogue, interpret, lang, action)


async def _start_assistant(
    inp: DialogueInput,
    state: DialogueState,
    catalogue: Catalogue,
    interpret: Interpreter,
    lang: Language,
    action: TurnAction | None,
) -> DialogueOutput:
    text = (inp.text or "").strip()
    enquiry = (state.pending_enquiry or "").strip()
    filler = (
        not text
        or text.isdigit()
        or is_acknowledgement(text)
        or greeting_or_thanks(text) is not None
        or (action is not None and action.action in ("greeting", "thanks", "assistant_choice"))
    )
    if enquiry and not filler and norm(enquiry) != norm(text):
        run = f"{enquiry}. {text}"  # "naku shirt kavali" + "inka takkuva lo"
    elif enquiry:
        run = enquiry
    else:
        run = "" if filler else text
    state.pending_enquiry = None
    state.pending = None
    if state.language is None:
        state.language = lang
    if not run:
        return _out(t("open_question", state.language), "assistant", state, "assistant_choice", "rule")
    follow = DialogueInput(text=run[:500], stage="assistant", state=state, history=inp.history,
                           reply_to_id=inp.reply_to_id, quoted_text=inp.quoted_text, is_forwarded=inp.is_forwarded)
    return await _assistant(follow, state, catalogue, interpret)


# --------------------------------------------------------------------------- 4. assistant


async def _assistant(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, interpret: Interpreter
) -> DialogueOutput:
    """`state` is already a private copy; `inp.state` is the untouched snapshot to fall back on.

    A pending question applies only to the very next customer message: whatever this turn
    does, the old `pending` is dropped unless this turn sets a new one."""
    carried = state.pending
    out = await _assistant_turn(inp, state, catalogue, interpret)
    if carried is not None and out.state.pending is carried:
        out.state.pending = None  # a branch that set nothing new keeps no stale question
    return out


async def _assistant_turn(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, interpret: Interpreter
) -> DialogueOutput:
    original = state.model_copy(deep=True)
    original.pending = None  # "unchanged" replies still drop the old pending question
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

    phone = _phone_answer(text, lang)
    if phone:
        return _out(phone, "assistant", original.model_copy(deep=True), "policy", "rule")
    if _asks_for_number(text):
        return _handover(original.model_copy(deep=True), lang)

    early = await _pending_answer(inp, state, catalogue, lang)
    if early is not None:
        return early
    if is_purchase_intent(text):
        out = await _purchase_start(state, catalogue, lang, quote_kind, quote_ids)
        if out is not None:
            return out

    compared = await _comparison(text, state, catalogue, lang)
    if compared is not None:
        return compared
    action = rule_action(probe) or await _cheaper_action(text, state, catalogue)
    if action is None:
        more = browse_request(text)
        if more:
            return await _browse(more == "more", state, catalogue, lang)
    resolved_by = "rule"
    provider_error = None
    if action is None:
        result = await _ask_model(probe, state, "assistant", catalogue, interpret, quote_ids)
        action, provider_error = result.action, result.error
        resolved_by = "model"
        if action is None:
            return await _fallback(inp, original, catalogue, lang, quote_kind, quote_ids, provider_error)

    if (
        action.action == "owner_choice"
        and state.service is not None
        and state.pending is not None
        and state.pending.kind in ("owner_offer", "service")
    ):
        return _service_handover(original.model_copy(deep=True), lang, resolved_by)

    out = await _dispatch(action, inp, state, original, catalogue, lang, quote_kind, quote_ids, resolved_by)
    out.provider_error = provider_error
    return out


# ---- pending purchase / service answers -------------------------------------------------


async def _pending_answer(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, lang: Language
) -> DialogueOutput | None:
    """Answers to our own last question that need no model: the size/colour asked before an
    order handover, and short service answers ("1", "38", "ఒకటి", "entha avtundi", "ok")."""
    text = inp.text or ""
    pending = state.pending
    if pending is None:
        return None
    if pending.kind == "owner_offer" and pending.field in ("size", "colour") and state.selected is not None:
        # We asked "which size/colour?" before passing an order to the owner. Ask only once.
        if is_negative(text):
            new = state.model_copy(deep=True)
            new.pending = None
            return _out(t("ack", lang), "assistant", new, "thanks", "rule")
        if is_owner_request(text) or is_affirmative(text) or pending.field == "size" and size_in(text) \
                or pending.field == "colour" and colour_in(text) or len(norm(text).split()) <= 3:
            size = size_in(text) if pending.field == "size" else None
            colour = colour_in(text) if pending.field == "colour" else None
            return await _purchase_finish(state, catalogue, lang, state.selected, size=size, colour=colour)
        return None
    if pending.kind == "service" and state.service is not None:
        service = state.service
        if is_acknowledgement(text) or is_affirmative(text):
            return _service_handover(state.model_copy(deep=True), lang, "rule")
        if _service_question(text):
            new = state.model_copy(deep=True)
            new.pending = Pending(kind="owner_offer")
            return _out(t("service_no_new", lang), "assistant", new, "service_enquiry", "rule")
        n = number_answer(text)
        missing = _service_missing(service)
        if n is not None and missing in ("quantity", "sizes"):
            new = state.model_copy(deep=True)
            data = service.model_dump()
            if missing == "quantity" and 1 <= n <= 10_000:
                data["quantity"] = n
            else:
                data["sizes"] = norm(text)[:80]
            new.service = ServiceFields.model_validate(data)
            new.pending = Pending(kind="service")
            return _out(render_service(new.service, lang), "assistant", new, "service_enquiry", "rule")
    return None


_SERVICE_KIND_WORDS = {
    "printing": re.compile(r"\b(print\w*)\b|ప్రింట్", re.I),
    "tailoring": re.compile(r"\b(stitch\w*|tailor\w*|blouse|alteration|kutt\w*)\b|కుట్ట|టైలర్", re.I),
}


def _other_service_kind(text: str, kind: str | None) -> str | None:
    """A second service named in the same message ("...blouse. Separately: print school name
    on 2 shirts"), so it is at least acknowledged."""
    for other, rx in _SERVICE_KIND_WORDS.items():
        if other != kind and rx.search(text or ""):
            return other if kind else None
    return None


_SERVICE_ASK = re.compile(
    r"\b(entha|enta|enthaa|avtundi|avuthundi|avutundi|price|cost|rate|charges?|eppudu|eppatiki|when|"
    r"date|ready|istaru|isthara|istara|days)\b|ఎంత|ఎప్పుడు|ధర|రేటు|ఎప్పటికి|ఇస్తారు",
    re.IGNORECASE,
)


def _service_question(text: str) -> bool:
    """'entha avtundi', 'eppudu istaru', 'ఎంత అవుతుంది': asks price/date, adds nothing new."""
    return len(norm(text).split()) <= 6 and bool(_SERVICE_ASK.search(text or "")) and number_answer(text) is None


def _service_missing(s: ServiceFields) -> str | None:
    """The next field to ask for. Tailoring: design -> measurements (or a sample) -> date.
    Printing/custom: design -> quantity -> sizes -> date."""
    if not s.kind:
        return "kind"
    order = ("design", "sizes", "date") if s.kind == "tailoring" else ("design", "quantity", "sizes", "date")
    for f in order:
        if not getattr(s, f):
            return f
    return None


def _service_handover(state: DialogueState, lang: Language, resolved_by: str) -> DialogueOutput:
    from app.whatsapp_replies import service_fields

    state.pending = None
    fields = service_fields(state.service, lang) if state.service else ""
    reply = t("service_handover", lang, fields=fields) if fields else t("handover", lang)
    return _out(reply, "human", state, "owner_choice", resolved_by, handover=True)


# ---- purchase ---------------------------------------------------------------------------


async def _purchase_start(
    state: DialogueState, catalogue: Catalogue, lang: Language, quote_kind: str, quote_ids: list[int]
) -> DialogueOutput | None:
    """'teesukuntanu' / 'idi kavali' / 'I'll take it' about one product: summary + handover,
    after asking (once) for a missing size or colour. None when no product is in view."""
    target = None
    if quote_kind == "single":
        target = quote_ids[0]
    elif quote_kind == "multi":
        return await _clarify_reference(quote_ids, state, catalogue, lang, "rule")
    elif state.selected is not None:
        target = state.selected
    elif len(state.last_results) == 1:
        target = state.last_results[0]
    elif len(state.last_results) > 1:
        return await _clarify_reference(list(state.last_results), state, catalogue, lang, "rule")
    if target is None:
        return None
    found = await catalogue.get([target])
    if not found:
        return None
    p = found[0]
    if p.archived or not p.available():
        return _out(t("no_longer_available", lang, name=_pname(p, lang)), "assistant", state, "details", "rule",
                    shown_product_ids=[p.id])
    size, colour = _order_choice(p, state)
    sizes = sorted({s for v in p.available(None, colour) for s, _ in v.sizes})
    colours = [v.colour_key for v in p.available(size, None)]
    from app.whatsapp_replies import _sizes as fmt_sizes  # noqa: PLC0415 - shared formatting

    if size is None and len(sizes) > 1:
        state.selected, state.pending = p.id, Pending(kind="owner_offer", field="size")
        reply = t("order_ask_size", lang, name=_pname(p, lang), options=fmt_sizes(sizes))
        return _out(reply, "assistant", state, "select", "rule", shown_product_ids=[p.id])
    named = [c for c in colours if c != "untagged"]
    if colour is None and len(set(named)) > 1:
        state.selected, state.pending = p.id, Pending(kind="owner_offer", field="colour")
        options = ", ".join(colour_name(c, lang) for c in dict.fromkeys(named))
        reply = t("order_ask_colour", lang, name=_pname(p, lang), options=options)
        return _out(reply, "assistant", state, "select", "rule", shown_product_ids=[p.id])
    return await _purchase_finish(state, catalogue, lang, p.id)


def _pname(p: ProductFacts, lang: Language) -> str:
    return p.title_te if lang == "te" and p.title_te else p.title_en


def _order_choice(p: ProductFacts, state: DialogueState) -> tuple[str | None, str | None]:
    """Size and colour already known for this product (filters, chosen colour, or only one)."""
    colour = state.selected_colour if state.selected == p.id else None
    colour = colour or state.filters.colour
    if colour and not p.available(None, colour):
        colour = None
    size = state.filters.size
    if size and not p.available(size, colour):
        size = None
    sizes = {s for v in p.available(None, colour) for s, _ in v.sizes}
    if size is None and len(sizes) == 1:
        size = next(iter(sizes))
    colours = {v.colour_key for v in p.available(size, None)}
    if colour is None and len(colours) == 1:
        colour = next(iter(colours))
    return size, colour


async def _purchase_finish(
    state: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    target: int,
    size: str | None = None,
    colour: str | None = None,
) -> DialogueOutput:
    new = state.model_copy(deep=True)
    found = await catalogue.get([target])
    if not found or found[0].archived or not found[0].available():
        name = _pname(found[0], lang) if found else t("item_noun", lang)
        new.pending = None
        return _out(t("no_longer_available", lang, name=name), "assistant", new, "details", "rule",
                    shown_product_ids=[found[0].id] if found else [])
    p = found[0]
    known_size, known_colour = _order_choice(p, new)
    size = normalize_size(size) if size else known_size
    colour = colour or known_colour
    parts = [_pname(p, lang)]
    if colour and colour != "untagged":
        parts.append(t("order_colour", lang, value=colour_name(colour, lang)))
    if size:
        parts.append(t("order_size", lang, value=size))
    amount = price(p) if p.price is not None else t("price_owner", lang)
    new.selected = p.id
    if colour:
        new.selected_colour = colour
    new.pending = None
    reply = t("order_summary", lang, item=", ".join(parts), price=amount)
    return _out(reply, "human", new, "owner_choice", "rule", handover=True, shown_product_ids=[p.id])


# ---- browse -----------------------------------------------------------------------------


async def _browse(more: bool, state: DialogueState, catalogue: Catalogue, lang: Language) -> DialogueOutput:
    """'chupinchu' / 'em unnai' / 'inka em unnai': up to three in-stock items for the current
    filters (all stock when there are none); 'more' skips what was already shown."""
    f = state.filters
    seen = set(state.last_results) | {pid for r in state.refs for pid in r.p} if more else set()
    hits = [p for p in await catalogue.search(f, 3 + len(seen)) if p.id not in seen][:3]
    if not hits:
        state.pending = None
        if more:
            from app.whatsapp_replies import _filter_summary

            return _out(t("browse_no_more", lang, summary=_filter_summary(f, lang)), "assistant", state, "search", "rule")
        return _out(render_no_match(f, None, 0, lang), "assistant", state, "search", "rule")
    ids = [p.id for p in hits]
    state.last_results, state.last_no_match, state.pending = ids, False, None
    if len(hits) == 1:
        state.selected = ids[0]
        state.selected_colour = f.colour or _single_colour(hits[0], f)
    else:
        state.selected, state.selected_colour = None, None
    images = [img for p in hits if (img := _image(p, f, lang))][:MAX_IMAGES]
    return _out(render_results(hits, f, lang, photos=bool(images)), "assistant", state, "search", "rule",
                shown_product_ids=ids, images=images)


_CHEAPER = re.compile(
    r"\b(cheaper|cheap|less(er)? price|low(er)? price|lower|budget less|takkuva|thakkuva|takuva|inka takkuva)\b"
    r"|తక్కువ",
    re.IGNORECASE,
)


async def _cheaper_action(text: str, state: DialogueState, catalogue: Catalogue) -> TurnAction | None:
    """'Cheaper?' after results: keep every other filter and set the budget just under the
    cheapest price shown. Short messages only (up to 8 words); a longer one goes to the model."""
    if len(text.split()) > 8 or not _CHEAPER.search(text):
        return None
    ids = state.last_results or ([state.selected] if state.selected else [])
    prices = [p.price for p in (await _facts(catalogue, ids)).values() if p.price is not None]
    if not prices or min(prices) <= 1:
        return None
    budget = float(min(prices)) - 1
    return TurnAction(action="refine", filters=FilterPatch(budget=NumberPatch(op="set", value=budget)))


_ALIAS_TERMS: dict[str, str] = {
    alias.lower(): canon for canon, aliases in CATEGORY_ALIASES.items() for alias in (canon, *aliases)
}


def _categories_in(text: str | None) -> set[str]:
    """Clothing types the message names (single words and two-word aliases like "t shirt")."""
    toks = norm(text).split()
    found: set[str] = set()
    for i, tok in enumerate(toks):
        pair = f"{tok} {toks[i + 1]}" if i + 1 < len(toks) else None
        if pair and (canon := _ALIAS_TERMS.get(pair) or canonical_category(pair)):
            found.add(canon)
            continue
        canon = _ALIAS_TERMS.get(tok) or canonical_category(tok)
        if canon:
            found.add(canon)
    if "t-shirt" in found and "shirt" in found and re.search(r"\bt[\s-]?shirt", (text or "").lower()):
        found.discard("shirt")
    return found


def _catalogue_signal(text: str, f: Filters) -> bool:
    """Does the message mention anything a search can use (type, size, colour, budget, the
    brand already asked for)? Used to tell a repeated request from gibberish."""
    if _categories_in(text) or size_in(text) or colour_in(text) or budget_in(text):
        return True
    return bool(f.brand and norm(f.brand) and norm(f.brand) in norm(text))


# ---- named products, comparison, keyword fallback ---------------------------------------

_STOP = frozenset({
    "the", "a", "an", "of", "for", "is", "it", "in", "on", "and", "or", "to", "me", "my", "you", "do",
    "have", "has", "with", "this", "that", "one", "which", "what", "how", "much", "price", "photo", "pic",
    "available", "size", "colour", "color", "show", "send", "any", "discount", "cheaper", "compare",
    "better", "vs", "between", "unda", "undi", "kavali", "entha", "rate", "item", "dress", "can", "get",
})


def _product_words(p: ProductFacts) -> set[str]:
    words = set(norm(" ".join(x for x in (p.title_en, p.title_te or "", p.brand or "", p.category or "") if x)).split())
    canon = canonical_category(p.category) if p.category else None
    if canon:
        words |= {canon} | {norm(a) for a in CATEGORY_ALIASES.get(canon, ())}
    return words


def _mentions(text: str, p: ProductFacts) -> int:
    """How strongly the text names this product: 100 for its full title, else shared words."""
    said = f" {norm(text)} "
    for title in (p.title_en, p.title_te):
        if title and f" {norm(title)} " in said:
            return 100
    toks = {w for w in norm(text).split() if len(w) >= 3 and w not in _STOP}
    words = _product_words(p) - set(norm(p.fabric or "").split())  # "is it cotton?" names no product
    score = len(toks & words)
    if score and _categories_in(text) and not any(
        _category_fits(p, c) for c in _categories_in(text)
    ):
        return 0  # names another clothing type
    return score


def _category_fits(p: ProductFacts, canon: str) -> bool:
    from app.whatsapp_catalogue import category_matches

    return category_matches(p, canon)


async def _named_products(text: str, state: DialogueState, catalogue: Catalogue) -> list[ProductFacts]:
    """Products the message names by title, brand or clothing type: first among this chat's
    results/refs/selection, then (one clear catalogue match per named type) in the catalogue."""
    ids = list(dict.fromkeys([*state.last_results, *(pid for r in state.refs for pid in r.p),
                              *([state.selected] if state.selected is not None else [])]))
    known = [p for p in (await _options(catalogue, ids)) if not p.archived]
    scored = [(score, p) for p in known if (score := _mentions(text, p)) > 0]
    out: list[ProductFacts] = []
    if scored:
        best = max(sc for sc, _ in scored)
        out = [p for sc, p in scored if sc == best]
    covered = {c for c in _categories_in(text) if any(_category_fits(p, c) for p in out)}
    for canon in sorted(_categories_in(text) - covered):
        hits = await catalogue.search(Filters(category=canon), 3)
        if len(hits) > 1:
            best = max(_mentions(text, p) for p in hits)
            hits = [p for p in hits if _mentions(text, p) == best]
        if len(hits) == 1 and hits[0].id not in {p.id for p in out}:
            out.append(hits[0])
    return out


async def _named_product(text: str, state: DialogueState, catalogue: Catalogue) -> ProductFacts | None:
    found = await _named_products(text, state, catalogue)
    return found[0] if len(found) == 1 else None


_COMPARE = re.compile(r"\b(compare|comparison|vs|versus|difference|cheaper|costlier|better|which)\b|తేడా|ఏది",
                      re.IGNORECASE)
_FABRIC_ASK = re.compile(r"\b(fabric|material|cloth|quality)\b|ఫ్యాబ్రిక్|మెటీరియల్", re.IGNORECASE)


async def _comparison(text: str, state: DialogueState, catalogue: Catalogue, lang: Language) -> DialogueOutput | None:
    """'Which is cheaper, the jersey or the hoodie?' / 'compare X and Y': one line from fresh
    facts when exactly two products resolve."""
    if not _COMPARE.search(text or ""):
        return None
    found = await _named_products(text, state, catalogue)
    if len(found) != 2:
        return None
    a, b = found
    pa = price(a) if a.price is not None else t("price_owner", lang)
    pb = price(b) if b.price is not None else t("price_owner", lang)
    na, nb = _pname(a, lang), _pname(b, lang)
    if a.price is not None and b.price is not None and a.price != b.price:
        cheap = na if a.price < b.price else nb
        line = t("compare_prices", lang, a=na, pa=pa, b=nb, pb=pb, cheaper=cheap)
    else:
        line = t("compare_prices_same", lang, a=na, pa=pa, b=nb, pb=pb)
    if _FABRIC_ASK.search(text):
        fa = a.fabric or t("fact_not_recorded", lang)
        fb = b.fabric or t("fact_not_recorded", lang)
        line += " " + t("compare_fabric", lang, a=na, fa=fa, b=nb, fb=fb)
    state.last_results, state.selected, state.selected_colour, state.pending = [a.id, b.id], None, None, None
    return _out(line, "assistant", state, "details", "rule", shown_product_ids=[a.id, b.id])


_BUDGET_WORDS = re.compile(
    r"(?:under|below|within|less than|upto|up to|lopu|lopala|lo|kinda|budget|₹|rs\.?)\s*₹?\s*(\d{2,6})"
    r"|(\d{2,6})\s*(?:lopu|lopala|lo|kinda|loపు|లోపు|rs|rupees|/-)",
    re.IGNORECASE,
)


def _keyword_patch(text: str) -> FilterPatch:
    """The model failed: take what the words plainly say (type, size, colour, budget)."""
    from app.whatsapp_interpreter import palette_colour

    patch = FilterPatch()
    cats = _categories_in(text)
    if len(cats) == 1:
        patch.category = TextPatch(op="set", value=next(iter(cats)))
    size = size_in(text)
    if size:
        patch.size = TextPatch(op="set", value=size)
    toks = norm(text).split()
    colour = None
    for i, tok in enumerate(toks):
        colour = palette_colour(tok) or (palette_colour(f"{tok} {toks[i + 1]}") if i + 1 < len(toks) else None)
        if colour:
            break
    colour = colour or colour_in(text)
    if colour:
        patch.colour = TextPatch(op="set", value=colour)
    m = _BUDGET_WORDS.search(text or "")
    amount = None
    if m:
        amount = int(m.group(1) or m.group(2))
    else:
        bare = [int(x) for x in re.findall(r"(?<![\d.])(\d{3,4})(?![\d.])", text or "")]
        amount = bare[0] if len(bare) == 1 else None
    if amount and amount >= 50:
        patch.budget = NumberPatch(op="set", value=float(amount))
    return patch


async def _fallback(
    inp: DialogueInput,
    original: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    quote_kind: str,
    quote_ids: list[int],
    error: str | None,
) -> DialogueOutput:
    """Model unavailable. In order: a short detail question about the product the text is about
    (never the selected one when another clothing type is named); a keyword search when the
    words name a type/size/colour/budget; else say so plainly."""
    text = inp.text or ""
    patch = _keyword_patch(text)
    hint = detail_topic_hint(text)
    target = None
    if quote_kind == "single":
        target = quote_ids[0]
    elif (named := await _named_product(text, original, catalogue)) is not None:
        target = named.id
    elif not _categories_in(text):
        target = original.selected if original.selected is not None else (
            original.last_results[0] if len(original.last_results) == 1 else None)
    plain = patch.size.op == patch.colour.op == patch.budget.op == "keep"
    if hint and target is not None and plain and len(norm(text).split()) <= 8:
        out = await _details(target, TurnAction(action="details", detail_topic=hint), inp,
                             original.model_copy(deep=True), catalogue, lang, "fallback")
        out.provider_error = error
        return out
    strong = patch.category.op == "set" or patch.budget.op == "set" or (
        patch.size.op == "set" and patch.colour.op == "set")
    if strong:  # a lone colour/size word ("zzzz blue") is too little to search on
        out = await _search(TurnAction(action="refine", filters=patch), inp, original.model_copy(deep=True),
                            original, catalogue, lang, "fallback")
        out.provider_error = error
        return out
    return _out(t("temporary_failure", lang), "assistant", original.model_copy(deep=True), "clarify", "fallback", provider_error=error)


_POLICY_WORDS: dict[str, re.Pattern[str]] = {
    "delivery": re.compile(r"\b(deliver\w*|courier|shipping|ship|parcel|home delivery)\b|డెలివరీ|పంపిస్తారా", re.I),
    "returns": re.compile(r"\b(return\w*|exchange\w*|refund\w*|replace\w*)\b|రిటర్న్|మార్చ", re.I),
    "payment": re.compile(r"\b(payment|pay|upi|gpay|phonepe|paytm|cash|card|cod)\b|పేమెంట్", re.I),
    "hours": re.compile(r"\b(timings?|hours|open|close|closing|opening)\b|సమయ", re.I),
    "location": re.compile(r"\b(address|location|where|ekkada|map)\b|అడ్రస్|ఎక్కడ", re.I),
    "discount": re.compile(r"\b(discount|offer|less|kam|thaggistara|taggistara)\b|డిస్కౌంట్|తగ్గి", re.I),
}


def _policy_topics(text: str, topic: str | None) -> list[str]:
    """Every policy topic one message asks about (the model picks only one)."""
    found = [k for k, rx in _POLICY_WORDS.items() if rx.search(text or "")]
    if topic and topic not in found:
        found.insert(0, topic)
    return found


def _multi_policy(topics: list[str], state: DialogueState, lang: Language, resolved_by: str) -> DialogueOutput:
    """'Do you deliver, and can I return it?': answer what is configured, then one combined
    owner offer for everything that isn't recorded."""
    parts: list[str] = []
    unknown: list[str] = []
    for topic in topics:
        info = _shop_info(topic, lang) if topic in ("location", "hours") else None
        if info:
            parts.append(info)
        else:
            unknown.append(t(f"topic_{topic}", lang))
    if unknown:
        joined = unknown[0] if len(unknown) == 1 else ", ".join(unknown[:-1]) + f" {t('and_word', lang)} " + unknown[-1]
        parts.append(t("policy_unknown", lang, topic=joined))
        state.pending = Pending(kind="owner_offer")
    else:
        state.pending = None
    return _out("\n".join(parts), "assistant", state, "policy", resolved_by)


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

    if inp.is_forwarded and name in ("unrelated", "clarify", "policy", "details", "select"):
        named = await _named_product(inp.text, state, catalogue)
        if named is not None and named.price is not None and named.available():
            state.pending = Pending(kind="owner_offer")
            return _out(t("forwarded_price", lang, name=_pname(named, lang), price=price(named)), "assistant",
                        state, "policy", resolved_by, shown_product_ids=[named.id])
    if name == "greeting":
        return _out(t("greeting_active", lang), "assistant", unchanged, name, resolved_by)
    if name == "thanks":
        key = "ack" if is_acknowledgement(inp.text) or norm(inp.text) in {"sorry", "sry"} else "thanks"
        return _out(t(key, lang), "assistant", unchanged, name, resolved_by)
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
        previous = state.service
        incoming = action.service.model_dump()
        if previous is not None and action.service.kind and previous.kind and action.service.kind != previous.kind:
            # printing after a tailoring enquiry is a new enquiry: never carry its size/date/count
            for f in ("sizes", "date", "quantity", "design"):
                if incoming.get(f) is not None and incoming[f] == getattr(previous, f):
                    incoming[f] = None
            previous = None
        merged = (previous or ServiceFields()).model_dump()
        merged.update({k: v for k, v in incoming.items() if v is not None})
        service = ServiceFields.model_validate(merged)
        state.service = service
        if previous is not None and service == previous and original.service is not None:
            # Nothing new ("entha avtundi"): don't repeat the same question; offer the owner.
            state.pending = Pending(kind="owner_offer")
            return _out(t("service_no_new", lang), "assistant", state, name, resolved_by)
        state.pending = Pending(kind="service")
        reply = render_service(state.service, lang)
        other = _other_service_kind(inp.text, state.service.kind)
        if other:
            reply += " " + t("service_also_noted", lang, kind=t(f"service_kind_{other}", lang))
        return _out(reply, "assistant", state, name, resolved_by)
    if name == "policy":
        selected = await _named_product(inp.text, state, catalogue) if action.policy_topic == "discount" else None
        if selected is None and state.selected is not None:
            selected = (await _facts(catalogue, [state.selected])).get(state.selected)
        topics = _policy_topics(inp.text, action.policy_topic)
        if len(topics) > 1:
            return _multi_policy(topics, state, lang, resolved_by)
        shown = [selected.id] if action.policy_topic == "discount" and selected and selected.price is not None else []
        if action.policy_topic in ("location", "hours"):
            info = _shop_info(action.policy_topic, lang)
            if info:
                state.pending = None
                return _out(info, "assistant", state, name, resolved_by)
        state.pending = Pending(kind="owner_offer")
        return _out(render_policy(action.policy_topic, selected, lang), "assistant", state, name, resolved_by,
                    shown_product_ids=shown)
    return _out(t("clarify_unclear", lang), "assistant", unchanged, "clarify", resolved_by)


def _category_label(category: str, lang: Language) -> str:
    from app.whatsapp_replies import CATEGORY_TE

    canon = canonical_category(category) or category
    return CATEGORY_TE.get(canon, canon) if lang == "te" else canon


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
    if patch.all_keep() and not (not state.filters.is_empty() and _catalogue_signal(inp.text, state.filters)):
        # Gibberish guard: nothing usable was said; keep everything as it was. A message that
        # only repeats the current request ("shirt M size 300 lopu" again) searches again.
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
        reply = _with_forward_note(render_results(hits, filters, lang, photos=bool(images),
                                                  known=_said_filters(filters, inp)), inp, lang)
        return _out(reply, "assistant", state, action.action, resolved_by, shown_product_ids=ids, images=images)

    plain = await _plain_availability(action, patch, inp, original, catalogue, lang, resolved_by)
    if plain is not None:
        return plain
    changed = {f for f in FILTER_FIELDS if getattr(patch, f).op != "keep"}
    if changed == {"budget"} and patch.budget.op == "set" and _CHEAPER.search(inp.text or "") and original.last_results:
        # "cheaper?" when nothing cheaper exists: say so; keep the previous request as it was.
        kind = _category_label(previous.category, lang) if previous.category else t("item_noun", lang)
        return _out(t("cheapest_already", lang, kind=kind), "assistant", original.model_copy(deep=True), "search",
                    resolved_by)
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


def _said_filters(f: Filters, inp: DialogueInput) -> Filters:
    """Filters plus a size/colour the customer gave in this or their previous message, so the
    reply never asks for it again ("I need 2XL in teal")."""
    previous = next((h.text for h in reversed(inp.history) if h.role == "customer"), "")
    size = f.size or size_in(inp.text) or size_in(previous)
    colour = f.colour or colour_in(inp.text) or colour_in(previous)
    return f.model_copy(update={"size": size, "colour": colour})


_ONLY_SIZE_COLOUR = frozenset({"size", "colour"})


async def _plain_availability(
    action: TurnAction,
    patch: FilterPatch,
    inp: DialogueInput,
    original: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    resolved_by: str,
) -> DialogueOutput | None:
    """'M size unda?' / 'black undaa' about the product in view, when it has no such size or
    colour: answer plainly ("M ledu — XL matrame undi") instead of a relax question. Filters,
    results and selection stay as they were."""
    target = original.selected if original.selected is not None else (
        original.last_results[0] if len(original.last_results) == 1 else None)
    if target is None or action.new_request:
        return None
    changed = {f for f in FILTER_FIELDS if getattr(patch, f).op != "keep"}
    if not changed or not changed <= _ONLY_SIZE_COLOUR:
        return None
    if detail_topic_hint(inp.text) not in ("availability", "sizes", "colours"):
        return None
    size = patch.size.value if patch.size.op == "set" else None
    colour = patch.colour.value if patch.colour.op == "set" and patch.colour.value in COLOUR_INFO else None
    found = await catalogue.get([target])
    if not found or not found[0].available():
        return None
    reply = render_details(found[0], "availability", lang, size=size, colour=colour)
    return _out(_with_forward_note(reply, inp, lang), "assistant", original.model_copy(deep=True), "details",
                resolved_by, shown_product_ids=[found[0].id])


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

    # 3a. a product the customer's own words name ("photo of the formal shirt") beats a stale
    # selection
    if target is None and quote_kind == "none" and ref.kind in ("none", "this", "name"):
        named = await _named_product(inp.text, state, catalogue)
        if named is not None:
            target = named.id

    # 3b. a name matching exactly one shown label/title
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
    colour = action.filters.colour.value if action.filters.colour.op == "set" else None
    if topic in ("availability", "sizes", "colours", "general"):
        size = size or size_in(inp.text)
        colour = colour or colour_in(inp.text)
        if (size or colour) and topic == "general":
            topic = "availability"
    if colour not in COLOUR_INFO:
        colour = None
    reply = _with_forward_note(render_details(p, topic, lang, size=size, colour=colour), inp, lang)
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
