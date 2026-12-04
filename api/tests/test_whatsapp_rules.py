"""Deterministic pre-model rules (chunk R). Pure: no DB, no AI."""

import pytest

from app.whatsapp_rules import (
    detail_topic_hint,
    explicit_clears,
    greeting_or_thanks,
    is_affirmative,
    is_negative,
    is_owner_request,
    media_kind,
    norm,
    parse_choice,
    parse_language,
    parse_position,
    resolve_quote,
    rule_action,
)
from app.whatsapp_types import DeliveryRef, DialogueInput, DialogueState, Pending


def turn(text, stage="assistant", state=None, **kw):
    return rule_action(DialogueInput(text=text, stage=stage, state=state or DialogueState(), **kw))


# ------------------------------------------------------------------ norm / media


def test_norm():
    assert norm("  Hiiii!!  THERE ") == "hi there"
    assert norm("Don't") == "dont"
    assert norm("షాప్‌కి") == "షాప్కి"
    assert norm("1️⃣") == "1"
    assert norm(None) == ""
    assert norm("good") == "good"


@pytest.mark.parametrize(
    "text,kind",
    [
        ("[Photo]", "photo"),
        ("[Photo] blue shirt?", "photo"),
        ("[Voice note]", "voice"),
        ("[Video]", "video"),
        ("[Document]", "document"),
        ("photo please", None),
        ("", None),
    ],
)
def test_media_kind(text, kind):
    assert media_kind(text) == kind


# ------------------------------------------------------------------ language


@pytest.mark.parametrize(
    "text,lang",
    [
        ("Telugu", "te"),
        ("తెలుగు", "te"),
        ("తెలుగులో చెప్పండి", "te"),
        ("telugu lo cheppandi", "te"),
        ("English", "en"),
        ("english please", "en"),
        ("English lo matladandi", "en"),
        ("Tenglish", "tenglish"),
        ("/tenglish", "tenglish"),
        ("/te", "te"),
        ("/en", "en"),
        ("Telugu English letters lo cheppu", "tenglish"),
        ("telugu in english letters", "tenglish"),
        ("telugu english mix", "tenglish"),
        ("Telugu or English?", None),
        ("en", None),
        ("blue hoodie", None),
        ("telugu shirt", None),
    ],
)
def test_parse_language_words(text, lang):
    assert parse_language(text, "assistant") == lang
    assert parse_language(text, "language") == lang


def test_language_digits_only_in_language_stage():
    assert parse_language("1", "language") == "te"
    assert parse_language("2", "language") == "en"
    assert parse_language("3", "language") == "tenglish"
    assert parse_language("4", "language") is None
    for stage in ("idle", "choice", "assistant"):
        assert parse_language("2", stage) is None


# ------------------------------------------------------------------ choice / owner


@pytest.mark.parametrize(
    "text,choice",
    [
        ("assistant", "assistant"),
        ("Bot is fine", "assistant"),
        ("shopping assistant please", "assistant"),
        ("assistant help kavali", "assistant"),
        ("అసిస్టెంట్ చాలు", "assistant"),
        ("owner", "owner"),
        ("shop owner", "owner"),
        ("owner tho matladali", "owner"),
        ("ఓనర్‌తో మాట్లాడాలి", "owner"),
        ("యజమాని", "owner"),
        ("talk to a real person", "owner"),
        ("bot or owner", None),
        ("Bot is fine. Need blue Adidas hoodie XL below 800.", None),
    ],
)
def test_parse_choice_words(text, choice):
    assert parse_choice(text, "choice") == choice


def test_choice_digits_only_in_choice_stage():
    assert parse_choice("1", "choice") == "assistant"
    assert parse_choice("2", "choice") == "owner"
    assert parse_choice("2", "assistant") is None
    assert parse_choice("1", "language") is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("owner", True),
        ("speak to owner", True),
        ("I want to talk to the owner please", True),
        ("Owner kavali anna", True),
        ("ఓనర్", True),
        ("human", True),
        ("2", False),
        ("owner, what is the price of the hoodie", False),
        ("assistant", False),
    ],
)
def test_is_owner_request(text, expected):
    assert is_owner_request(text) is expected


# ------------------------------------------------------------------ greeting / thanks


