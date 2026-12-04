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

import logging
import re
from contextvars import ContextVar
from dataclasses import replace as _replace
from typing import Any

from app.palette import COLOUR_INFO, normalize_size, size_sort
from app.whatsapp_catalogue import (
    CATEGORY_ALIASES,
    canonical_category,
    diagnose_no_match,
    short_item,
    shortlist,
    style_in,
)
from app.whatsapp_checker import check_reply
from app.whatsapp_interpreter import sanitize
from app.whatsapp_planner import sanitize_plan
from app.whatsapp_replies import (
    colour_name,
    has_photo,
    label,
    price,
    render_bargain,
    render_clarify,
    render_details,
    render_no_match,
    render_order_status,
    render_policy,
    render_results,
    render_service,
    t,
)
from app.whatsapp_rules import (
    _QTY_FILLER,
    _QTY_WORDS,
    _bare_media,
    bargain_request,
    both_request,
    browse_clears,
    browse_request,
    browse_unknown_tokens,
    budget_in,
    caption_parts,
    cheapest_question,
    colour_in,
    detail_topic_hint,
    fit_complaint,
    greeting_or_thanks,
    is_acknowledgement,
    is_affirmative,
    is_caption,
    is_closing,
    is_negative,
    is_owner_request,
    media_kind,
    mentions_language,
    norm,
    number_answer,
    order_intent,
    order_status_question,
    parse_language,
    parse_position,
    photo_yes,
    quantity_in,
    resolve_quote,
    restock_request,
    resume_choice,
    rule_action,
    size_in,
    split_language,
    sunday_question,
)
from app.whatsapp_types import (
    FILTER_FIELDS,
    ActionName,
    Catalogue,
    DeliveryRef,
    DialogueInput,
    DialogueOutput,
    DialogueState,
    Expect,
    FilterPatch,
    Filters,
    Interpreter,
    InterpretRequest,
    InterpretResult,
    Language,
    NumberPatch,
    OutgoingImage,
    Pending,
    Planner,
    PlanOutcome,
    PlanRequest,
    ProductFacts,
    Reference,
    ServiceFields,
    Step,
    TextPatch,
    TurnAction,
)

_plan_log = logging.getLogger("whatsapp.plan")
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


# ---- customer requests ("leads") for the owner: built from catalogue facts and the customer's own
# stated choices only, never from model text.


def _lead(
    kind: str,
    p: ProductFacts | None = None,
    *,
    colour: str | None = None,
    size: str | None = None,
    note: str | None = None,
    quantity: int = 1,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "product_id": p.id if p is not None else None,
        "colour_key": colour if colour and colour != "untagged" and colour in COLOUR_INFO else None,
        "size_label": (normalize_size(size) or None) if size else None,
        "price": p.price if p is not None else None,
        "quantity": max(1, min(int(quantity or 1), 999)),
        "note": note[:500] if note else None,
    }


def _interest(p: ProductFacts, colour: str | None = None, size: str | None = None) -> dict[str, Any]:
    """Interest in one product; a colour/size is kept only when that variant is in stock."""
    if colour and not p.available(None, colour):
        colour = None
    if size and not p.available(size, colour):
        size = None
    return _lead("interest", p, colour=colour, size=size)


def service_summary(service: ServiceFields | None) -> str | None:
    """'Printing; design: school logo; quantity: 50; sizes: 20 M, 20 L; date: before 15th; notes: ...'
    (English labels; the values are the customer's own words)."""
    if service is None:
        return None
    parts: list[str] = []
    if service.kind:
        parts.append(service.kind.capitalize())
    for name in ("design", "quantity", "sizes", "date"):
        value = getattr(service, name)
        if value:
            parts.append(f"{name}: {value}")
    if service.notes:
        parts.append("notes: " + "; ".join(service.notes[-3:]))
    return "; ".join(parts) or None


def _service_lead(service: ServiceFields | None) -> dict[str, Any] | None:
    note = service_summary(service)
    return _lead("service", note=note) if note else None


def _with_complete_service(out: DialogueOutput) -> DialogueOutput:
    """A service summary with every field known is a request for the owner."""
    s = out.state.service
    if s is not None and s.kind and _service_missing(s) is None:
        lead = _service_lead(s)
        if lead is not None and lead not in out.leads:
            out.leads.append(lead)
    return out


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


def _engine() -> str:
    """WHATSAPP_ENGINE ("v3" or "v2"); v3 when unset or unreadable. Tests patch this."""
    try:
        from app.config import get_settings

        value = str(getattr(get_settings(), "whatsapp_engine", "v3") or "v3").strip().lower()
    except Exception:  # noqa: BLE001 - settings must never break a turn
        value = "v3"
    return value if value in ("v2", "v3") else "v3"


# The v3 planner for the turn being handled (None = v2). A context variable, so the language and
# choice stages' follow-up enquiry (which runs the assistant stage) uses the same engine.
_PLANNER: ContextVar[Planner | None] = ContextVar("whatsapp_planner", default=None)


async def handle_turn(
    inp: DialogueInput, catalogue: Catalogue, interpret: Interpreter, planner: Planner | None = None
) -> DialogueOutput:
    """One customer turn. With `planner` and WHATSAPP_ENGINE=v3 the assistant stage uses the v3
    planner path; otherwise (and always for idle/language/choice/human) the v2 path."""
    token = _PLANNER.set(planner if planner is not None and _engine() == "v3" else None)
    try:
        return await _handle_turn(inp, catalogue, interpret)
    finally:
        _PLANNER.reset(token)


async def _handle_turn(inp: DialogueInput, catalogue: Catalogue, interpret: Interpreter) -> DialogueOutput:
    if inp.stage != "human" and order_status_question(inp.text):
        return _order_status(inp)
    if inp.stage == "idle":
        if inp.returning and inp.state.language:
            return await _welcome_back(inp, catalogue)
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


# --------------------------------------------------------------------------- 1b. follow-ups
# Order status (any stage), a returning customer ("continue or start new?"), the quantity asked
# before an order summary, and "white 32 kavali" against the results on screen.


def _order_status(inp: DialogueInput) -> DialogueOutput:
    """"naa order emaindi" / "where is my order": the customer's own requests, from the adapter's
    facts only (never invented). The stage's own question follows so onboarding still works."""
    rows = [r for r in inp.customer_requests if isinstance(r, dict) and r.get("kind") in ("order", "service")]
    if inp.stage == "idle" and not (inp.returning and inp.state.language):
        lang = _default_language(inp.text)
        state = DialogueState(pending=Pending(kind="language"))
        return _out(f"{render_order_status(rows, lang)}\n{_welcome()}", "language", state, "policy", "rule")
    state = inp.state.model_copy(deep=True)
    lang = _lang(state, inp.text)
    reply = render_order_status(rows, lang)
    if inp.stage == "language":
        return _out(f"{reply}\n{t('language_again', 'en')}", "language", state, "policy", "rule")
    if inp.stage == "choice":
        return _out(f"{reply}\n{t('choice_again', lang)}", "choice", state, "policy", "rule")
    state.pending, state.expect = None, None
    if inp.stage == "idle":
        state.pending_enquiry = None
    if rows:
        reply += "\n" + t("anything_else", lang)
    return _out(reply, "assistant", state, "policy", "rule")


async def _resume_summary(state: DialogueState, catalogue: Catalogue, lang: Language) -> str | None:
    """Where we left off: the selected product's name, else the search ("shorts under ₹400")."""
    from app.whatsapp_replies import _filter_summary

    if state.selected is not None:
        p = (await _facts(catalogue, [state.selected])).get(state.selected)
        if p is not None and not p.archived:
            return _pname(p, lang)
    if not state.filters.is_empty():
        return _filter_summary(state.filters, lang)
    if state.last_results:
        p = (await _facts(catalogue, [state.last_results[0]])).get(state.last_results[0])
        if p is not None and not p.archived:
            return _pname(p, lang)
    return None


async def _welcome_back(inp: DialogueInput, catalogue: Catalogue) -> DialogueOutput:
    """A returning customer (quiet 10+ min, context kept): never re-ask the language. Ask
    "continue or start new?" in their language, keeping their message (and any quote) for the
    answer. A quoted/named product is mentioned, but the choice is still asked."""
    state = inp.state.model_copy(deep=True)
    lang: Language = state.language or _default_language(inp.text)
    text = inp.text or ""
    state.pending_enquiry, state.expect, state.pending = None, None, None
    if is_owner_request(text) or _asks_for_number(text):
        return _handover(state, lang)
    phone = _phone_answer(text, lang)
    if phone:
        return _out(phone, "assistant", state, "policy", "rule")
    about: ProductFacts | None = None
    quote_kind, quote_ids = await _resolve_quote(inp, state, catalogue)
    if quote_kind == "single":
        about = (await _facts(catalogue, quote_ids[:1])).get(quote_ids[0])
    else:
        named = await _named_products(text, state, catalogue)
        about = named[0] if len(named) == 1 else None
    if about is not None and about.archived:
        about = None
    summary = await _resume_summary(state, catalogue, lang)
    reply = t("welcome_back", lang, summary=summary) if summary else t("welcome_back_plain", lang)
    if about is not None:
        reply = f"{t('welcome_back_product', lang, name=_pname(about, lang))}\n{reply}"
    _keep_enquiry(state, text)
    state.pending = Pending(kind="resume", reply_to=(inp.reply_to_id or None),
                            quoted=(inp.quoted_text or "")[:300] or None)
    return _out(reply, "assistant", state, "greeting", "rule",
                shown_product_ids=[about.id] if about is not None else [])


async def _resume_answer(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, interpret: Interpreter
) -> DialogueOutput | None:
    """The answer to "1 — Continue, 2 — New". Anything else: the old context continues and this
    message is answered normally (None, with the question dropped)."""
    pending = state.pending
    assert pending is not None
    lang = _lang(state, inp.text)
    enquiry = (state.pending_enquiry or "").strip()
    state.pending, state.pending_enquiry, state.expect = None, None, None
    choice = resume_choice(inp.text)
    if choice == "new":
        fresh = DialogueState(language=state.language, refs=list(state.refs))
        if enquiry and not (pending.reply_to or pending.quoted) and _categories_in(enquiry):
            # "naku shorts kavali" + "kotha": search that on a clean slate.
            follow = DialogueInput(text=enquiry[:500], stage="assistant", state=fresh, history=inp.history)
            return await _assistant(follow, fresh, catalogue, interpret)
        return _out(t("open_question", lang), "assistant", fresh, "assistant_choice", "rule")
    if choice == "continue":
        if enquiry:
            follow = DialogueInput(text=enquiry[:500], stage="assistant", state=state, history=inp.history,
                                   reply_to_id=pending.reply_to, quoted_text=pending.quoted)
            return await _assistant(follow, state, catalogue, interpret)
        shown: list[int] = []
        if pending.reply_to or pending.quoted:
            probe = DialogueInput(text="", stage="assistant", state=state, reply_to_id=pending.reply_to,
                                  quoted_text=pending.quoted)
            kind, ids = await _resolve_quote(probe, state, catalogue)
            if kind == "single":
                state.selected, shown = ids[0], ids[:1]
        return _out(t("resume_continue", lang), "assistant", state, "assistant_choice", "rule",
                    shown_product_ids=shown)
    return None


async def _quantity_answer(
    text: str, state: DialogueState, catalogue: Catalogue, lang: Language
) -> DialogueOutput | None:
    """The answer to "Enni kavali?": a count ("2", "rendu", "2 pieces", "x2"), "haa" = one.
    A size or colour said now ("L", "M size 10 quantity", "blue") changes the order's variant:
    with a count it summarises, without one it asks the quantity again for the new variant."""
    pending = state.pending
    if pending is None or pending.kind != "quantity" or state.selected is None:
        return None
    if is_closing(text):
        new = state.model_copy(deep=True)
        new.pending, new.expect = None, None
        return _out(t("thanks", lang), "assistant", new, "thanks", "rule")
    slots = _slot_words(text, answer=True)
    if slots is not None and (slots[0] or slots[1]):
        size, colour, qty = slots
        return await _purchase_finish(state, catalogue, lang, state.selected, size=size or pending.size,
                                      colour=colour or state.selected_colour, quantity=qty)
    if is_negative(text):
        new = state.model_copy(deep=True)
        new.pending = None
        return _out(t("ack", lang), "assistant", new, "thanks", "rule")
    qty = quantity_in(text, answer=True)
    if qty is None and (is_affirmative(text) or is_acknowledgement(text)):
        qty = 1
    if qty is None:
        return None
    colour = state.selected_colour
    return await _purchase_finish(state, catalogue, lang, state.selected, size=pending.size, colour=colour,
                                  quantity=qty)


_PICK_WANT = frozenset({"kavali", "kaavali", "kavalandi", "want", "need", "కావాలి"})
_PICK_FILLER = frozenset({"kavali", "kaavali", "kavalandi", "want", "need", "i", "naku", "naaku", "lo", "in", "size",
                          "saiju", "one", "andi", "please", "pls", "idi", "the", "a", "ok", "okay", "colour", "color",
                          "కావాలి", "సైజు", "నాకు", "లో", "రంగు"})


def _colour_size_said(text: str) -> tuple[str, str] | None:
    """"White 32 kavali" / "black M kavali": a colour, a size and a want-word, nothing else
    (a bare "blue XL" stays a search refinement)."""
    toks = norm(text).split()
    if not toks or len(toks) > 6 or not any(w in _PICK_WANT for w in toks):
        return None
    colour = colour_in(text)
    if not colour or colour == "untagged":
        return None
    size = size_in(text)
    if size is None:
        nums = [w for w in toks if w.isdigit() and 22 <= int(w) <= 48]
        size = nums[0] if len(nums) == 1 else None
    if size is None:
        return None
    info = COLOUR_INFO.get(colour) or ("", "")
    colour_words = set(norm(f"{colour} {info[0]} {info[1]}").split())
    for w in toks:
        if w in _PICK_FILLER or w in colour_words or w == size.lower() or size_in(w) or colour_in(w):
            continue
        return None
    return colour, size


async def _colour_size_pick(
    text: str, state: DialogueState, catalogue: Catalogue, lang: Language
) -> DialogueOutput | None:
    """After a result list, "White 32 kavali": exactly one shown product has that colour+size in
    stock -> select it and continue the order; several -> ask which; none -> say plainly which
    colours/sizes these do have."""
    said = _colour_size_said(text)
    if said is None:
        return None
    ids = list(state.last_results) or ([state.selected] if state.selected is not None else [])
    if not ids:
        return None
    colour, size = said
    products = [p for p in await _options(catalogue, ids) if not p.archived]
    if not products:
        return None
    fits = [p for p in products if p.available(size, colour)]
    if len(fits) == 1:
        return await _purchase_start(state, catalogue, lang, "single", [fits[0].id], size=size, colour=colour,
                                     quantity=quantity_in(text))
    if len(fits) > 1:
        return await _clarify_reference([p.id for p in fits][:3], state, catalogue, lang, "rule")
    from app.whatsapp_replies import _sizes as fmt_sizes

    have: list[str] = []
    for p in products[:3]:
        stock = [f"{colour_name(v.colour_key, lang)} ({fmt_sizes([s for s, _ in v.sizes])})"
                 for v in p.available() if v.colour_key != "untagged"]
        if not stock:
            sizes = sorted({s for v in p.available() for s, _ in v.sizes})
            stock = [fmt_sizes(sizes)] if sizes else []
        if stock:
            have.append(f"{_pname(p, lang)}: {', '.join(stock)}")
    want = f"{colour_name(colour, lang)}, {t('order_size', lang, value=normalize_size(size) or size)}"
    new = state.model_copy(deep=True)
    new.pending = None
    if not have:
        return _out(t("no_longer_available", lang, name=_joined([_pname(p, lang) for p in products])),
                    "assistant", new, "details", "rule", shown_product_ids=[p.id for p in products])
    return _out(t("pick_none", lang, want=want, have="; ".join(have)), "assistant", new, "details", "rule",
                shown_product_ids=[p.id for p in products[:3]])


async def _followups(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, interpret: Interpreter
) -> DialogueOutput | None:
    """Deterministic follow-ups shared by the v2 and v3 assistant turns."""
    text = inp.text or ""
    pending = state.pending
    if pending is not None and pending.kind == "resume":
        out = await _resume_answer(inp, state, catalogue, interpret)
        if out is not None:
            return out
        pending = None
    lang = _lang(state, text)
    if pending is not None and pending.kind == "quantity":
        out = await _quantity_answer(text, state, catalogue, lang)
        if out is not None:
            return out
    if (inp.reply_to_id or inp.quoted_text) or _service_open(state):
        return None
    if pending is not None and pending.kind in ("owner_offer", "quantity", "service"):
        return None
    return await _colour_size_pick(text, state, catalogue, lang)


# --------------------------------------------------------------------------- 2. language


def _choose_language(state: DialogueState, lang: Language, resolved_by: str, provider_error: str | None) -> DialogueOutput:
    state.language = lang
    state.pending = Pending(kind="choice")
    return _out(t("choice", lang), "choice", state, "language_choice", resolved_by, provider_error=provider_error)


async def _language_chosen(
    inp: DialogueInput,
    state: DialogueState,
    lang: Language,
    catalogue: Catalogue,
    interpret: Interpreter,
    resolved_by: str,
    provider_error: str | None,
) -> DialogueOutput:
    """The first message must always be answered: with an enquiry kept from before the
    language choice, skip the assistant/owner menu and answer it at once, after one short
    line saying how to reach the owner. Without one, show the menu."""
    enquiry = (state.pending_enquiry or "").strip()
    if not enquiry:
        return _choose_language(state, lang, resolved_by, provider_error)
    state.language = lang
    state.pending_enquiry = None
    state.pending = None
    follow = DialogueInput(text=enquiry[:500], stage="assistant", state=state, history=inp.history,
                           is_forwarded=inp.is_forwarded)
    out = await _assistant(follow, state, catalogue, interpret)
    hint = t("owner_hint", lang)
    out.reply = f"{hint}\n{out.reply}" if out.reply else hint
    if out.provider_error is None:
        out.provider_error = provider_error
    return out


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
    split = split_language(text) if action is None else None
    if split is not None:
        # "English lo cheppu, shirt unda?": the language, and the rest is the enquiry.
        _keep_enquiry(state, split[1])
        return await _language_chosen(inp, state, split[0], catalogue, interpret, "rule", None)
    if action is None and not telugu and norm(text):
        result = await _ask_model(inp, state, "language", catalogue, interpret)
        action, provider_error = result.action, result.error
        resolved_by = "model" if action else "fallback"

    if action is not None and action.action == "owner_choice":
        return _handover(state, _default_language(text, state.pending_enquiry), resolved_by, provider_error=provider_error)
    if action is not None and action.action == "language_choice" and action.language:
        if resolved_by == "rule" or mentions_language(text):
            if resolved_by != "rule" and _shopping_patch(action.filters):
                _keep_enquiry(state, text)  # "Telugu, blue hoodie" (a bare choice is caught by the rules)
            return await _language_chosen(inp, state, action.language, catalogue, interpret, resolved_by,
                                          provider_error)
        action = None  # "shirt" is not a language choice: keep it as the enquiry below
    # Every other text (not a greeting/thanks) is the customer's first enquiry: never lose it.
    if action is None or action.action not in ("greeting", "thanks"):
        _keep_enquiry(state, text)
    if telugu and (action is None or action.action != "language_choice"):
        # Telugu script that names no other language: they read Telugu.
        return await _language_chosen(inp, state, "te", catalogue, interpret, resolved_by, provider_error)

    asks = (state.pending.asks if state.pending and state.pending.kind == "language" else 0) + 1
    if asks < LANGUAGE_ASKS:
        state.pending = Pending(kind="language", asks=asks)
        return _out(t("language_again", "en"), "language", state, "language_choice", resolved_by, provider_error=provider_error)
    return await _language_chosen(inp, state, _onboarding_default(text, state.pending_enquiry), catalogue, interpret,
                                  resolved_by, provider_error)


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
    planner = _PLANNER.get()
    out = await _followups(inp, state, catalogue, interpret)
    if out is None and planner is not None:
        out = await _assistant_v3(inp, state, catalogue, interpret, planner)
    elif out is None:
        out = await _assistant_turn(inp, state, catalogue, interpret)
    if carried is not None and out.state.pending is carried:
        out.state.pending = None  # a branch that set nothing new keeps no stale question
    if planner is not None:
        _sync_expect(out)
    return out


async def _assistant_turn(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, interpret: Interpreter
) -> DialogueOutput:
    original = state.model_copy(deep=True)
    original.pending = None  # "unchanged" replies still drop the old pending question
    text = inp.text or ""
    lang = _lang(state, text)

    # "ippudu English lo cheppu, any discount on this?": switch, then answer the rest.
    split = split_language(text) if parse_language(text, "assistant") is None else None
    if split is not None:
        lang, text = split
        state.language = original.language = lang
        inp = _replace(inp, text=text)

    # Quote resolution first (it also informs the model).
    quote_kind, quote_ids = await _resolve_quote(inp, state, catalogue)
    probe = DialogueInput(text=text, stage="assistant", state=state, history=inp.history,
                          reply_to_id=inp.reply_to_id, quoted_text=inp.quoted_text, is_forwarded=inp.is_forwarded)

    info = _shop_questions(text, original, lang)
    if info is not None:
        return info
    phone = _phone_answer(text, lang)
    if phone:
        return _out(phone, "assistant", original.model_copy(deep=True), "policy", "rule")
    if _asks_for_number(text):
        return _handover(original.model_copy(deep=True), lang)

    service_open = _service_open(state)
    if service_open:
        out = _service_answer(text, state, lang)
        if out is not None:
            return out

    if order_intent(text):
        out = await _order(text, state, catalogue, lang, quote_kind, quote_ids)
        if out is not None:
            return out

    early = await _pending_answer(inp, state, catalogue, lang)
    if early is not None:
        return early

    if not service_open:
        for step in (_bargain, _restock, _fit, _negation):
            out = await step(text, state, catalogue, lang, quote_kind, quote_ids)
            if out is not None:
                return out

    compared = await _comparison(text, state, catalogue, lang)
    if compared is not None:
        return compared
    shown = await _over_shown(text, state, catalogue, lang)
    if shown is not None:
        return shown
    cheaper = await _cheaper_than(text, state, original, catalogue, lang)
    if cheaper is not None:
        return cheaper
    action = rule_action(probe) or await _cheaper_action(text, state, catalogue)
    if action is None and not service_open:
        browse = await _browse_request(text, state, catalogue, lang)
        if browse is not None:
            return browse
    resolved_by = "rule"
    provider_error = None
    if action is None:
        result = await _ask_model(probe, state, "assistant", catalogue, interpret, quote_ids)
        action, provider_error = result.action, result.error
        resolved_by = "model"
        if action is None:
            if service_open and not _shopping_switch(text):
                out = _service_note(text, state, lang, "fallback")
                out.provider_error = provider_error
                return out
            return await _fallback(inp, original, catalogue, lang, quote_kind, quote_ids, provider_error)

    if (
        action.action == "owner_choice"
        and state.service is not None
        and state.pending is not None
        and state.pending.kind in ("owner_offer", "service")
    ):
        return _service_handover(original.model_copy(deep=True), lang, resolved_by)
    if service_open and action.action in ("search", "refine", "details", "select", "clarify", "unrelated") \
            and not _shopping_switch(text):
        # An open service enquiry has priority: "20 M, 20 L" is its sizes, not a stock search.
        out = _service_note(text, state, lang, resolved_by)
        out.provider_error = provider_error
        return out

    out = await _dispatch(action, inp, state, original, catalogue, lang, quote_kind, quote_ids, resolved_by)
    out.provider_error = provider_error
    return out


async def _resolve_quote(inp: DialogueInput, state: DialogueState, catalogue: Catalogue) -> tuple[str, list[int]]:
    """The products a quoted message points at: the delivered reference, else the quoted text
    or photo caption ("Printed Men Trunk (blue) ₹86") matched to this chat's products by title,
    else, for a caption, to the catalogue shortlist for the caption's title. Equal titles are
    told apart by the caption's ₹ amount and colour."""
    if not (inp.reply_to_id or inp.quoted_text):
        return "none", []
    ids = list(state.last_results) + [pid for ref in state.refs for pid in ref.p]
    facts = await _facts(catalogue, ids)

    def call(known: dict[int, ProductFacts], extra: list[int]) -> tuple[str, list[int]]:
        titles = {pid: [x for x in (p.title_en, p.title_te) if x] for pid, p in known.items()}
        prices = {pid: (float(p.price) if p.price is not None else None) for pid, p in known.items()}
        colours: dict[int, list[str]] = {}
        for pid, p in known.items():
            names: list[str] = []
            for v in p.variants:
                info = COLOUR_INFO.get(v.colour_key)
                names.append(v.colour_key)
                if info:
                    names.extend([info[0], info[1]])
            colours[pid] = names
        return resolve_quote(state, inp.reply_to_id, inp.quoted_text, titles, prices=prices, colours=colours,
                             extra_ids=extra)

    kind, qids = call(facts, [])
    if kind in ("none", "unknown") and inp.quoted_text and is_caption(inp.quoted_text):
        title = caption_parts(inp.quoted_text)[0].rstrip(".…").strip()
        if title:
            try:
                more = await shortlist(catalogue, title, state, limit=20)
            except Exception:  # noqa: BLE001 - a fallback lookup must never break the turn
                more = []
            extra = [p for p in more if p.id not in facts]
            if extra:
                kind, qids = call({**facts, **{p.id: p for p in extra}}, [p.id for p in extra])
    return kind, qids


# ---- shop questions ---------------------------------------------------------------------


def _shop_topics(text: str) -> list[str]:
    try:
        from app.whatsapp_notes import shop_topics
    except Exception:  # noqa: BLE001
        return []
    try:
        return list(shop_topics(text))
    except Exception:  # noqa: BLE001
        return []


def _shop_multi(text: str, lang: Language) -> str | None:
    """Every configured shop fact the text asks about (whatsapp_notes). Tests patch this."""
    try:
        from app.whatsapp_notes import shop_info_multi
    except Exception:  # noqa: BLE001
        return None
    try:
        return shop_info_multi(text, lang)
    except Exception:  # noqa: BLE001
        return None