@pytest.mark.parametrize(
    "text,kind",
    [
        ("Hi", "greeting"),
        ("hiiii", "greeting"),
        ("Hello sir", "greeting"),
        ("namaskaram andi", "greeting"),
        ("హాయ్", "greeting"),
        ("నమస్కారం", "greeting"),
        ("good morning", "greeting"),
        ("thanks", "thanks"),
        ("Thank you so much", "thanks"),
        ("ok thanks", "thanks"),
        ("dhanyavadalu", "thanks"),
        ("ధన్యవాదాలు", "thanks"),
        ("🙏", "thanks"),
        ("Hi need hoodie", None),
        ("Hi, blue hoodie XL", None),
        ("good", None),
        ("no thanks", "thanks"),  # a polite closing
        ("ok", None),
    ],
)
def test_greeting_or_thanks(text, kind):
    assert greeting_or_thanks(text) == kind


# ------------------------------------------------------------------ position


@pytest.mark.parametrize(
    "text,pos",
    [
        ("1", 1),
        ("2", 2),
        ("first", 1),
        ("the first one", 1),
        ("2nd one", 2),
        ("second", 2),
        ("rendo di", 2),
        ("rendodi kavali", 2),
        ("రెండో", 2),
        ("రెండోది", 2),
        ("modati", 1),
        ("మొదటిది చూపించండి", 1),
        ("third", 3),
        ("moodo di", 3),
        ("option 3", 3),
        ("no 2", 2),
        ("5", 5),
        ("1 and 2", None),
        ("second hoodie in blue", None),
        ("size 2", None),
        ("hello", None),
    ],
)
def test_parse_position(text, pos):
    assert parse_position(text) == pos


# ------------------------------------------------------------------ yes / no


@pytest.mark.parametrize("text", ["yes", "Yes please", "ok", "okay sure", "sare", "avunu", "అవును", "సరే", "haa", "👍", "go ahead"])
def test_affirmative(text):
    assert is_affirmative(text)
    assert not is_negative(text)


@pytest.mark.parametrize("text", ["no", "No thanks", "vaddu", "వద్దు", "ledu", "not needed", "nope", "👎"])
def test_negative(text):
    assert is_negative(text)
    assert not is_affirmative(text)


@pytest.mark.parametrize("text", ["yes blue XL", "what is the price", ""])
def test_neither_yes_nor_no(text):
    assert not is_affirmative(text)
    assert not is_negative(text)


# ------------------------------------------------------------------ explicit clears


@pytest.mark.parametrize(
    "text,fields",
    [
        ("any brand", {"brand"}),
        ("edaina brand", {"brand"}),
        ("brand edaina parledu", {"brand"}),
        ("any size", {"size"}),
        ("size edaina ok", {"size"}),
        ("any colour any brand", {"colour", "brand"}),
        ("ఏ బ్రాండ్ అయినా పర్లేదు", {"brand"}),
        ("రంగు ఏదైనా", {"colour"}),
        ("no budget", {"budget"}),
        ("brand doesn't matter", {"brand"}),
        ("any brand, budget 200", {"brand"}),
        ("blue brand", set()),
        ("budget 200", set()),
    ],
)
def test_explicit_clears(text, fields):
    assert explicit_clears(text) == fields


# ------------------------------------------------------------------ detail topic


@pytest.mark.parametrize(
    "text,topic",
    [
        ("price?", "price"),
        ("how much", "price"),
        ("dhara entha", "price"),
        ("ధర ఎంత", "price"),
        ("What material?", "fabric"),
        ("Dani fabric enti?", "fabric"),
        ("sizes?", "sizes"),
        ("which colours", "colours"),
        ("రంగులు", "colours"),
        ("stock unda", "availability"),
        ("photo pampandi", "photo"),
        ("chest measurement", "measurements"),
        ("more details", "general"),
        ("hello", None),
    ],
)
def test_detail_topic_hint(text, topic):
    assert detail_topic_hint(text) == topic


# ------------------------------------------------------------------ quotes

TITLES = {1: ("Adidas Cotton Hoodie", "అడిడాస్ కాటన్ హూడీ"), 2: "Formal Shirt", 3: "Green Raincoat", 9: "Other Chat Item"}


def quote_state():
    return DialogueState(
        last_results=[1, 2],
        refs=[DeliveryRef(m="text-1", p=[1, 2]), DeliveryRef(m="img-1", p=[1], c="blue"), DeliveryRef(m="old", p=[3])],
    )


def test_resolve_quote_by_message_id():
    s = quote_state()
    assert resolve_quote(s, "text-1", None) == ("multi", [1, 2])
    assert resolve_quote(s, "img-1", "[Photo] whatever") == ("single", [1])
    assert resolve_quote(s, "old", None) == ("single", [3])