def _shop_questions(
    text: str, original: DialogueState, lang: Language, min_topics: int = 2
) -> DialogueOutput | None:
    """'address and phone', 'timings and address', 'phone number ivvandi. aadivaram open aa?':
    answer every part. Sunday/holiday questions get the hours plus "owner confirms"."""
    if len(norm(text).split()) > 14:
        return None
    topics = _shop_topics(text)
    asked = [tp for tp in topics if tp in ("location", "hours", "phone")]
    sunday = bool(asked) and ("sunday" in topics or sunday_question(text))
    if not asked or (len(asked) < min_topics and not sunday) or _SERVICE_ASK.search(text) and _service_kind_said(text):
        return None
    state = original.model_copy(deep=True)
    info = _shop_multi(text, lang)
    parts = [info] if info else []
    answered = info is not None and "sunday" in topics
    unknown = [tp for tp in topics if tp in ("location", "hours", "phone") and not _shop_info(tp, lang)]
    if unknown:
        names = [t(f"topic_{tp}", lang) for tp in unknown]
        joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" {t('and_word', lang)} " + names[-1]
        parts.append(t("policy_unknown", lang, topic=joined))
    if sunday and not answered:
        parts.append(t("sunday_owner", lang))
    state.pending = Pending(kind="owner_offer") if unknown or sunday else None
    return _out("\n".join(parts), "assistant", state, "policy", "rule")


# ---- service enquiries ------------------------------------------------------------------


def _service_open(state: DialogueState) -> bool:
    """A service enquiry is open while our last question was about it (its next field, or the
    offer to pass it to the owner)."""
    return state.service is not None and state.pending is not None and state.pending.kind in ("service", "owner_offer")


_SHOP_SWITCH = re.compile(
    r"\b(unda|undaa|undha|available|stock|chupinch\w*|chupi\w*|show|readymade|ready made|buy|kontanu)\b"
    r"|ఉందా|చూపించ|స్టాక్",
    re.IGNORECASE,
)


def _shopping_switch(text: str) -> bool:
    """The customer clearly turned to shopping ("hoodie unda?", "shirts chupinchu") rather than
    adding to the service enquiry ("50 షర్ట్ లు", "sizes: 20 M, 20 L")."""
    if browse_request(text):
        return True
    if re.search(r"\d", text or "") or _DESIGN.search(text or ""):
        return False
    return bool(_categories_in(text)) and bool(_SHOP_SWITCH.search(text or ""))


_DESIGN = re.compile(
    r"\b(logo|design|desgin|name|peru|print|printing|photo|picture|text|letters|emblem|badge|embroider\w*|"
    r"school|college|company|team|font|colour|color|model|style|pattern)\b|లోగో|డిజైన్|పేరు|బొమ్మ|ప్రింట్|స్కూల్|కాలేజ్",
    re.IGNORECASE,
)
_DATE = re.compile(
    r"\b(before|by|on|till|until|within|lopu|lopala|varaku|monday|tuesday|wednesday|thursday|friday|saturday|"
    r"sunday|tomorrow|repu|ellundi|next week|this week|week|weeks|days|month|date|tariku|jan\w*|feb\w*|mar\w*|"
    r"apr\w*|may|jun\w*|jul\w*|aug\w*|sep\w*|oct\w*|nov\w*|dec\w*|\d{1,2}(st|nd|rd|th))\b"
    r"|రేపు|ఎల్లుండి|వారం|తేదీ|లోపు|వరకు|రోజుల",
    re.IGNORECASE,
)
_SAMPLE = re.compile(r"\b(sample|old piece|model piece|measurement\w*|kolath\w*)\b|శాంపిల్|కొలత", re.IGNORECASE)
_SIZE_TOKENS = frozenset({"xxs", "xs", "s", "m", "l", "xl", "xxl", "2xl", "3xl", "xxxl", "4xl", "small", "medium",
                          "large"})


def _size_clause(clause: str) -> bool:
    toks = norm(clause).split()
    sizes = [x for x in toks if x in _SIZE_TOKENS]
    if not sizes:
        return False
    return len(sizes) >= 2 or any(x in ("size", "sizes", "సైజు", "సైజులు") for x in toks) or any(
        x.isdigit() for x in toks) or len(toks) <= 2


def _service_facts(text: str, service: ServiceFields) -> dict[str, Any]:
    """What a service message adds, clause by clause: sizes ("20 M, 20 L"), a count ("50 షర్ట్
    లు"), a date ("before the 15th"), a design ("స్కూల్ లోగో"), a sample/measurements, else a
    note. Empty when the message carries nothing for the enquiry."""
    clauses = [c.strip() for c in re.split(r"[,;\n]+|\band\b|\. ", text or "") if norm(c)]
    sizes: list[str] = []
    numbers_in_sizes = 0
    out: dict[str, Any] = {}
    notes: list[str] = []
    for c in clauses:
        clean = " ".join(c.replace("₹", "").split())[:80]
        if _size_clause(c):
            sizes.append(re.sub(r"(?i)^\s*sizes?\s*[:\-]?\s*", "", clean))
            numbers_in_sizes += sum(int(x) for x in re.findall(r"(?<![\d])(\d{1,4})(?![\d])", c))
            continue
        if _SAMPLE.search(c):
            notes.append(clean)
            if service.kind == "tailoring" and not service.sizes:
                out["sizes"] = clean
            continue
        if _DATE.search(c) and not _DESIGN.search(c):
            out["date"] = clean
            continue
        nums = [int(x) for x in re.findall(r"(?<![\d])(\d{1,5})(?![\d]|st|nd|rd|th)", c)]
        if _DESIGN.search(c):
            design = re.sub(r"\d+", "", clean).strip(" ,.-")
            design = " ".join(w for w in design.split() if not _categories_in(w)) or design
            if design:
                out["design"] = design[:80]
            if len(nums) == 1 and 1 <= nums[0] <= 10_000:
                out["quantity"] = nums[0]
            continue
        if len(nums) == 1 and 1 <= nums[0] <= 10_000 and len(norm(c).split()) <= 5:
            out["quantity"] = nums[0]
            continue
        if not (is_acknowledgement(c) or is_affirmative(c) or _service_question(c)):
            notes.append(clean)
    if sizes:
        out["sizes"] = ", ".join(sizes)[:80]
        if not service.quantity and numbers_in_sizes and "quantity" not in out and numbers_in_sizes <= 10_000:
            out["quantity"] = numbers_in_sizes
    if notes:
        out["notes"] = notes
    return out


def _merge_service(service: ServiceFields, facts: dict[str, Any]) -> ServiceFields:
    data = service.model_dump()
    for k, v in facts.items():
        if k == "notes":
            data["notes"] = [*data.get("notes", []), *[n for n in v if n not in data.get("notes", [])]][-8:]
        elif v is not None:
            data[k] = v
    try:
        return ServiceFields.model_validate(data)
    except ValueError:
        return service


def _service_answer(text: str, state: DialogueState, lang: Language) -> DialogueOutput | None:
    """Answers during an open service enquiry, before any model call."""
    service = state.service
    if service is None:
        return None
    if is_owner_request(text) or is_acknowledgement(text) or is_affirmative(text):
        return _service_handover(state.model_copy(deep=True), lang, "rule")
    if is_negative(text):
        new = state.model_copy(deep=True)
        new.pending = None
        return _out(t("ack", lang), "assistant", new, "thanks", "rule")
    if _shopping_switch(text) or greeting_or_thanks(text) or parse_language(text, "assistant") \
            or _service_kind_said(text):
        return None  # shopping, a greeting/language, or a (new) service kind: the model reads it
    if _service_question(text):
        new = state.model_copy(deep=True)
        new.pending = Pending(kind="owner_offer")
        return _out(t("service_no_new", lang), "assistant", new, "service_enquiry", "rule")
    facts = _service_facts(text, service)
    n = number_answer(text)
    missing = _service_missing(service)
    if n is not None and missing in ("quantity", "sizes") and not facts.get("sizes"):
        facts = {"quantity": n} if missing == "quantity" and 1 <= n <= 10_000 else {"sizes": norm(text)[:80]}
    if not facts or set(facts) == {"notes"}:
        return None  # let the model read it; an unclear reply is noted below
    new = state.model_copy(deep=True)
    new.service = _merge_service(service, facts)
    new.pending = Pending(kind="service")
    return _with_complete_service(_out(render_service(new.service, lang), "assistant", new, "service_enquiry", "rule"))


def _service_note(text: str, state: DialogueState, lang: Language, resolved_by: str) -> DialogueOutput:
    """Keep what the customer said in the enquiry's notes (never a stock search) and ask the
    next missing detail."""
    new = state.model_copy(deep=True)
    service = new.service or ServiceFields()
    facts = _service_facts(text, service)
    if not facts and norm(text):
        facts = {"notes": [" ".join(text.split())[:80]]}
    new.service = _merge_service(service, facts)
    new.pending = Pending(kind="service")
    return _with_complete_service(
        _out(render_service(new.service, lang), "assistant", new, "service_enquiry", resolved_by)
    )


# ---- pending answers ----------------------------------------------------------------------


def _photos_sent(state: DialogueState, replies: int = 3) -> set[int]:
    """Products whose photo went out in the last `replies` replies, read from state.refs: a
    reply is its text message followed by one single-product reference per photo."""
    groups: list[tuple[set[int], set[int]]] = []  # (shown in the text, photos)
    for ref in state.refs:
        if groups and len(ref.p) == 1 and ref.p[0] in groups[-1][0] and ref.p[0] not in groups[-1][1]:
            groups[-1][1].add(ref.p[0])
            continue
        groups.append((set(ref.p), set()))
    sent: set[int] = set()
    for _, photos in groups[-replies:]:
        sent |= photos
    return sent


def _question_pending(reply: str, lang: Language, ids: list[int], photo_ids: list[int]) -> Pending | None:
    """The question this reply ends with, remembered so a bare "haa" answers it."""
    last = (reply or "").rstrip().rsplit("\n", 1)[-1]
    if last.endswith(t("ask_size", lang)):
        return Pending(kind="question", field="size", options=ids[:3])
    if last.endswith(t("ask_colour", lang)):
        return Pending(kind="question", field="colour", options=ids[:3])
    if last.endswith(t("ask_which", lang)) and len(ids) > 1:
        return Pending(kind="reference", options=ids[:3])
    if last.endswith(t("ask_photo_or_details", lang)) and photo_ids:
        return Pending(kind="photo", options=photo_ids[:3])
    if last.endswith(t("ask_more_details", lang)) and ids:
        return Pending(kind="question", options=ids[:1])
    if last.endswith(t("browse_more_question", lang)):
        return Pending(kind="more")
    return None


def _joined(options: list[str]) -> str:
    return " / ".join(options)


async def _pending_answer(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, lang: Language
) -> DialogueOutput | None:
    """Answers to our own last question that need no model: the size/colour asked before an
    order handover, "haa" to a photo offer / a size, colour or "which one?" question / "more?"."""
    text = inp.text or ""
    pending = state.pending
    if pending is None:
        return None
    yes = is_affirmative(text) or is_acknowledgement(text)
    if pending.kind == "quantity":
        return await _quantity_answer(text, state, catalogue, lang)
    if pending.kind == "resume":
        return None
    if pending.kind == "owner_offer" and pending.field in ("size", "colour") and state.selected is not None:
        # We asked "which size/colour?" before passing an order to the owner.
        if is_negative(text):
            new = state.model_copy(deep=True)
            new.pending = None
            return _out(t("ack", lang), "assistant", new, "thanks", "rule")
        # Read both: "teal M" while we asked only the size still names a colour, and an order
        # must never go out in a different colour than the customer said.
        size, colour = size_in(text), colour_in(text)
        if size is None and pending.field == "size":
            # A bare waist size ("32") answering "which size?" is the size, never a quantity.
            n = number_answer(text)
            p_sizes = (await _facts(catalogue, [state.selected])).get(state.selected)
            if n is not None and p_sizes is not None and str(n) in {s for v in p_sizes.available() for s, _ in v.sizes}:
                size = str(n)
        if yes and not (size or colour) and pending.asks == 0:
            # "haa" is not a size: ask once more, more simply.
            p = (await _facts(catalogue, [state.selected])).get(state.selected)
            if p is not None:
                new = state.model_copy(deep=True)
                new.pending = Pending(kind="owner_offer", field=pending.field, asks=1)
                if pending.field == "size":
                    from app.whatsapp_replies import _sizes as fmt_sizes

                    opts = fmt_sizes([s for v in p.available() for s, _ in v.sizes]).split(", ")
                    reply = t("ask_size_simple", lang, options=_joined(opts))
                else:
                    opts = [colour_name(v.colour_key, lang) for v in p.available() if v.colour_key != "untagged"]
                    reply = t("ask_colour_simple", lang, options=_joined(list(dict.fromkeys(opts))))
                return _out(reply, "assistant", new, "select", "rule", shown_product_ids=[p.id])
        slots = _slot_words(text, answer=True)
        if is_owner_request(text) or yes or size or colour or len(norm(text).split()) <= 3 or slots:
            # "M size i want 10 quantity": the count beside the size; a bare "32" stays a size.
            said_qty = slots[2] if slots and (slots[0] or slots[1]) else None
            qty = said_qty or quantity_in(text) or pending.quantity
            if pending.field == "colour" and size is None:
                size = pending.size
            return await _purchase_finish(state, catalogue, lang, state.selected, size=size, colour=colour,
                                          quantity=qty)
        return None
    if pending.kind == "photo" and pending.options:
        if is_negative(text):
            new = state.model_copy(deep=True)
            new.pending = None
            return _out(t("ack", lang), "assistant", new, "thanks", "rule")
        if photo_yes(text):
            return await _send_photo(pending.options[0], state, catalogue, lang)
        return None
    if pending.kind == "more":
        if is_negative(text):
            new = state.model_copy(deep=True)
            new.pending = None
            return _out(t("ack", lang), "assistant", new, "thanks", "rule")
        if yes or photo_yes(text):
            return await _browse(True, False, None, state, catalogue, lang)
        return None
    if not yes or size_in(text) or colour_in(text):
        return None
    if pending.kind == "question" and pending.field in ("size", "colour") and pending.options:
        if pending.asks >= 1:
            return None
        products = await _options(catalogue, list(pending.options))
        new = state.model_copy(deep=True)
        new.pending = Pending(kind="question", field=pending.field, options=pending.options, asks=1)
        if pending.field == "size":
            from app.whatsapp_replies import _sizes as fmt_sizes

            sizes = {s for p in products for v in p.available(state.filters.size, state.filters.colour)
                     for s, _ in v.sizes}
            reply = t("ask_size_simple", lang, options=_joined(fmt_sizes(sizes).split(", ")) if sizes else "")
        else:
            colours = [colour_name(v.colour_key, lang) for p in products
                       for v in p.available(state.filters.size, None) if v.colour_key != "untagged"]
            reply = t("ask_colour_simple", lang, options=_joined(list(dict.fromkeys(colours))))
        return _out(reply.strip(), "assistant", new, "clarify", "rule")
    if pending.kind == "question" and pending.field is None and pending.options:
        return await _details(pending.options[0], TurnAction(action="details", detail_topic="general"), inp,
                              state, catalogue, lang, "rule")
    if pending.kind == "reference" and len(pending.options) > 1:
        new = state.model_copy(deep=True)
        new.pending = Pending(kind="reference", options=pending.options)
        opts = [str(n) for n in range(1, len(pending.options) + 1)]
        return _out(t("ask_which_simple", lang, options=_joined(opts)), "assistant", new, "clarify", "rule",
                    option_product_ids=list(pending.options))
    return None


async def _send_photo(pid: int, state: DialogueState, catalogue: Catalogue, lang: Language) -> DialogueOutput:
    """The product's photo, unless it already went out in the last three replies (then text)."""
    new = state.model_copy(deep=True)
    new.pending = None
    found = await catalogue.get([pid])
    if not found or found[0].archived or not found[0].available():
        name = _pname(found[0], lang) if found else t("item_noun", lang)
        return _out(t("no_longer_available", lang, name=name), "assistant", new, "details", "rule")
    p = found[0]
    new.selected = p.id
    if pid in _photos_sent(state):
        new.pending = Pending(kind="question", options=[p.id])
        return _out(t("photo_already_sent", lang, name=_pname(p, lang)), "assistant", new, "details", "rule",
                    shown_product_ids=[p.id], leads=[_interest(p)])
    img = _image(p, Filters(), lang, prefer_colour=state.selected_colour if state.selected == p.id else None)
    if img is None:
        return _out(render_details(p, "photo", lang), "assistant", new, "details", "rule", shown_product_ids=[p.id],
                    leads=[_interest(p)])
    return _out(render_details(p, "photo", lang), "assistant", new, "details", "rule", shown_product_ids=[p.id],
                images=[img], leads=[_interest(p, img.colour_key)])


# ---- product in view ----------------------------------------------------------------------


async def _current_product(
    text: str, state: DialogueState, catalogue: Catalogue, quote_kind: str, quote_ids: list[int]
) -> ProductFacts | None:
    """The product a short follow-up is about: named in the text > quoted > selected > the
    single (or first) shown result."""
    named = await _named_products(text, state, catalogue)
    if len(named) == 1:
        return named[0]
    pid = None
    if quote_kind == "single":
        pid = quote_ids[0]
    elif state.selected is not None:
        pid = state.selected
    elif state.last_results:
        pid = state.last_results[0]
    if pid is None:
        return None
    return (await _facts(catalogue, [pid])).get(pid)


async def _bargain(text, state, catalogue, lang, quote_kind, quote_ids) -> DialogueOutput | None:
    """'takkuva cheyandi' / 'discount' / 'rate taggincha' / 'తగ్గించండి': the product in view,
    its listed price, and an owner offer for the discount."""
    if not bargain_request(text) or len(norm(text).split()) > 12:
        return None
    p = await _current_product(text, state, catalogue, quote_kind, quote_ids)
    state.pending = Pending(kind="owner_offer")
    if p is None or p.archived:
        return _out(render_policy("discount", None, lang), "assistant", state, "policy", "rule")
    state.selected = p.id
    return _out(render_bargain(p, lang), "assistant", state, "policy", "rule", shown_product_ids=[p.id],
                leads=[_interest(p)])


async def _restock(text, state, catalogue, lang, quote_kind, quote_ids) -> DialogueOutput | None:
    """'jeans eppudu vastayi' / 'when will it be back' / 'notify me' after a no-match or about
    an out-of-stock item: say it is not in stock and offer to ask the owner."""
    if not restock_request(text):
        return None
    cats = _categories_in(text)
    kind = None
    if cats:
        canon = min(cats)
        if await catalogue.search(Filters(category=canon), 1) and not state.last_no_match:
            return None  # it is in stock: let the normal flow show it
        kind = _category_label(canon, lang)
    elif state.last_no_match:
        from app.whatsapp_replies import _filter_summary

        kind = _filter_summary(state.filters, lang)
    else:
        p = await _current_product(text, state, catalogue, quote_kind, quote_ids)
        if p is None or (p.available() and not p.archived):
            return None
        kind = _pname(p, lang)
    state.pending = Pending(kind="owner_offer")
    return _out(t("restock_ask", lang, kind=kind[:1].upper() + kind[1:] if lang != "te" else kind), "assistant",
                state, "policy", "rule")


async def _fit(text, state, catalogue, lang, quote_kind, quote_ids) -> DialogueOutput | None:
    """'S size naku chinnadi' (S is too small): bigger sizes of the same product, or none."""
    fit = fit_complaint(text)
    if fit is None:
        return None
    direction, size = fit
    p = await _current_product(text, state, catalogue, quote_kind, quote_ids)
    if p is None or p.archived:
        return None
    sizes = sorted({s for v in p.available() for s, _ in v.sizes}, key=lambda s: (size_sort(s), s))
    rank = size_sort(normalize_size(size))
    if direction == "small":
        others = [s for s in sizes if size_sort(s) > rank and size_sort(s) < 1000]
    else:
        others = [s for s in sizes if size_sort(s) < rank]
    name = _pname(p, lang)
    state.selected = p.id
    if not others:
        state.pending = Pending(kind="owner_offer")
        key = "fit_none_bigger" if direction == "small" else "fit_none_smaller"
        return _out(t(key, lang, name=name, size=normalize_size(size)), "assistant", state, "details", "rule",
                    shown_product_ids=[p.id])
    state.pending = Pending(kind="question", field="size", options=[p.id])
    key = "fit_bigger" if direction == "small" else "fit_smaller"
    return _out(t(key, lang, name=name, sizes=", ".join(others)), "assistant", state, "details", "rule",
                shown_product_ids=[p.id])


_NEG_AFTER = re.compile(r"^(vaddu|vadhu|vaddhu|vaddule|వద్దు|వద్దులే|అక్కర్లేదు|akkarledu|venda|nahi)$")
_NEG_BEFORE = ("dont want", "do not want", "no more", "not interested in", "dont show", "do not show", "no")


def _rejected(text: str) -> set[str]:
    """Clothing types the customer refuses: "I don't want shirts", "shirts vaddu", "షర్ట్ వద్దు"."""
    toks = norm(text).split()
    out: set[str] = set()
    for i, tok in enumerate(toks):
        cats = _categories_in(tok) or (_categories_in(f"{tok} {toks[i + 1]}") if i + 1 < len(toks) else set())
        if not cats:
            continue
        after = toks[i + 1: i + 4]
        before = " ".join(toks[max(0, i - 4): i])
        if any(_NEG_AFTER.match(w) for w in after) or any(
                before.endswith(p) or f"{p} " in f"{before} " for p in _NEG_BEFORE if p != "no") or (
                i > 0 and toks[i - 1] == "no"):
            out |= cats
    return out


async def _negation(text, state, catalogue, lang, quote_kind, quote_ids) -> DialogueOutput | None:
    """'I don't want shirts' / 'shirts vaddu' / a bare 'వద్దు' after shirts were shown: never
    show that clothing type again, and clear it from the request."""
    rejected = _rejected(text)
    if not rejected and is_negative(text) and state.pending is None and state.filters.category:
        rejected = {canonical_category(state.filters.category) or state.filters.category}
    if not rejected:
        return None
    state.excluded = list(dict.fromkeys([*state.excluded, *sorted(rejected)]))[-5:]
    if state.filters.category and (canonical_category(state.filters.category) or state.filters.category) in rejected:
        state.filters = state.filters.model_copy(update={"category": None})
    shown = await _options(catalogue, list(state.last_results))
    if any(_excluded(p, state) for p in shown):
        state.last_results, state.selected, state.selected_colour = [], None, None
    if _categories_in(text) - rejected:
        return None  # "no shirts, show hoodies": the rest of the message is still a request
    state.pending = None
    kinds = ", ".join(_category_label(c, lang) for c in sorted(rejected))
    return _out(t("category_excluded", lang, kind=kinds), "assistant", state, "refine", "rule")


def _excluded(p: ProductFacts, state: DialogueState) -> bool:
    return any(_category_fits(p, c) for c in state.excluded)


# ---- questions over the shown results -----------------------------------------------------


async def _over_shown(text: str, state: DialogueState, catalogue: Catalogue, lang: Language) -> DialogueOutput | None:
    """'Which is cheapest?' / 'ఏది తక్కువ' over the shown results -> the cheapest one, directly.
    'compare both' / 'show me both' -> both lines."""
    if len(state.last_results) < 2:
        return None
    other = {c for c in _categories_in(text) if c != state.filters.category}
    if cheapest_question(text) and not other and not style_in(text) and len(
            await _named_products(text, state, catalogue)) < 2:
        # "cheapest vest" while trunks are shown is about vests: the model step searches for it.
        shown = [p for p in await _options(catalogue, list(state.last_results)) if p.price is not None
                 and not p.archived and p.available()]
        if not shown:
            return None
        p = min(shown, key=lambda x: x.price)
        state.selected, state.pending = p.id, None
        return _out(t("cheapest_of_shown", lang, name=_pname(p, lang), price=price(p)), "assistant", state,
                    "details", "rule", shown_product_ids=[p.id])
    if both_request(text):
        a, b = (await _options(catalogue, list(state.last_results)))[:2]
        return _compare_two(a, b, text, state, lang)
    return None


_CHEAPER_THAN = re.compile(
    r"\b(?:cheaper|less|lower|low price|takkuva|thakkuva)\b.*?\b(?:than|kante|kanna)\b\s+(?P<x>.+)"
    r"|(?P<y>.+?)\s*\b(?:kante|kanna)\b\s*(?:takkuva|thakkuva|cheap\w*)"
    r"|(?P<z>.+?)\s*(?:కంటే|కన్నా)\s*తక్కువ",
    re.IGNORECASE,
)


async def _cheaper_than(
    text: str, state: DialogueState, original: DialogueState, catalogue: Catalogue, lang: Language
) -> DialogueOutput | None:
    """'cheaper than the hoodie' / 'hoodie kante takkuva': items under X's price (X itself and
    anything not cheaper left out); none -> 'Nothing cheaper than X right now'."""
    m = _CHEAPER_THAN.search(text or "")
    if not m:
        return None
    named = await _named_products(m.group("x") or m.group("y") or m.group("z") or "", state, catalogue)
    if len(named) != 1 or named[0].price is None or named[0].price <= 1:
        return None
    x = named[0]
    f = state.filters.model_copy(update={"budget": float(x.price) - 1})
    hits = [p for p in await catalogue.search(f, 6) if p.id != x.id and p.price is not None and p.price < x.price
            and not _excluded(p, state)][:3]
    if not hits:
        return _out(t("nothing_cheaper", lang, name=_pname(x, lang), price=price(x)), "assistant",
                    original.model_copy(deep=True), "search", "rule", shown_product_ids=[x.id])
    return _show(hits, f, state, lang, "refine", "rule", text=text)