def test_resolve_quote_unknown_id_never_searches_elsewhere():
    s = quote_state()
    assert resolve_quote(s, "someone-else", None) == ("unknown", [])
    assert resolve_quote(s, "someone-else", "Other Chat Item", TITLES) == ("unknown", [])


def test_resolve_quote_by_title():
    s = quote_state()
    assert resolve_quote(s, None, "[Photo] Adidas Cotton Hoodie", TITLES) == ("single", [1])
    assert resolve_quote(s, None, "అడిడాస్ కాటన్ హూడీ", TITLES) == ("single", [1])
    assert resolve_quote(s, None, "Formal Shirt\n₹999", TITLES) == ("single", [2])
    # id 9 was never shown in this chat
    assert resolve_quote(s, None, "Other Chat Item", TITLES) == ("none", [])
    assert resolve_quote(s, None, "hello", TITLES) == ("none", [])
    assert resolve_quote(s, None, "[Photo] Adidas Cotton Hoodie") == ("none", [])
    # unknown id but the quoted text is one of this chat's products
    assert resolve_quote(s, "lost-id", "[Photo] Adidas Cotton Hoodie", TITLES) == ("single", [1])


def test_resolve_quote_duplicate_titles_is_multi():
    s = DialogueState(last_results=[1, 2])
    assert resolve_quote(s, None, "Hoodie", {1: "Hoodie", 2: "hoodie"}) == ("multi", [1, 2])
    assert resolve_quote(DialogueState(), None, None) == ("none", [])


# ------------------------------------------------------------------ rule_action


def test_two_means_three_things_by_stage():
    a = turn("2", stage="language")
    assert a.action == "language_choice" and a.language == "en"
    a = turn("2", stage="choice")
    assert a.action == "owner_choice"
    a = turn("2", stage="assistant", state=DialogueState(last_results=[7, 3]))
    assert a.action == "select" and a.reference.kind == "position" and a.reference.position == 2
    assert turn("2", stage="assistant") is None  # nothing to pick from
    assert turn("2", stage="idle") is None


def test_rule_language_paths():
    assert turn("/tenglish", stage="idle").language == "tenglish"
    a = turn("Telugu English letters lo cheppu", stage="language")
    assert a.action == "language_choice" and a.language == "tenglish"
    a = turn("telugu lo cheppandi", stage="assistant")
    assert a.action == "language_choice" and a.language == "te"
    assert turn("1", stage="language").language == "te"


def test_rule_choice_paths():
    assert turn("1", stage="choice").action == "assistant_choice"
    assert turn("Bot is fine", stage="choice").action == "assistant_choice"
    assert turn("Bot is fine. Need blue Adidas hoodie XL below 800.", stage="choice") is None
    assert turn("ఓనర్", stage="assistant").action == "owner_choice"
    assert turn("owner", stage="language").action == "owner_choice"
    assert turn("bot", stage="assistant") is None  # only meaningful while choosing


def test_rule_greeting_vs_mixed():
    assert turn("Hi").action == "greeting"
    assert turn("Hi", stage="idle").action == "greeting"
    assert turn("Hi need hoodie") is None
    assert turn("Hi, blue hoodie XL") is None
    assert turn("Thank you").action == "thanks"


def test_rule_media():
    for text in ("[Photo]", "[Voice note]", "[Video]", "[Document]"):
        assert turn(text).action == "unsupported_media"
        assert turn(text, stage="language").action == "unsupported_media"
    assert turn("[Photo] do you have this in XL") is None  # caption goes to the model


def test_rule_pending_relax():
    s = DialogueState(pending=Pending(kind="relax", field="brand"))
    a = turn("yes", state=s)
    assert a.action == "refine"
    assert a.filters.brand.op == "clear" and a.filters.size.op == "keep" and a.filters.budget.op == "keep"
    a = turn("any size", state=s)
    assert a.filters.size.op == "clear" and a.filters.brand.op == "keep"
    a = turn("edaina brand parledu", state=s)
    assert a.filters.brand.op == "clear"
    assert turn("no", state=s) is None
    b = DialogueState(pending=Pending(kind="relax", field="budget"))
    assert turn("ok", state=b).filters.budget.op == "clear"


def test_rule_whole_message_clears_without_pending():
    a = turn("any size")
    assert a.action == "refine" and a.filters.size.op == "clear"
    assert turn("any brand, budget 200") is None