def _show(hits: list[ProductFacts], f: Filters, state: DialogueState, lang: Language, action: str,
          resolved_by: str, text: str = "", known: Filters | None = None, question: str | None = None,
          ) -> DialogueOutput:
    """Show up to three products: state, photos (never one sent in the last 3 replies), the
    next question remembered as a pending question."""
    ids = [p.id for p in hits]
    state.filters = f
    state.last_results, state.last_no_match = ids, False
    if len(hits) == 1:
        state.selected = ids[0]
        state.selected_colour = f.colour or _single_colour(hits[0], f)
    else:
        state.selected, state.selected_colour = None, None
    sent = _photos_sent(state)
    images = [img for p in hits if p.id not in sent and (img := _image(p, f, lang))][:MAX_IMAGES]
    offer = None if images or not any(p.id in sent for p in hits) else False
    reply = render_results(hits, f, lang, photos=bool(images), known=known, offer_photo=offer, question=question)
    photo_ids = [p.id for p in hits if has_photo(p) and p.id not in sent]
    state.pending = _question_pending(reply, lang, ids, photo_ids)
    return _out(reply, "assistant", state, action, resolved_by, shown_product_ids=ids, images=images)


# ---- browse -------------------------------------------------------------------------------


async def _browse_request(text: str, state: DialogueState, catalogue: Catalogue, lang: Language) -> DialogueOutput | None:
    """'anni chupinchu' / 'what all do you have' / 'show me all Adidas products' / 'chali ki
    batalu': a browse page, a brand page, or the categories for a vague need."""
    kind = browse_request(text)
    brand = None
    if kind is None:
        unknown = [w for w in browse_unknown_tokens(text) if len(w) >= 3]
        if len(unknown) == 1 and not _categories_in(text) and browse_request(text, allow=unknown):
            hits = await catalogue.search(Filters(brand=unknown[0]), 1)
            if hits and hits[0].brand:
                kind, brand = "all", hits[0].brand
    if kind is not None:
        return await _browse(kind == "more", browse_clears(text) or brand is not None, brand, state, catalogue, lang)
    return await _need(text, state, catalogue, lang)


async def _need(text: str, state: DialogueState, catalogue: Catalogue, lang: Language) -> DialogueOutput | None:
    """'chali ki batalu' / 'చలికి బట్టలు' / 'for winter': sweaters and hoodies."""
    if _categories_in(text):
        return None
    try:
        from app.whatsapp_catalogue import categories_for_need
    except Exception:  # noqa: BLE001
        return None
    cats = sorted(categories_for_need(text))
    if not cats:
        return None
    size = size_in(text)
    pools = [[p for p in await catalogue.search(Filters(category=c, size=size), 3) if not _excluded(p, state)]
             for c in cats]
    hits: list[ProductFacts] = []
    for row in range(3):
        for pool in pools:
            if row < len(pool) and pool[row].id not in {p.id for p in hits}:
                hits.append(pool[row])
    if not hits:
        return None
    return _show(hits[:3], Filters(size=size), state, lang, "search", "rule")


async def _browse(
    more: bool, clear: bool, brand: str | None, state: DialogueState, catalogue: Catalogue, lang: Language,
    base: Filters | None = None,
) -> DialogueOutput:
    """Up to three in-stock items: 'anni'/'vere' clears the filters (different clothing types
    first), a brand keeps only the brand, 'inka/more' is the next page (skips what was shown).
    `base` (v3) replaces the filters outright."""
    if base is not None:
        f = base
    else:
        f = Filters(brand=brand) if brand else (Filters() if clear else state.filters)
    seen = set(state.last_results) | {pid for r in state.refs for pid in r.p} if more else set()
    pool = [p for p in await catalogue.search(f, 30 + len(seen)) if p.id not in seen and not _excluded(p, state)]
    if not f.category:
        first: list[ProductFacts] = []
        kinds: set[str] = set()
        for p in pool:
            kind = canonical_category(p.category) or (p.category or "").lower()
            if kind not in kinds:
                kinds.add(kind)
                first.append(p)
        pool = first + [p for p in pool if p not in first]
    hits = pool[:3]
    if not hits:
        state.filters, state.pending = f, None
        if more:
            from app.whatsapp_replies import _filter_summary

            return _out(t("browse_no_more", lang, summary=_filter_summary(f, lang)), "assistant", state, "search", "rule")
        return _out(render_no_match(f, None, 0, lang), "assistant", state, "search", "rule")
    question = t("browse_more_question", lang) if len(pool) > 3 else None
    return _show(hits, f, state, lang, "search", "rule", question=question)


# ---- orders -------------------------------------------------------------------------------


async def _order(
    text: str, state: DialogueState, catalogue: Catalogue, lang: Language, quote_kind: str, quote_ids: list[int]
) -> DialogueOutput | None:
    """'teal M teesukuntanu' / 'raincoat teesukuntanu' / 'I'll take the blue hoodie in XL' /
    'place the order': resolve the product (named > quoted > selected > single result), apply a
    colour/size given in the message, then the order summary and handover (asking once for a
    missing size/colour). None when no product is in view: the model decides."""
    size = size_in(text)
    colour = colour_in(text)
    qty = quantity_in(text)
    if colour == "untagged":
        colour = None
    named = await _named_products(text, state, catalogue)
    if (size or colour) and len(named) > 1:
        fits = [p for p in named if p.available(size, colour)]
        named = fits or named
    if len(named) == 1:
        return await _purchase_start(state, catalogue, lang, "single", [named[0].id], size=size, colour=colour,
                                     quantity=qty)
    if len(named) > 1:
        return await _clarify_reference([p.id for p in named][:3], state, catalogue, lang, "rule")
    if _categories_in(text):
        return None  # a named type we could not find: the model searches for it
    if quote_kind == "none" and state.selected is None and len(state.last_results) > 1 and (size or colour):
        fits = [p.id for p in await _options(catalogue, list(state.last_results)) if p.available(size, colour)]
        if len(fits) == 1:
            return await _purchase_start(state, catalogue, lang, "single", fits, size=size, colour=colour,
                                         quantity=qty)
    return await _purchase_start(state, catalogue, lang, quote_kind, quote_ids, size=size, colour=colour,
                                 quantity=qty)


_SERVICE_KIND_WORDS = {
    "printing": re.compile(r"\b(print\w*)\b|ప్రింట్", re.IGNORECASE),
    "tailoring": re.compile(r"\b(stitch\w*|tailor\w*|blouse|alteration|kutt\w*)\b|కుట్ట|టైలర్", re.IGNORECASE),
}


def _service_kind_said(text: str) -> bool:
    return any(rx.search(text or "") for rx in _SERVICE_KIND_WORDS.values())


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
    lead = _service_lead(state.service)
    return _out(reply, "human", state, "owner_choice", resolved_by, handover=True, leads=[lead] if lead else [])


# ---- purchase ---------------------------------------------------------------------------


async def _purchase_start(
    state: DialogueState,
    catalogue: Catalogue,
    lang: Language,
    quote_kind: str,
    quote_ids: list[int],
    size: str | None = None,
    colour: str | None = None,
    quantity: int | None = None,
) -> DialogueOutput | None:
    """'teesukuntanu' / 'idi kavali' / 'I'll take it' about one product: after asking for a
    missing size or colour (and the quantity), the order summary; the assistant stays on.
    None when no product is in view."""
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
    from app.whatsapp_replies import _sizes as fmt_sizes

    said_size = normalize_size(size) if size else None
    if colour and not p.available(None, colour):
        # "teal M teesukuntanu" but there is no teal: say so plainly and ask the colour once.
        state.selected, state.pending = p.id, Pending(kind="owner_offer", field="colour", quantity=quantity,
                                                      size=normalize_size(size) if size else None)
        reply = render_details(p, "availability", lang, colour=colour)
        options = ", ".join(dict.fromkeys(colour_name(v.colour_key, lang) for v in p.available()
                                          if v.colour_key != "untagged"))
        if options:
            reply += " " + t("order_ask_colour", lang, name=_pname(p, lang), options=options)
        return _out(reply, "assistant", state, "select", "rule", shown_product_ids=[p.id], leads=[_interest(p)])
    if said_size and not p.available(said_size, colour):
        state.selected, state.pending = p.id, Pending(kind="owner_offer", field="size", quantity=quantity)
        if colour:
            state.selected_colour = colour
        sizes_left = fmt_sizes([s for v in p.available(None, colour) for s, _ in v.sizes])
        reply = t("availability_size_no", lang, name=_pname(p, lang), size=said_size, sizes=sizes_left)
        reply += " " + t("ask_size", lang)
        return _out(reply, "assistant", state, "select", "rule", shown_product_ids=[p.id],
                    leads=[_interest(p, colour)])
    if colour:
        state.selected, state.selected_colour = p.id, colour
    known_size, known_colour = _order_choice(p, state)
    size, colour = said_size or known_size, colour or known_colour
    sizes = sorted({s for v in p.available(None, colour) for s, _ in v.sizes})
    colours = [v.colour_key for v in p.available(size, None)]
    if size is None and len(sizes) > 1:
        state.selected, state.pending = p.id, Pending(kind="owner_offer", field="size", quantity=quantity)
        if colour:
            state.selected_colour = colour
        reply = t("order_ask_size", lang, name=_pname(p, lang), options=fmt_sizes(sizes))
        return _out(reply, "assistant", state, "select", "rule", shown_product_ids=[p.id],
                    leads=[_interest(p, colour)])
    named = [c for c in colours if c != "untagged"]
    if colour is None and len(set(named)) > 1:
        state.selected, state.pending = p.id, Pending(kind="owner_offer", field="colour", quantity=quantity,
                                                      size=size)
        options = ", ".join(colour_name(c, lang) for c in dict.fromkeys(named))
        reply = t("order_ask_colour", lang, name=_pname(p, lang), options=options)
        return _out(reply, "assistant", state, "select", "rule", shown_product_ids=[p.id],
                    leads=[_interest(p, None, size)])
    return await _purchase_finish(state, catalogue, lang, p.id, size=size, colour=colour, quantity=quantity)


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
    quantity: int | None = None,
) -> DialogueOutput:
    """The order summary (with "× quantity", asked first when not said) and an order lead. The
    chat stays with the assistant ("Inka emaina kavala?"): only an explicit owner request hands over."""
    new = state.model_copy(deep=True)
    found = await catalogue.get([target])
    if not found or found[0].archived or not found[0].available():
        name = _pname(found[0], lang) if found else t("item_noun", lang)
        new.pending = None
        return _out(t("no_longer_available", lang, name=name), "assistant", new, "details", "rule",
                    shown_product_ids=[found[0].id] if found else [])
    p = found[0]
    wanted_size = normalize_size(size) if size else None
    if colour == "untagged":
        colour = None
    if (wanted_size or colour) and not p.available(wanted_size, colour):
        # The customer named a colour/size this item doesn't have ("teal M" when only wine M is
        # in stock). Say so and offer what exists; never pass a different variant to the owner.
        if colour and not p.available(None, colour):
            want = colour_name(colour, lang)
            haves = [colour_name(v.colour_key, lang) for v in p.available(wanted_size, None) if v.colour_key != "untagged"]
            field = "colour"
        else:
            want = wanted_size or ""
            haves = sorted({s for v in p.available(None, colour) for s, _ in v.sizes})
            field = "size"
        haves = list(dict.fromkeys(haves))
        if haves:
            new.selected = p.id
            new.pending = Pending(kind="owner_offer", field=field, quantity=quantity)  # type: ignore[arg-type]
            reply = t("order_variant_missing", lang, name=_pname(p, lang), want=want, have=_joined(haves))
            return _out(reply, "assistant", new, "details", "rule", shown_product_ids=[p.id])
    known_size, known_colour = _order_choice(p, new)
    size = wanted_size or known_size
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
    sizes_left = sorted({s for v in p.available(None, colour) for s, _ in v.sizes}, key=size_sort)
    if size is None and len(sizes_left) > 1:
        # Never summarise (or ask the quantity of) an order whose size is still open.
        from app.whatsapp_replies import _sizes as fmt_sizes

        new.pending = Pending(kind="owner_offer", field="size", quantity=quantity)
        reply = t("order_ask_size", lang, name=_pname(p, lang), options=fmt_sizes(sizes_left))
        return _out(reply, "assistant", new, "select", "rule", shown_product_ids=[p.id],
                    leads=[_interest(p, colour)])
    if quantity is None:
        new.pending = Pending(kind="quantity", size=normalize_size(size) if size else None)
        reply = t("order_ask_quantity", lang, item=", ".join(parts), price=amount)
        # The order reaches the owner now (quantity 1); the answer updates its quantity.
        return _out(reply, "assistant", new, "select", "rule", shown_product_ids=[p.id],
                    leads=[_lead("order", p, colour=colour, size=size)])
    quantity = max(1, min(int(quantity), 999))
    item = ", ".join(parts) + " " + t("order_quantity", lang, value=quantity)
    if quantity > 1 and p.price is not None:
        amount = t("price_each", lang, price=amount)
    reply = t("order_summary", lang, item=item, price=amount) + "\n" + t("anything_else", lang)
    return _out(reply, "assistant", new, "select", "rule", shown_product_ids=[p.id],
                leads=[_lead("order", p, colour=colour, size=size, quantity=quantity)])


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
    return _compare_two(a, b, text, state, lang)


def _compare_two(a: ProductFacts, b: ProductFacts, text: str, state: DialogueState, lang: Language) -> DialogueOutput:
    pa = price(a) if a.price is not None else t("price_owner", lang)
    pb = price(b) if b.price is not None else t("price_owner", lang)
    na, nb = _pname(a, lang), _pname(b, lang)
    if a.price is not None and b.price is not None and a.price != b.price:
        cheap = na if a.price < b.price else nb
        line = t("compare_prices", lang, a=na, pa=pa, b=nb, pb=pb, cheaper=cheap)
    else:
        line = t("compare_prices_same", lang, a=na, pa=pa, b=nb, pb=pb)
    if _FABRIC_ASK.search(text):
        from app.whatsapp_replies import fabric_name

        fa = fabric_name(a.fabric, lang) if a.fabric else t("fact_not_recorded", lang)
        fb = fabric_name(b.fabric, lang) if b.fabric else t("fact_not_recorded", lang)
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
    if quote_kind == "unknown":
        # They replied to a message we cannot match: never answer about another product.
        return _out(t("reference_unknown", lang), "assistant", original.model_copy(deep=True), "clarify",
                    "fallback", provider_error=error)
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
    "delivery": re.compile(r"\b(deliver\w*|courier|shipping|ship|parcel|home delivery)\b|డెలివరీ|పంపిస్తారా", re.IGNORECASE),
    "returns": re.compile(r"\b(return\w*|exchange\w*|refund\w*|replace\w*)\b|రిటర్న్|మార్చ", re.IGNORECASE),
    "payment": re.compile(r"\b(payment|pay|upi|gpay|phonepe|paytm|cash|card|cod)\b|పేమెంట్", re.IGNORECASE),
    "hours": re.compile(r"\b(timings?|hours|open|close|closing|opening)\b|సమయ", re.IGNORECASE),
    "location": re.compile(r"\b(address|location|where|ekkada|map)\b|అడ్రస్|ఎక్కడ", re.IGNORECASE),
    "discount": re.compile(r"\b(discount|offer|less|kam|thaggistara|taggistara)\b|డిస్కౌంట్|తగ్గి", re.IGNORECASE),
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
        return _service_enquiry(action, inp, state, original, lang, resolved_by)
    if name == "policy":
        selected = await _named_product(inp.text, state, catalogue) if action.policy_topic == "discount" else None
        current = state.selected if state.selected is not None else (
            state.last_results[0] if len(state.last_results) == 1 else None)
        if selected is None and current is not None:
            selected = (await _facts(catalogue, [current])).get(current)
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


def _service_enquiry(
    action: TurnAction, inp: DialogueInput, state: DialogueState, original: DialogueState, lang: Language,
    resolved_by: str,
) -> DialogueOutput:
    """Merge the service fields the customer stated into the open enquiry and ask the next one."""
    previous = state.service
    incoming = action.service.model_dump()
    if previous is not None and action.service.kind and previous.kind and action.service.kind != previous.kind:
        # printing after a tailoring enquiry is a new enquiry: never carry its size/date/count
        for f in ("sizes", "date", "quantity", "design"):
            if incoming.get(f) is not None and incoming[f] == getattr(previous, f):
                incoming[f] = None
        previous = None
    if incoming.get("design") and not _design_said(incoming["design"], inp.text):
        incoming["design"] = None  # never invent a design the customer did not give
    incoming.pop("notes", None)
    merged = (previous or ServiceFields()).model_dump()
    merged.update({k: v for k, v in incoming.items() if v is not None})
    service = ServiceFields.model_validate(merged)
    state.service = service
    if previous is not None and service == previous and original.service is not None:
        # Nothing new ("entha avtundi"): don't repeat the same question; offer the owner.
        state.pending = Pending(kind="owner_offer")
        return _out(t("service_no_new", lang), "assistant", state, "service_enquiry", resolved_by)
    state.pending = Pending(kind="service")
    reply = render_service(state.service, lang)
    other = _other_service_kind(inp.text, state.service.kind)
    if other:
        reply += " " + t("service_also_noted", lang, kind=t(f"service_kind_{other}", lang))
    return _with_complete_service(_out(reply, "assistant", state, "service_enquiry", resolved_by))


def _design_said(design: str, text: str) -> bool:
    """A model-filled design is kept only when the customer's words contain it (or, for Telugu
    script, when the message names a design at all)."""
    words = {w for w in norm(design).split() if len(w) >= 3}
    said = set(norm(text).split())
    if words & said:
        return True
    return bool(_TELUGU.search(text or "")) and bool(_DESIGN.search(text or ""))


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


_INNER_STYLES = frozenset({"vest", "trunk", "brief"})


def _text_style_patch(p: FilterPatch, text: str | None) -> FilterPatch:
    """The style the customer's own words name ("banian", "formal shirt", "checks") wins over
    the model's; "banian"/"trunk"/"brief" also mean the inners clothing type."""
    out = p.model_copy(deep=True)
    said = style_in(text)
    if said:
        out.style = TextPatch(op="set", value=said)
        if said in _INNER_STYLES and out.category.op != "set":
            out.category = TextPatch(op="set", value="inners")
    return out


def _text_category_patch(p: FilterPatch, text: str | None) -> FilterPatch:
    """Style from the text, plus the one clothing type the message names when the model left it
    out ("list every shirt in size M" must stay shirts)."""
    out = _text_style_patch(p, text)
    if out.category.op != "set":
        cats = _categories_in(text)
        if len(cats) == 1:
            out.category = TextPatch(op="set", value=next(iter(cats)))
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
    patch = _grounded(_text_style_patch(action.filters, inp.text), inp.text)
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
    if filters.category and state.excluded:
        # Asking for a refused type again ("ok, show shirts") lifts the refusal.
        state.excluded = [c for c in state.excluded if c != (canonical_category(filters.category) or filters.category)]
    hits = await catalogue.search(filters, 3 + (6 if state.excluded else 0))
    hits = [p for p in hits if not _excluded(p, state)][:3]
    if hits:
        out = _show(hits, filters, state, lang, action.action, resolved_by, known=_said_filters(filters, inp))
        out.reply = _with_forward_note(out.reply or "", inp, lang)
        return out

    plain = await _plain_availability(action, patch, inp, original, catalogue, lang, resolved_by)
    if plain is not None:
        return plain
    changed = {f for f in FILTER_FIELDS if getattr(patch, f).op != "keep"}
    if changed == {"budget"} and patch.budget.op == "set" and _CHEAPER.search(inp.text or "") and original.last_results:
        # "cheaper?" when nothing cheaper exists: say so, naming the product itself (never a noun
        # left over from an earlier search); keep the previous request as it was.
        shown = [p for p in await _options(catalogue, list(original.last_results)) if p.price is not None]
        if shown:
            cheapest = min(shown, key=lambda x: x.price)
            return _out(t("cheapest_already", lang, name=_pname(cheapest, lang), price=price(cheapest)), "assistant",
                        original.model_copy(deep=True), "search", resolved_by, shown_product_ids=[cheapest.id])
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
            if p.id in _photos_sent(state):
                reply = _with_forward_note(t("photo_already_sent", lang, name=_pname(p, lang)), inp, lang)
            else:
                img = _image(p, Filters(), lang, prefer_colour=state.selected_colour)
                if img:
                    images = [img]
        if topic in _MISSING_TOPIC and _MISSING_TOPIC[topic](p):
            state.pending = Pending(kind="owner_offer")
        else:
            photo_ids = [p.id] if has_photo(p) and p.id not in _photos_sent(state) else []
            state.pending = _question_pending(reply, lang, [p.id], photo_ids)
    else:
        if state.selected == p.id:
            state.selected = None
            state.selected_colour = None
        state.pending = None
    leads = [_interest(p, colour or (images[0].colour_key if images else state.selected_colour), size)] if available else []
    return _out(reply, "assistant", state, action.action, resolved_by, shown_product_ids=[p.id], images=images,
                leads=leads)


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


# =========================================================================== v3 planner path
# See docs/whatsapp-agent/v3-design.md. Deterministic gate -> one planner call -> the existing
# renderers execute each step -> the checker decides between the planner's draft and the joined
# templates. `pending` (what the v2 renderers set) and `expect` (what the planner sees) are kept
# in sync, so the existing answer handling keeps working.

MAX_STEPS = 3
MAX_PARTS = 3
_OWNER_CONFIRMS = (
    "Discounts, delivery, returns, exchange, payment, Sunday/holiday timings and anything not "
    "listed here: the owner confirms."
)


def _shop_settings() -> dict[str, str]:
    """Owner-configured shop facts (only the configured ones). Tests patch this."""
    try:
        from app import whatsapp_notes as notes
    except Exception:  # noqa: BLE001
        return {}
    keys = {"name": "shop_name", "address": "shop_address", "hours": "shop_hours", "phone": "shop_phone",
            "maps": "shop_maps_url"}
    out: dict[str, str] = {}
    for key, setting in keys.items():
        try:
            value = notes._setting(setting)
        except Exception:  # noqa: BLE001
            value = ""
        if value:
            out[key] = value
    return out


def _policies() -> dict[str, str]:
    return {**_shop_settings(), "other": _OWNER_CONFIRMS}


# ---- expect <-> pending -------------------------------------------------------------------


def _expect_from_pending(state: DialogueState) -> Expect | None:
    p = state.pending
    if p is None:
        return None
    if p.kind == "question" and p.field in ("size", "colour"):
        return Expect(kind=p.field, product_ids=list(p.options)[:3])
    if p.kind == "question":
        return Expect(kind="more", product_ids=list(p.options)[:1], field="details")
    if p.kind == "reference":
        return Expect(kind="which", product_ids=list(p.options)[:3])
    if p.kind == "photo":
        return Expect(kind="photo", product_ids=list(p.options)[:3])
    if p.kind == "more":
        return Expect(kind="more", field="browse")
    if p.kind in ("owner_offer", "quantity") and (p.field in ("size", "colour") or p.kind == "quantity"):
        ids = [state.selected] if state.selected is not None else []
        return Expect(kind="order", product_ids=ids, field="quantity" if p.kind == "quantity" else p.field)
    if p.kind == "resume":
        return Expect(kind="more", field="resume")
    if p.kind == "owner_offer":
        return Expect(kind="owner")
    if p.kind == "service":
        return Expect(kind="service_field", field=_service_missing(state.service or ServiceFields()))
    if p.kind == "relax" and p.field:
        return Expect(kind="more", field=f"relax:{p.field}")
    return None


def _pending_from_expect(e: Expect | None, state: DialogueState) -> Pending | None:
    if e is None:
        return None
    ids = list(e.product_ids)[:3]
    if e.kind in ("size", "colour"):
        return Pending(kind="question", field=e.kind, options=ids)
    if e.kind == "which" and ids:
        return Pending(kind="reference", options=ids)
    if e.kind == "photo" and ids:
        return Pending(kind="photo", options=ids)
    if e.kind == "more" and e.field == "details" and ids:
        return Pending(kind="question", options=ids[:1])
    if e.kind == "more" and (e.field or "").startswith("relax:"):
        field = e.field.split(":", 1)[1]
        return Pending(kind="relax", field=field) if field in FILTER_FIELDS else None  # type: ignore[arg-type]
    if e.kind == "more" and e.field == "resume":
        return Pending(kind="resume")
    if e.kind == "more":
        return Pending(kind="more")
    if e.kind == "order" and e.field in ("size", "colour"):
        return Pending(kind="owner_offer", field=e.field)  # type: ignore[arg-type]
    if e.kind == "order" and e.field == "quantity":
        return Pending(kind="quantity")
    if e.kind == "owner":
        return Pending(kind="owner_offer")
    if e.kind == "service_field" and state.service is not None:
        return Pending(kind="service")
    return None


def _sync_expect(out: DialogueOutput) -> None:
    """Every v3 reply that asks something leaves `expect` (what the answer will be) behind."""
    if out.stage != "assistant":
        out.state.expect = None
        return
    out.state.expect = _expect_from_pending(out.state)


# ---- deterministic gate -------------------------------------------------------------------


def _slot_words(text: str, answer: bool = False) -> tuple[str | None, str | None, int | None] | None:
    """"M size i want 10 quantity" / "blue L 2 pieces": up to six words, each a size, a colour, a
    count or filler -> (size, colour, quantity), at least one found. None for anything else
    ("teal M teesukuntanu" is an order the planner reads). Digits are counts here; a bare waist
    size ("32") is left to the callers' own size checks."""
    words = norm(text).split()
    if not words or len(words) > 6:
        return None
    size = colour = None
    rest: list[str] = []
    for w in words:
        if w in _ANSWER_FILLER or w in _QTY_FILLER or w in _QTY_WORDS or w.isdigit():
            rest.append(w)
        elif (s := size_in(w)) is not None and size in (None, s):
            size = s
        elif (c := colour_in(w)) is not None and c != "untagged" and colour in (None, c):
            colour = c
        else:
            return None
    qty_words = [w for w in rest if w not in _ANSWER_FILLER or w in _QTY_FILLER]
    qty = quantity_in(" ".join(qty_words), answer=answer) if qty_words else None
    if size is None and colour is None and qty is None:
        return None
    return size, colour, qty