def test_rule_owner_offer():
    s = DialogueState(pending=Pending(kind="owner_offer"))
    assert turn("yes please", state=s).action == "owner_choice"
    assert turn("ok", state=s).action == "owner_choice"
    # Without a pending question "ok" is only an acknowledgement (rendered as "ack"), never yes.
    assert turn("ok", state=DialogueState()).action == "thanks"
    assert turn("no", state=s) is None


def test_rule_position_with_pending_options_and_bounds():
    s = DialogueState(pending=Pending(kind="reference", options=[4, 5]))
    a = turn("రెండో", state=s)
    assert a.action == "select" and a.reference.position == 2
    a = turn("5", state=DialogueState(last_results=[1, 2]))
    assert a.action == "clarify" and a.clarify_reason == "ambiguous_reference"


def test_rule_position_inside_quoted_multi_message():
    s = DialogueState(last_results=[3], refs=[DeliveryRef(m="t1", p=[7, 8])])
    a = turn("second", state=s, reply_to_id="t1")
    assert a.action == "select" and a.reference.kind == "product_id" and a.reference.product_id == 8
    assert turn("third", state=s, reply_to_id="t1").action == "clarify"
    assert turn("second", state=s, reply_to_id="unknown-id") is None


def test_rule_unknown_falls_through():
    assert turn("blue hoodie XL under 800") is None
    assert turn("asdfgh") is None
    assert turn("") is None


# ---------------------------------------------------------------- customer-testing helpers


def test_acknowledgement_purchase_browse_helpers():
    from app.whatsapp_rules import (
        browse_request,
        colour_in,
        is_acknowledgement,
        is_purchase_intent,
        mentions_language,
        number_answer,
        size_in,
    )

    for text in ("ok", "k", "haa", "hmm", "ok anna", "👍", "ఓకే", "సరే", "హా", "sorry"):
        assert is_acknowledgement(text), text
    assert not is_acknowledgement("ok blue shirt") and not is_acknowledgement("thanks")
    for text in ("teesukuntanu", "idi kavali", "naaku idi kavali", "I'll take it", "book cheyyandi",
                 "order", "confirm", "తీసుకుంటాను", "ఇది కావాలి"):
        assert is_purchase_intent(text), text
    for text in ("shirt kavali", "idi vaddu", "kavali", "blue hoodie"):
        assert not is_purchase_intent(text), text
    assert browse_request("anni chupinchu") == "all" and browse_request("what do you have") == "all"
    assert browse_request("inka em unnai") == "more" and browse_request("ఇంకా ఏమున్నాయి") == "more"
    assert browse_request("shirt chupinchu") is None and browse_request("undi") is None
    assert size_in("M size unda") == "M" and size_in("L size?") == "L" and size_in("xxl") == "2XL"
    assert size_in("i am fine") is None
    assert colour_in("black undaa") == "black" and colour_in("hello") is None
    assert number_answer("ఒకటి") == 1 and number_answer("20 pieces") == 20 and number_answer("1 or 2") is None
    assert mentions_language("tellugu lo") and mentions_language("inglish") and not mentions_language("shirt")


def test_owner_request_short_message_with_owner_word():
    assert is_owner_request("owner number ivvu bro")
    assert is_owner_request("anna owner tho matladali")
    assert not is_owner_request("owner, what is the price of the hoodie")


# ---------------------------------------------------------------- quantity answers / closing


@pytest.mark.parametrize("text, n", [("10 quantity", 10), ("10 qty", 10), ("qty 10", 10), ("10 pcs", 10),
                                     ("10 pieces", 10), ("i want 10", 10), ("give me 3", 3), ("2", 2)])
def test_quantity_answers(text, n):
    from app.whatsapp_rules import quantity_in

    assert quantity_in(text, answer=True) == n


@pytest.mark.parametrize("text", ["white 32 kavali", "32 waist", "M size", "blue shirt"])
def test_quantity_not_read_from_sizes(text):
    from app.whatsapp_rules import quantity_in

    assert quantity_in(text, answer=True) is None
    assert quantity_in(text) is None


@pytest.mark.parametrize("text", ["That's it thank you", "that's it", "thats it", "nothing", "no thanks",
                                  "no thank you", "ok bye", "inka emi vaddu", "chaalu", "ఇంకేమీ వద్దు",
                                  "సరిపోతుంది"])
def test_closing_phrases_are_thanks(text):
    assert greeting_or_thanks(text) == "thanks"


@pytest.mark.parametrize("text", ["no", "vaddu", "emi", "inka emi", "inka emi undi", "2 chalu", "it",
                                  "nothing in blue?", "bye the way shirt"])
def test_not_closing(text):
    assert greeting_or_thanks(text) is None