def _plain_answer(text: str, pending_kind: str | None = None) -> bool:
    """yes / no / ok / a bare size, colour or position: answerable without the planner. While an
    order question is open (size/colour before the summary, or the quantity), also a short
    "M size i want 10 quantity"."""
    if is_affirmative(text) or is_negative(text) or is_acknowledgement(text) or photo_yes(text):
        return True
    if pending_kind in ("owner_offer", "quantity") and _slot_words(text, answer=True) is not None:
        return True
    words = norm(text).split()
    if not words or len(words) > 3:
        return False
    # Every word must be the value itself (or filler): "M", "blue", "2nd", "M size andi".
    # "teal M teesukuntanu" is an order, not a bare answer: the planner reads it.
    return all(w in _ANSWER_FILLER or size_in(w) or colour_in(w) or parse_position(w) for w in words)


_ANSWER_FILLER = frozenset({"size", "saiju", "colour", "color", "rangu", "andi", "ok", "okay", "sare", "lo", "one",
                            "number", "no", "please", "pls", "kavali", "kaavali", "want", "సైజు", "రంగు", "అండి", "కావాలి"})


async def _expect_answer(
    inp: DialogueInput, state: DialogueState, original: DialogueState, catalogue: Catalogue, lang: Language,
    quote_kind: str, quote_ids: list[int],
) -> DialogueOutput | None:
    """A plain answer to our last question (`expect`, mirrored in `pending`)."""
    text = inp.text or ""
    if state.pending is None and state.expect is not None:
        state.pending = _pending_from_expect(state.expect, state)
    pending = state.pending
    if pending is None:
        return None
    yes = is_affirmative(text) or is_acknowledgement(text)
    if _service_open(state):
        if yes:
            return _service_handover(state.model_copy(deep=True), lang, "rule")
        if is_negative(text):
            new = state.model_copy(deep=True)
            new.pending = None
            return _out(t("ack", lang), "assistant", new, "thanks", "rule")
        return None  # sizes, counts, dates: the planner fills the service fields
    out = await _pending_answer(inp, state, catalogue, lang)
    if out is not None:
        return out
    if pending.kind == "owner_offer":
        if yes:
            return _handover(original.model_copy(deep=True), lang)
        if is_negative(text):
            return _out(t("ack", lang), "assistant", original.model_copy(deep=True), "thanks", "rule")
        return None
    if pending.kind == "relax" and pending.field and (yes or is_negative(text)):
        if is_negative(text):
            return _out(t("ack", lang), "assistant", original.model_copy(deep=True), "thanks", "rule")
        patch = FilterPatch()
        setattr(patch, pending.field,
                NumberPatch(op="clear") if pending.field == "budget" else TextPatch(op="clear"))
        return await _search(TurnAction(action="refine", filters=patch), inp, state, original, catalogue, lang, "rule")
    if is_negative(text):
        return _out(t("ack", lang), "assistant", original.model_copy(deep=True), "thanks", "rule")
    position = parse_position(text)
    if position is not None and (position > 3 or size_in(text)):
        position = None  # "32" is a waist size, not item 32 in a list of three
    if position is not None and pending.kind in ("reference", "question") and (pending.options or state.last_results):
        return await _reference(TurnAction(action="select", reference=Reference(kind="position", position=position)),
                                inp, state, original, catalogue, lang, quote_kind, quote_ids, "rule")
    size, colour = size_in(text), colour_in(text)
    if colour == "untagged":
        colour = None
    if (size or colour) and pending.kind == "question" and len(norm(text).split()) <= 3:
        patch = FilterPatch()
        if size:
            patch.size = TextPatch(op="set", value=size)
        if colour:
            patch.colour = TextPatch(op="set", value=colour)
        ids = list(pending.options)
        if len(ids) == 1 and pending.field is None:
            state.filters = apply_patch(state.filters, patch, False)
            return await _details(ids[0], TurnAction(action="details", detail_topic="availability", filters=patch),
                                  inp, state, catalogue, lang, "rule")
        return await _search(TurnAction(action="refine", filters=patch), inp, state, original, catalogue, lang, "rule")
    return None


async def _gate(
    inp: DialogueInput, state: DialogueState, original: DialogueState, catalogue: Catalogue, lang: Language,
    quote_kind: str, quote_ids: list[int],
) -> DialogueOutput | None:
    """Whole-message cases that never need the planner."""
    text = inp.text or ""
    unchanged = original.model_copy(deep=True)
    if _bare_media(text):
        kind = media_kind(text)
        return _out(t(f"media_{kind}" if kind else "clarify_unclear", lang), "assistant", unchanged,
                    "unsupported_media", "rule")
    if is_owner_request(text):
        if state.service is not None:
            return _service_handover(unchanged, lang, "rule")
        return _handover(unchanged, lang)
    switched = parse_language(text, "assistant")
    if switched:
        unchanged.language = switched
        return _out(t("language_switched", switched), "assistant", unchanged, "language_choice", "rule")
    kind = greeting_or_thanks(text)
    if kind == "greeting":
        return _out(t("greeting_active", lang), "assistant", unchanged, "greeting", "rule")
    if kind == "thanks":
        if is_closing(text):  # "that's it" / "nothing" / "ok bye": no open question is left behind
            unchanged.pending, unchanged.expect = None, None
        return _out(t("thanks", lang), "assistant", unchanged, "thanks", "rule")
    info = _shop_questions(text, original, lang, min_topics=1) if _pure_shop_question(text) else None
    if info is not None:
        return info
    phone = _phone_answer(text, lang)
    if phone:
        return _out(phone, "assistant", unchanged, "policy", "rule")
    if _asks_for_number(text):
        return _handover(unchanged, lang)
    pending_now = state.pending or _pending_from_expect(state.expect, state)
    if (state.pending or state.expect) and _plain_answer(text, pending_now.kind if pending_now else None):
        out = await _expect_answer(inp, state, original, catalogue, lang, quote_kind, quote_ids)
        if out is not None:
            return out
    if not (state.pending or state.expect) and is_acknowledgement(text):
        return _out(t("ack", lang), "assistant", unchanged, "thanks", "rule")
    return None


def _pure_shop_question(text: str) -> bool:
    """Only shop questions (address/hours/phone/Sunday): no clothing, size or budget words."""
    return bool(_shop_topics(text)) and not _categories_in(text) and not size_in(text) and not budget_in(text) \
        and len(norm(text).split()) <= 14


# ---- planner request ----------------------------------------------------------------------


async def _plan_request(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, lang: Language, quote_ids: list[int],
    shortlist: list[ProductFacts],
) -> PlanRequest:
    facts = await _facts(catalogue, [*state.last_results, *([state.selected] if state.selected else [])])
    last = [
        {"position": n, "id": pid, "label": label(facts[pid], lang) if pid in facts else ""}
        for n, pid in enumerate(state.last_results, 1)
    ]
    selected = None
    if state.selected is not None:
        sp = facts.get(state.selected)
        selected = {"id": state.selected, "label": label(sp, lang) if sp else ""}
    quoted = None
    if inp.quoted_text or inp.reply_to_id:
        quoted = {"text": (inp.quoted_text or "")[:300], "resolved_ids": list(quote_ids or [])}
    expect = state.expect or _expect_from_pending(state)
    return PlanRequest(
        language=lang,
        stage="assistant",
        expect=expect.model_dump() if expect else None,
        filters=state.filters.model_dump(exclude_none=True),
        last_results=last,
        selected=selected,
        quoted=quoted,
        forwarded=inp.is_forwarded,
        recent=list(inp.history[-MAX_HISTORY:]),
        shortlist=[short_item(p, lang) for p in shortlist],
        policies=_policies(),
        message=inp.text or "",
    )


async def _call_planner(planner: Planner, req: PlanRequest) -> PlanOutcome:
    try:
        outcome = await planner(req)
    except Exception:  # noqa: BLE001 - a planner must never raise; treat it as a provider failure
        return PlanOutcome(plan=None, error="provider")
    if outcome.plan is not None:
        try:
            outcome.plan = sanitize_plan(outcome.plan, req)  # idempotent; guards injected planners
        except Exception:  # noqa: BLE001
            return PlanOutcome(plan=None, error="schema", latency_ms=outcome.latency_ms)
        # Steps only (no customer text): what the model decided, for debugging odd replies.
        _plan_log.info("plan %s", outcome.plan.model_dump_json(exclude_defaults=True, exclude={"draft_reply"}))
    return outcome


# ---- step execution -----------------------------------------------------------------------


def _sets_only(p: FilterPatch) -> FilterPatch:
    out = FilterPatch()
    for f in FILTER_FIELDS:
        if getattr(p, f).op == "set":
            setattr(out, f, getattr(p, f))
    return out


def _step_size_colour(step: Step) -> tuple[str | None, str | None]:
    size = step.filters.size.value if step.filters.size.op == "set" else None
    colour = step.filters.colour.value if step.filters.colour.op == "set" else None
    if colour is not None and colour not in COLOUR_INFO:
        colour = None
    return size, colour


async def _policy_step(topics: list[str], text: str, state: DialogueState, catalogue: Catalogue,
                       lang: Language) -> DialogueOutput:
    """Configured shop facts for location/hours (every one the text asks, phone included);
    a discount question states the listed price of the product in view; the rest: owner offer."""
    topics = list(dict.fromkeys(topics or ["other"]))
    parts: list[str] = []
    unknown: list[str] = []
    shown: list[int] = []
    info = _shop_multi(text, lang) if any(tp in ("location", "hours") for tp in topics) else None
    if info:
        parts.append(info)
    owner_offer = False
    for tp in topics:
        if tp in ("location", "hours"):
            if info:
                continue
            x = _shop_info(tp, lang)
            if x:
                parts.append(x)
            else:
                unknown.append(tp)
        elif tp == "discount":
            current = state.selected if state.selected is not None else (
                state.last_results[0] if len(state.last_results) == 1 else None)
            p = (await _facts(catalogue, [current])).get(current) if current is not None else None
            if p is not None and p.price is not None and not p.archived:
                parts.append(render_bargain(p, lang))
                shown, owner_offer = [p.id], True
            else:
                unknown.append(tp)
        else:
            unknown.append(tp)
    if unknown:
        names = [t(f"topic_{tp}", lang) for tp in unknown]
        joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" {t('and_word', lang)} " + names[-1]
        parts.append(t("policy_unknown", lang, topic=joined))
        owner_offer = True
    state.pending = Pending(kind="owner_offer") if owner_offer else None
    return _out("\n".join(parts), "assistant", state, "policy", "model", shown_product_ids=shown)


def _more_request(text: str, state: DialogueState) -> bool:
    """A next-page request for the current search: "show more", "inka chupinchu", "any more?"
    (no other clothing type named, something already shown)."""
    if not state.last_results or browse_clears(text):
        return False
    if any(c != state.filters.category for c in _categories_in(text)) or style_in(text):
        return False
    return browse_request(text) == "more" or bool(_MORE_ONLY.fullmatch(norm(text)))


_MORE_ONLY = re.compile(r"(show |any |some )?(me )?(more|inka|inkaa|inkem|next)( (please|pls|chupinchu|chupinchandi|chupu|unnaya|unnaa|undha|items|options|designs))?\??")
_MORE_TEXT = re.compile(r"\b(more|inka|inkaa|inkem|next)\b|ఇంకా|ఇంకేం", re.IGNORECASE)


async def _cheapest_step(
    step: Step, state: DialogueState, catalogue: Catalogue, lang: Language, text: str = ""
) -> DialogueOutput:
    """The cheapest in-stock product. Named ids: the cheapest of those. A clothing type or style
    in the message ("cheapest vest", "cheapest hoodie you have"): the whole catalogue, and the
    reply says what it is the cheapest of. Otherwise: the shown results, else the current search."""
    from app.whatsapp_catalogue import eligible
    from app.whatsapp_replies import _filter_summary

    patch = _sets_only(_grounded(_text_category_patch(step.filters, text), text))
    # The model sometimes copies the answer's own facts into the filters ("cheapest vest" ->
    # brand RKG, white, M, ₹63): only constraints the customer said count.
    if patch.size.op == "set" and not size_in(text):
        patch.size = TextPatch()
    if patch.colour.op == "set" and colour_in(text) in (None, "untagged"):
        patch.colour = TextPatch()
    if patch.budget.op == "set" and not budget_in(text):
        patch.budget = NumberPatch()
    if patch.audience.op == "set" and not re.search(r"\b(men|mens|women|ladies|gents|boys|girls|kids)\b", text.lower()):
        patch.audience = TextPatch()
    other_type = patch.category.op == "set" and patch.category.value != state.filters.category
    wanted = apply_patch(Filters() if other_type else state.filters, patch, other_type)

    def usable(pool: list[ProductFacts]) -> list[ProductFacts]:
        # The customer's own constraints ("under 300 for men") still apply: an item with an
        # unknown audience or over budget is never "the cheapest for men under ₹300".
        out = [p for p in pool if p.price is not None and not p.archived and p.available()]
        return [p for p in out if eligible(p, wanted)] if not wanted.is_empty() else out

    # A clothing type or style in the message means the whole stock, even when the model also
    # named some shown ids ("whats the cheapest hoodie you have").
    whole = patch.category.op == "set" or patch.style.op == "set" or not state.last_results
    named = step.product_ids if len(step.product_ids) >= 2 and not whole else []
    if named:
        cands = usable(await _options(catalogue, named))
    elif not whole:
        cands = usable(await _options(catalogue, list(state.last_results)))
        whole = not cands  # nothing shown fits ("cheapest one under 300"): look at the whole stock
    if whole:
        cands = usable(await catalogue.search(wanted, 30))
    if not cands:
        if whole and not wanted.is_empty():
            blocking = await diagnose_no_match(catalogue, wanted)
            state.filters, state.last_no_match = wanted, True
            state.pending = Pending(kind="relax", field=blocking) if blocking else None
            return _out(render_no_match(wanted, blocking, 0, lang), "assistant", state, "search", "model")
        return _out(render_clarify("missing_item", [], lang), "assistant", state, "clarify", "model")
    p = min(cands, key=lambda x: x.price)
    state.selected, state.selected_colour, state.pending = p.id, _single_colour(p, Filters()), None
    if whole:
        state.filters = wanted
        reply = t("cheapest_in", lang, summary=_filter_summary(wanted, lang), name=_pname(p, lang), price=price(p))
    else:
        reply = t("cheapest_of_shown", lang, name=_pname(p, lang), price=price(p))
    return _out(reply, "assistant", state, "details", "model", shown_product_ids=[p.id])


async def _run_step(
    step: Step, inp: DialogueInput, state: DialogueState, catalogue: Catalogue, lang: Language,
    quote_kind: str, quote_ids: list[int], expect_before: Expect | None,
) -> list[DialogueOutput]:
    """Execute one planner step with the existing renderers. `state` is this turn's working
    copy; each output carries the state after the step."""
    a = step.action
    original = state.model_copy(deep=True)
    original.pending = None
    unchanged = original.model_copy(deep=True)
    rb = "model"
    if a == "search" and _more_request(inp.text or "", state):
        a = "browse"  # "show more" / "inka chupinchu" is the next page, never a fresh search
    if a == "search":
        action = TurnAction(action="search", filters=step.filters, new_request=step.new_request)
        return [await _search(action, inp, state, original, catalogue, lang, rb)]
    if a == "browse":
        text = inp.text or ""
        sets = _sets_only(_text_category_patch(step.filters, text))
        more = (expect_before is not None and expect_before.kind == "more" and expect_before.field == "browse") or (
            browse_request(text) == "more" or bool(_MORE_TEXT.search(text)))
        other_type = sets.category.op == "set" and sets.category.value != state.filters.category
        # "show more" / "inka chupinchu" is the next page of the same search (same clothing type);
        # "anni"/"vere" (everything / other things) or a new type starts afresh.
        fresh = not more or browse_clears(text) or other_type
        base = apply_patch(Filters() if fresh else state.filters, sets, fresh)
        return [await _browse(more and not fresh, True, None, state, catalogue, lang, base=base)]
    if a in ("details", "photo"):
        topic = "photo" if a == "photo" else (step.detail_topic or "general")
        action = TurnAction(action="details", detail_topic=topic, filters=step.filters)
        if step.product_ids:
            outs = []
            for pid in step.product_ids[:2]:
                out = await _details(pid, action, inp, state, catalogue, lang, rb)
                state = out.state.model_copy(deep=True)
                outs.append(out)
            return outs
        action.reference = Reference(kind="this")
        return [await _reference(action, inp, state, original, catalogue, lang, quote_kind, quote_ids, rb)]
    if a == "order":
        size, colour = _step_size_colour(step)
        # The customer's own words win: the model may leave out a colour it can't see in stock
        # ("teal M teesukuntanu" when only wine exists), and an order must never change colour.
        said_colour = colour_in(inp.text or "")
        size = size or size_in(inp.text or "")
        colour = colour or (said_colour if said_colour != "untagged" else None)
        ids = list(step.product_ids)
        if len(ids) > 1:
            fits = [p.id for p in await _options(catalogue, ids) if p.available(size, colour)]
            ids = fits if len(fits) == 1 else ids
        if len(ids) > 1:
            return [await _clarify_reference(ids[:3], state, catalogue, lang, rb)]
        qty = quantity_in(inp.text or "")
        if ids:
            out = await _purchase_start(state, catalogue, lang, "single", ids, size=size, colour=colour, quantity=qty)
        else:
            out = await _purchase_start(state, catalogue, lang, quote_kind, quote_ids, size=size, colour=colour,
                                        quantity=qty)
        if out is None:
            return [_out(render_clarify("missing_item", [], lang), "assistant", unchanged, "clarify", rb)]
        return [out]
    if a == "compare":
        ids = step.product_ids if len(step.product_ids) >= 2 else list(state.last_results)
        found = await _options(catalogue, ids[:2])
        if len(found) < 2:
            return [_out(render_clarify("missing_item", found, lang), "assistant", unchanged, "clarify", rb)]
        return [_compare_two(found[0], found[1], inp.text or "", state, lang)]
    if a == "cheapest":
        return [await _cheapest_step(step, state, catalogue, lang, inp.text or "")]
    if a == "service":
        action = TurnAction(action="service_enquiry", service=step.service)
        if step.service == ServiceFields() and _service_open(state):
            return [_service_note(inp.text or "", state, lang, rb)]
        return [_service_enquiry(action, inp, state, original, lang, rb)]
    if a == "policy":
        return [await _policy_step(list(step.policy_topics), inp.text or "", state, catalogue, lang)]
    if a == "owner":
        if state.service is not None:
            return [_service_handover(unchanged, lang, rb)]
        return [_handover(unchanged, lang, rb)]
    if a == "language" and step.language:
        unchanged.language = step.language
        return [_out(t("language_switched", step.language), "assistant", unchanged, "language_choice", rb)]
    if a == "greeting":
        return [_out(t("greeting_active", lang), "assistant", unchanged, "greeting", rb)]
    if a == "thanks":
        return [_out(t("thanks", lang), "assistant", unchanged, "thanks", rb)]
    if a == "ack":
        return [_out(t("ack", lang), "assistant", unchanged, "thanks", rb)]
    if a == "unrelated":
        return [_out(t("unrelated", lang), "assistant", unchanged, "unrelated", rb)]
    if a == "answer_expect" and expect_before is not None:
        if expect_before.kind == "service_field" and state.service is not None:
            return [_service_note(step.value or inp.text or "", state, lang, rb)]
        text = inp.text or ""
        said = step.value or {"yes": "haa", "no": "vaddu"}.get(step.answer or "", "")
        if (
            step.answer == "yes"
            and not step.value
            and expect_before.kind in ("owner", "order")
            and not (is_affirmative(text) or is_acknowledgement(text))
        ):
            # Handing the chat over (or ordering) needs a real "yes" from the customer; "modatidi"
            # ("the first one") is a choice, not consent.
            said = ""
            position = parse_position(text)
            if position is not None and 1 <= position <= 3 and not size_in(text) and state.last_results:
                return [await _reference(TurnAction(action="select", reference=Reference(kind="position", position=position)),
                                         inp, state, original, catalogue, lang, quote_kind, quote_ids, rb)]
        if said:
            state.expect = expect_before
            out = await _expect_answer(_replace(inp, text=said), state, original, catalogue, lang, quote_kind,
                                       quote_ids)
            if out is not None:
                return [out]
    return [_out(render_clarify("unclear", [], lang), "assistant", unchanged, "clarify", rb)]


def _asks(reply: str) -> bool:
    return "?" in reply or "？" in reply


def _infer_expect(steps: list[Step], state: DialogueState) -> Expect | None:
    """What a drafted reply most likely asks when the templates asked nothing: shown results
    without a size -> the size; one product in view with a photo -> the photo."""
    if any(s.action in ("search", "browse") for s in steps) and state.last_results and not state.filters.size:
        return Expect(kind="size", product_ids=list(state.last_results)[:3])
    return None


# ---- the v3 assistant turn ----------------------------------------------------------------


async def _assistant_v3(
    inp: DialogueInput, state: DialogueState, catalogue: Catalogue, interpret: Interpreter, planner: Planner
) -> DialogueOutput:
    original = state.model_copy(deep=True)
    original.pending = None
    text = inp.text or ""
    lang = _lang(state, text)

    split = split_language(text) if parse_language(text, "assistant") is None else None
    if split is not None:
        lang, text = split
        state.language = original.language = lang
        inp = _replace(inp, text=text)
    inp = _replace(inp, text=text, stage="assistant", state=state)

    quote_kind, quote_ids = await _resolve_quote(inp, state, catalogue)

    gated = await _gate(inp, state, original, catalogue, lang, quote_kind, quote_ids)
    if gated is not None:
        return gated

    shortlisted = await shortlist(catalogue, text, state)
    req = await _plan_request(inp, state, catalogue, lang, quote_ids, shortlisted)
    outcome = await _call_planner(planner, req)
    if outcome.plan is None:
        # Both AIs are down: the high-confidence keyword fallback, else an honest "try again".
        if _service_open(state) and not _shopping_switch(text):
            out = _service_note(text, state, lang, "fallback")
        else:
            out = await _fallback(inp, original, catalogue, lang, quote_kind, quote_ids, outcome.error)
        out.provider_error = outcome.error
        return out

    expect_before = state.expect or _expect_from_pending(state)
    plan = outcome.plan
    steps = list(plan.steps)[:MAX_STEPS]
    outs: list[DialogueOutput] = []
    work = state
    for step in steps:
        step_lang = work.language or lang
        for out in await _run_step(step, inp, work, catalogue, step_lang, quote_kind, quote_ids, expect_before):
            outs.append(out)
            work = out.state.model_copy(deep=True)
        if outs and (outs[-1].handover or outs[-1].stage == "human"):
            break  # the chat now belongs to the owner: nothing after the handover
    final = outs[-1]
    lang = final.state.language or lang

    parts: list[str] = []
    for out in outs:
        if out.reply and out.reply not in parts:
            parts.append(out.reply)
    shown = list(dict.fromkeys(i for out in outs for i in out.shown_product_ids))
    options = list(dict.fromkeys(i for out in outs for i in out.option_product_ids))
    images: list[OutgoingImage] = []
    for out in outs:
        for img in out.images:
            if len(images) < MAX_IMAGES and all(img.product_id != x.product_id for x in images):
                images.append(img)
    handover = any(o.handover or o.stage == "human" for o in outs)
    leads: list[dict[str, Any]] = []
    for out in outs:
        for lead in out.leads:
            if lead not in leads:
                leads.append(lead)
    result = _out(
        "\n".join(parts[:MAX_PARTS]) or t("clarify_unclear", lang),
        "human" if handover else final.stage,
        final.state,
        outs[0].action,
        "model",
        shown_product_ids=shown,
        option_product_ids=options,
        images=images,
        handover=handover,
        leads=leads,
    )

    draft = (plan.draft_reply or "").strip()
    # Order summaries and the size/colour/quantity questions before them are always the templates
    # (exact item, × quantity, price): never a draft.
    ordering = any(s.action == "order" for s in steps) or any(l.get("kind") == "order" for l in leads) or (
        final.state.pending is not None and final.state.pending.kind in ("quantity", "owner_offer"))
    if draft and not handover and not ordering:
        # A draft may only talk about products the database actually returned this turn. For
        # searches that is the result list (which already applies "for men", budget, size...), not
        # whatever ids the model put on the step; named-product steps keep their ids.
        named_steps = ("details", "photo", "order", "compare", "answer_expect")
        ids = list(dict.fromkeys([*shown, *options, *(i for s in steps if s.action in named_steps for i in s.product_ids)]))
        used = await _options(catalogue, ids)
        titles = {x for p in [*shortlisted, *used] for x in (p.title_en, p.title_te) if x}
        try:
            check = check_reply(
                draft, lang, used, catalogue_titles=titles, budget=final.state.filters.budget,
                shop_facts=_shop_settings(), customer_text=text,
            )
        except Exception:  # noqa: BLE001 - a checker bug must never send an unchecked draft
            check = None
        # A draft that found products but names none of them ("I'll show you shirts") would hide the
        # real list: send the templates (which list them) instead.
        searched = any(s.action in ("search", "browse", "cheapest", "compare") for s in steps)
        if check is not None and check.ok and searched and result.shown_product_ids:
            low_draft = draft.lower()
            shown_facts = [p for p in used if p.id in result.shown_product_ids]
            if not any((p.title_en and p.title_en.lower()[:24] in low_draft) or (p.title_te and p.title_te[:16] in draft)
                       for p in shown_facts):
                check = None
                result.draft_problems = ["no_products_named"]
        if check is not None and check.ok:
            result.reply = draft
            result.draft_used = True
            # Products the accepted draft talks about are what the customer now sees: record them,
            # so "haa" / "adi" next turn points at the same item (and reports stay truthful).
            low = draft.lower()
            named = [p.id for p in used if (p.title_en and p.title_en.lower() in low) or (p.title_te and p.title_te in draft)]
            if named:
                result.shown_product_ids = list(dict.fromkeys([*result.shown_product_ids, *named]))
                if not set(named) <= set(final.state.last_results):
                    final.state.last_results = list(dict.fromkeys(named))[:3]
                if len(set(named)) == 1:
                    final.state.selected = named[0]
            if not _asks(draft):
                # The template's question was not sent: never resolve a later "haa" against it.
                final.state.pending = None
            elif final.state.pending is None:
                inferred = _infer_expect(steps, final.state)
                final.state.pending = _pending_from_expect(inferred, final.state)
        elif not result.draft_problems:
            result.draft_problems = list(check.problems) if check is not None else ["checker_error"]
    return result
