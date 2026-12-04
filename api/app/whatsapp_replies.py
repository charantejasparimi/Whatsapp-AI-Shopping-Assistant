"""Server-side reply rendering for the WhatsApp assistant (version 2).

The language model never writes customer-facing text. It only picks a typed action; these
pure functions turn verified catalogue facts (ProductFacts) into short replies in English,
Telugu (script) or Tenglish (Telugu in Latin letters).

Rules kept here:
- one or two short sentences plus at most three compact product lines;
- at most one question per reply;
- prices, fabrics, sizes and colours come only from ProductFacts; a missing fact is named as
  not recorded with an owner offer, never guessed;
- handover text never promises that the owner is available right away.

No database, network or AI calls. See docs/whatsapp-agent/v2-implementation-plan.md §3.B.
"""

import re
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

from app.palette import COLOUR_INFO, UNTAGGED, size_sort
from app.whatsapp_types import (
    ClarifyReason,
    DetailTopic,
    FilterField,
    Filters,
    Language,
    PolicyTopic,
    ProductFacts,
    ServiceFields,
    Variant,
)

# Every key has en, te (Telugu script) and tenglish (Telugu in Latin letters).
# Slots use str.format; values are inserted verbatim (never re-formatted).
TEMPLATES: dict[str, dict[Language, str]] = {
    # ---- onboarding -------------------------------------------------------------------
    # One fixed bilingual text: the language is not known yet.
    "welcome_language": dict.fromkeys(
        ("en", "te", "tenglish"),
        "Namaskaram! Welcome to our shop. Please choose your language.\n"
        "నమస్కారం! మీకు ఏ భాష కావాలి?\n"
        "1 — తెలుగు\n2 — English\n3 — Tenglish (Telugu in English letters)\n"
        "Reply 1, 2 or 3.",
    ),
    "language_again": dict.fromkeys(
        ("en", "te", "tenglish"),
        "Please choose a language / మీకు ఏ భాష కావాలి?\n"
        "1 — తెలుగు\n2 — English\n3 — Tenglish (Telugu in English letters)",
    ),
    "choice": {
        "en": "Sure, let's continue in English. I'm the shop's automated shopping assistant. "
        "Who would you like to talk to?\n1 — Shopping assistant\n2 — Shop owner",
        "te": "సరే, తెలుగులో మాట్లాడుకుందాం. నేను షాప్ ఆటోమేటెడ్ షాపింగ్ అసిస్టెంట్‌ని. "
        "ఎవరితో మాట్లాడాలి?\n1 — షాపింగ్ అసిస్టెంట్\n2 — షాప్ ఓనర్",
        "tenglish": "Sare, Tenglish lo maatladukundam. Nenu automated shopping assistant-ni. "
        "Shopping assistant help kavala, owner tho maatladala?\n1 — Assistant\n2 — Owner",
    },
    "choice_again": {
        "en": "Please reply 1 for the shopping assistant or 2 for the shop owner.",
        "te": "షాపింగ్ అసిస్టెంట్ కోసం 1, షాప్ ఓనర్ కోసం 2 పంపండి.",
        "tenglish": "Shopping assistant kosam 1, owner kosam 2 pampandi.",
    },
    "open_question": {
        "en": "What are you looking for today? You can tell me the clothing type, size or budget.",
        "te": "ఈరోజు ఏం చూస్తున్నారు? దుస్తుల రకం, సైజు లేదా బడ్జెట్ చెప్పవచ్చు.",
        "tenglish": "Em dresses choostunnaru? Type, size leda budget cheppochu.",
    },
    # Acknowledges the handover; never promises the owner is available right away.
    "handover": {
        "en": "Okay, I'll leave this chat with the shop owner. They will reply here when they can.",
        "te": "సరే, ఈ చాట్‌ను షాప్ ఓనర్‌కి వదిలేస్తాను. వారు వీలైనప్పుడు ఇక్కడే సమాధానం ఇస్తారు.",
        "tenglish": "Sare, ee chat-ni shop owner-ki vadilestanu. Veelainappudu vaaru ikkade reply istaru.",
    },
    "greeting_active": {
        "en": "Hi again! What would you like to see?",
        "te": "మళ్లీ నమస్కారం! ఏం చూడాలనుకుంటున్నారు?",
        "tenglish": "Hi andi! Inka em choodalanukuntunnaru?",
    },
    "thanks": {
        "en": "You're welcome! Message me any time you need something.",
        "te": "ధన్యవాదాలు! ఇంకేమైనా కావాలంటే మెసేజ్ చేయండి.",
        "tenglish": "Thanks andi! Inka emaina kavalante message cheyyandi.",
    },
    # A bare "ok"/"haa"/"sorry" with nothing pending: acknowledge briefly, never "you're welcome".
    "ack": {
        "en": "Okay 👍 Want to see anything else?",
        "te": "సరే 👍 ఇంకా ఏమైనా చూపించాలా?",
        "tenglish": "Sare 👍 Inka emaina chupinchala?",
    },
    "language_switched": {
        "en": "Sure, I'll reply in English from now on.",
        "te": "సరే, ఇకపై తెలుగులో సమాధానం ఇస్తాను.",
        "tenglish": "Sare, ika nunchi Tenglish lo reply istanu.",
    },
    # ---- results ---------------------------------------------------------------------
    "results_intro_one": {
        "en": "This is in stock:",
        "te": "ఇది స్టాక్‌లో ఉంది:",
        "tenglish": "Idi stock lo undi:",
    },
    "results_intro_many": {
        "en": "These are in stock:",
        "te": "ఇవి స్టాక్‌లో ఉన్నాయి:",
        "tenglish": "Ivi stock lo unnayi:",
    },
    "price_owner": {
        "en": "price: owner confirms",
        "te": "ధర: ఓనర్ నిర్ధారిస్తారు",
        "tenglish": "price: owner confirm chestaru",
    },
    "ask_size": {"en": "Which size do you need?", "te": "ఏ సైజు కావాలి?", "tenglish": "E size kavali?"},
    "ask_colour": {
        "en": "Which colour do you like?",
        "te": "ఏ రంగు కావాలి?",
        "tenglish": "E colour kavali?",
    },
    "ask_photo_or_details": {
        "en": "Would you like its photo or more details?",
        "te": "ఫోటో కావాలా, ఇంకా వివరాలు కావాలా?",
        "tenglish": "Photo kavala, inka details kavala?",
    },
    "ask_more_details": {
        "en": "Would you like more details?",
        "te": "ఇంకా వివరాలు కావాలా?",
        "tenglish": "Inka details kavala?",
    },
    "browse_no_more": {
        "en": "That's all we have in stock for {summary} right now.",
        "te": "ప్రస్తుతం స్టాక్‌లో ఇంతే ఉన్నాయి ({summary}).",
        "tenglish": "Ippudu stock inthe andi ({summary}).",
    },
    "browse_more_question": {
        "en": "Shall I show more?",
        "te": "ఇంకా చూపించాలా?",
        "tenglish": "Inka chupinchala?",
    },
    # A requested size this product does not have, inside its result line: "XL ledu — L undi".
    "size_missing_line": {
        "en": "no {size} — has {stock}",
        "te": "{size} లేదు — {stock} ఉంది",
        "tenglish": "{size} ledu — {stock} undi",
    },
    # An order for a colour/size the product doesn't have: never swap it silently.
    "order_variant_missing": {
        "en": "{name} isn't available in {want} — we have {have}. Would you like {have} instead?",
        "te": "{name} {want}లో లేదు అండి — {have} ఉంది. {have} తీసుకుంటారా?",
        "tenglish": "{name} {want} lo ledu andi — {have} undi. {have} teesukuntara?",
    },
    # "haa" after a question that needs a value: ask it again, more simply.
    "ask_size_simple": {
        "en": "Which size? {options}",
        "te": "ఏ సైజు కావాలి? {options}",
        "tenglish": "E size kavali? {options}",
    },
    "ask_colour_simple": {
        "en": "Which colour? {options}",
        "te": "ఏ రంగు కావాలి? {options}",
        "tenglish": "E colour kavali? {options}",
    },
    "ask_which_simple": {
        "en": "Which one? Please reply {options}.",
        "te": "ఏది కావాలి? {options} అని పంపండి.",
        "tenglish": "Edi kavali? {options} ani pampandi.",
    },
    "photo_already_sent": {
        "en": "I sent the photo of {name} above. Would you like more details?",
        "te": "{name} ఫోటో పైన పంపాను. ఇంకా వివరాలు కావాలా?",
        "tenglish": "{name} photo paina pampanu andi. Inka details kavala?",
    },
    # A first message sent before the language choice is answered straight away, with this hint.
    "owner_hint": {
        "en": "To talk to the owner, send 'owner'.",
        "te": "ఓనర్‌తో మాట్లాడాలంటే 'owner' అని పంపండి.",
        "tenglish": "Owner tho maatladali ante 'owner' ani pampandi.",
    },
    "category_excluded": {
        "en": "Okay, I won't show {kind}. What would you like instead?",
        "te": "సరే, {kind} చూపించను. ఇంకా ఏం కావాలి?",
        "tenglish": "Sare, {kind} chupinchanu. Inka em kavali?",
    },
    "restock_ask": {
        "en": "{kind} isn't in stock right now. Shall I ask the owner when it will come?",
        "te": "{kind} ఇప్పుడు స్టాక్‌లో లేదు; ఎప్పుడు వస్తుందో ఓనర్‌ని అడగమంటారా?",
        "tenglish": "{kind} ippudu stock lo ledu; eppudu vastundo owner ni adagamantara?",
    },
    "sunday_owner": {
        "en": "The owner will confirm about Sundays and holidays.",
        "te": "ఆదివారం, సెలవు రోజుల గురించి ఓనర్ నిర్ధారిస్తారు.",
        "tenglish": "Sunday, holidays gurinchi owner confirm chestaru.",
    },
    "fit_bigger": {
        "en": "{name} also comes in bigger sizes: {sizes}. Which size would you like?",
        "te": "{name} పెద్ద సైజుల్లో కూడా ఉంది: {sizes}. ఏ సైజు కావాలి?",
        "tenglish": "{name} pedda sizes lo kuda undi: {sizes}. E size kavali?",
    },
    "fit_smaller": {
        "en": "{name} also comes in smaller sizes: {sizes}. Which size would you like?",
        "te": "{name} చిన్న సైజుల్లో కూడా ఉంది: {sizes}. ఏ సైజు కావాలి?",
        "tenglish": "{name} chinna sizes lo kuda undi: {sizes}. E size kavali?",
    },
    "fit_none_bigger": {
        "en": "Sorry, {name} has no size bigger than {size} in stock right now.",
        "te": "క్షమించండి, {name} లో {size} కంటే పెద్ద సైజు ఇప్పుడు స్టాక్‌లో లేదు.",
        "tenglish": "Sorry andi, {name} lo {size} kante pedda size ippudu stock lo ledu.",
    },
    "fit_none_smaller": {
        "en": "Sorry, {name} has no size smaller than {size} in stock right now.",
        "te": "క్షమించండి, {name} లో {size} కంటే చిన్న సైజు ఇప్పుడు స్టాక్‌లో లేదు.",
        "tenglish": "Sorry andi, {name} lo {size} kante chinna size ippudu stock lo ledu.",
    },
    "ask_which": {
        "en": "Which one would you like to know more about?",
        "te": "వీటిలో దేని గురించి ఇంకా తెలుసుకోవాలి?",
        "tenglish": "Vatilo dheni gurinchi inka telusukovali?",
    },
    # ---- details ---------------------------------------------------------------------
    "details_general": {
        "en": "{name} — {price}. Available: {stock}.",
        "te": "{name} — {price}. అందుబాటులో: {stock}.",
        "tenglish": "{name} — {price}. Available: {stock}.",
    },
    "fabric_recorded": {
        "en": "Fabric is recorded as {fabric}.",
        "te": "ఫ్యాబ్రిక్ {fabric}గా నమోదైంది.",
        "tenglish": "{fabric} ani record chesaru.",
    },
    "fabric_not_recorded": {
        "en": "Fabric isn't recorded.",
        "te": "ఫ్యాబ్రిక్ నమోదు కాలేదు.",
        "tenglish": "Fabric record cheyyaledu.",
    },
    "details_price": {
        "en": "{name} is listed at {price}.",
        "te": "{name} ధర {price}.",
        "tenglish": "{name} {price} andi.",
    },
    "details_fabric": {
        "en": "{name} is recorded as {fabric}. Stretch, fit and care details aren't recorded.",
        "te": "{name} ఫ్యాబ్రిక్ {fabric}గా నమోదైంది. స్ట్రెచ్, ఫిట్, కేర్ వివరాలు నమోదు కాలేదు.",
        "tenglish": "{name} {fabric} ani record chesaru. Stretch, fit, care details levu.",
    },
    "details_sizes": {
        "en": "{name} is available in sizes {sizes}.",
        "te": "{name} {sizes} సైజుల్లో అందుబాటులో ఉంది.",
        "tenglish": "{name} {sizes} sizes lo undi.",
    },
    "details_colours": {
        "en": "{name} is available in {colours}.",
        "te": "{name} {colours} రంగుల్లో అందుబాటులో ఉంది.",
        "tenglish": "{name} {colours} colours lo undi.",
    },
    "details_colour_one": {
        "en": "{name} is available in {colours}.",
        "te": "{name} {colours} రంగులో అందుబాటులో ఉంది.",
        "tenglish": "{name} {colours} colour lo undi.",
    },
    "details_availability": {
        "en": "Current stock of {name}: {stock}. Items aren't reserved until the owner confirms.",
        "te": "{name} ప్రస్తుత స్టాక్: {stock}. ఓనర్ నిర్ధారించే వరకు రిజర్వ్ కాదు.",
        "tenglish": "{name} current stock: {stock}. Owner confirm chese varaku reserve kaadu.",
    },
    "availability_size_yes": {
        "en": "{name} is in stock in size {size}: {colours}.",
        "te": "{name} {size} సైజు స్టాక్‌లో ఉంది: {colours}.",
        "tenglish": "{name} {size} size stock lo undi: {colours}.",
    },
    # Plain answers for a size/colour that isn't there: "M ledu — XL matrame undi".
    "availability_size_no": {
        "en": "Size {size} isn't in stock — only {sizes} for {name}.",
        "te": "{size} సైజు లేదు — {name} {sizes} సైజు మాత్రమే ఉంది.",
        "tenglish": "{size} size ledu andi — {name} {sizes} size matrame undi.",
    },
    "availability_colour_no": {
        "en": "{colour} isn't in stock — {name} is only in {colours}.",
        "te": "{colour} లేదు — {name} {colours} మాత్రమే ఉంది.",
        "tenglish": "{colour} ledu andi — {name} {colours} matrame undi.",
    },
    "availability_colour_yes": {
        "en": "Yes, {name} is in stock in {colour}: {sizes}.",
        "te": "అవును, {name} {colour} రంగులో ఉంది: {sizes}.",
        "tenglish": "Undi andi, {name} {colour} lo undi: {sizes}.",
    },
    "details_photo": {
        "en": "Here is the photo of {name}.",
        "te": "{name} ఫోటో ఇదిగో.",
        "tenglish": "Idigo {name} photo.",
    },
    "no_longer_available": {
        "en": "{name} is no longer available. Would you like to see other options?",
        "te": "{name} ఇప్పుడు అందుబాటులో లేదు. వేరే ఆప్షన్లు చూపించనా?",
        "tenglish": "{name} ippudu available ledu. Vere options chupinchana?",
    },
    "missing_fact": {
        "en": "I don't have the {fact} recorded for {name}. Would you like the owner to check?",
        "te": "{name} {fact} నమోదు కాలేదు. ఓనర్‌తో చెక్ చేయించుకోవాలా?",
        "tenglish": "{name} {fact} record cheyyaledu. Owner tho check cheyinchala?",
    },
    "fact_price": {"en": "price", "te": "ధర", "tenglish": "price"},
    "fact_fabric": {"en": "fabric", "te": "ఫ్యాబ్రిక్", "tenglish": "fabric"},
    "fact_measurements": {"en": "measurements", "te": "కొలతలు", "tenglish": "measurements"},
    "fact_photo": {"en": "photo", "te": "ఫోటో", "tenglish": "photo"},
    "fact_sizes": {"en": "size counts", "te": "సైజు వివరాలు", "tenglish": "size details"},
    # ---- no match --------------------------------------------------------------------
    "no_match": {
        "en": "I couldn't find an in-stock match for {summary}. Would you like to change a detail?",
        "te": "సరిపోయే స్టాక్ దొరకలేదు ({summary}). ఏదైనా వివరం మార్చాలా?",
        "tenglish": "Match ayye stock dorakaledu ({summary}). Edaina detail marchala?",
    },
    "no_match_blocking": {
        "en": "I couldn't confirm a match. Is {constraint} required, or can I show {others}{scope}?",
        "te": "సరిపోయేది నిర్ధారించలేకపోయాను. {constraint} తప్పనిసరిగా కావాలా, లేక {scope}{others} చూపించనా?",
        "tenglish": "Match confirm cheyyalekapoyanu. {constraint} tappakunda kavala, leka {scope}{others} chupinchana?",
    },
    "incomplete_metadata": {
        "en": "I have {subject} recorded, but its clothing type is missing. "
        "Would you like the owner to confirm it?",
        "te": "{subject} ఉంది, కానీ అది ఏ రకం దుస్తులో నమోదు కాలేదు. ఓనర్‌తో నిర్ధారించుకోవాలా?",
        "tenglish": "{subject} undi, kani adi e rakam dress-o record cheyyaledu. Owner tho confirm cheyinchala?",
    },
    "subject_brand": {
        "en": "{article} {brand}-labelled item",
        "te": "{brand} పేరుతో ఒక ఐటెమ్",
        "tenglish": "{brand} peru tho oka item",
    },
    "subject_any": {
        "en": "a possibly matching item",
        "te": "సరిపోయే అవకాశం ఉన్న ఒక ఐటెమ్",
        "tenglish": "match ayye avakasam unna oka item",
    },
    "constraint_size": {"en": "size {size}", "te": "{size} సైజు", "tenglish": "{size} size"},
    "constraint_budget": {
        "en": "the {price} limit",
        "te": "{price} బడ్జెట్",
        "tenglish": "{price} budget",
    },
    "others_brand": {"en": "other brands", "te": "వేరే బ్రాండ్లు", "tenglish": "vere brands"},
    "others_colour": {"en": "other colours", "te": "వేరే రంగులు", "tenglish": "vere colours"},
    "others_size": {"en": "other sizes", "te": "వేరే సైజులు", "tenglish": "vere sizes"},
    "others_audience": {"en": "other sections", "te": "ఇతర విభాగాలు", "tenglish": "vere sections"},
    "others_fabric": {"en": "other fabrics", "te": "వేరే ఫ్యాబ్రిక్‌లు", "tenglish": "vere fabrics"},
    "others_style": {"en": "other designs", "te": "వేరే డిజైన్లు", "tenglish": "vere designs"},
    "others_category": {"en": "other clothing", "te": "వేరే దుస్తులు", "tenglish": "vere dresses"},
    "others_budget": {
        "en": "options above {price}",
        "te": "{price} కంటే ఎక్కువ ధర ఉన్నవి",
        "tenglish": "{price} kante ekkuva unnavi",
    },
    "scope_budget": {"en": " within {price}", "te": "{price} లోపు ", "tenglish": "{price} lopu "},
    "summary_items": {"en": "clothing", "te": "దుస్తులు", "tenglish": "dresses"},
    "summary_audience": {"en": "for {audience}", "te": "{audience} కోసం", "tenglish": "{audience} kosam"},
    "summary_size": {"en": "in size {size}", "te": "{size} సైజులో", "tenglish": "{size} size lo"},
    "summary_fabric": {"en": "in {fabric}", "te": "{fabric} ఫ్యాబ్రిక్‌లో", "tenglish": "{fabric} lo"},
    "summary_budget": {"en": "under {price}", "te": "{price} లోపు", "tenglish": "{price} lopu"},
    # ---- clarification ---------------------------------------------------------------
    "clarify_unclear": {
        "en": "I didn't understand that. What clothing are you looking for?",
        "te": "అది నాకు అర్థం కాలేదు. ఏ దుస్తులు కావాలో చెప్పగలరా?",
        "tenglish": "Adi naaku ardham kaaledu. E dress kavalo cheppagalara?",
    },
    "clarify_which": {
        "en": "Do you mean {choices}?",
        "te": "మీరు అడిగేది {choices} గురించా?",
        "tenglish": "Meeru adigedi {choices} gurinchaa?",
    },
    "or_word": {"en": "or", "te": "లేక", "tenglish": "leka"},
    "reference_unknown": {
        "en": "I'm not sure which item you mean. Please tell me its name or clothing type.",
        "te": "మీరు ఏ ఐటెమ్ గురించి అడుగుతున్నారో తెలియలేదు. దాని పేరు లేదా రకం చెప్పండి.",
        "tenglish": "Meeru e item gurinchi adugutunnaro teliyaledu. Daani peru leda type cheppandi.",
    },
    "only_one_result": {
        "en": "I showed only one item: {label}. Do you mean that one?",
        "te": "నేను ఒక్క ఐటెమ్ మాత్రమే చూపించాను: {label}. అదేనా?",
        "tenglish": "Nenu okka item matrame chupinchanu: {label}. Adena?",
    },
    "item_noun": {"en": "item", "te": "ఐటెమ్", "tenglish": "item"},
    # ---- services ----------------------------------------------------------------------
    "service_noted": {"en": "Noted: {fields}.", "te": "నమోదు చేశాను: {fields}.", "tenglish": "Note chesanu: {fields}."},
    "service_kind_printing": {"en": "printing", "te": "ప్రింటింగ్", "tenglish": "printing"},
    "service_kind_tailoring": {"en": "tailoring", "te": "టైలరింగ్", "tenglish": "tailoring"},
    "service_kind_custom": {"en": "custom order", "te": "కస్టమ్ ఆర్డర్", "tenglish": "custom order"},
    "service_field_design": {"en": "design {value}", "te": "డిజైన్ {value}", "tenglish": "design {value}"},
    "service_field_quantity": {"en": "{value} pieces", "te": "{value} పీసులు", "tenglish": "{value} pieces"},
    "service_field_sizes": {"en": "sizes {value}", "te": "సైజులు {value}", "tenglish": "sizes {value}"},
    "service_field_date": {"en": "needed by {value}", "te": "{value} కి కావాలి", "tenglish": "{value} ki kavali"},
    "service_ask_kind": {
        "en": "Is it printing, tailoring or a custom order?",
        "te": "ప్రింటింగా, టైలరింగా, లేక కస్టమ్ ఆర్డరా?",
        "tenglish": "Printing aa, tailoring aa, leka custom order aa?",
    },
    "service_ask_design": {
        "en": "What design or style do you want?",
        "te": "ఏ డిజైన్ కావాలి?",
        "tenglish": "E design kavali?",
    },
    "service_ask_quantity": {
        "en": "How many pieces do you need?",
        "te": "ఎన్ని పీసులు కావాలి?",
        "tenglish": "Enni pieces kavali?",
    },
    "service_ask_sizes": {
        "en": "Which sizes do you need?",
        "te": "ఏ సైజులు కావాలి?",
        "tenglish": "E sizes kavali?",
    },
    "service_ask_measurements": {
        "en": "Please send the measurements, or bring a sample piece.",
        "te": "కొలతలు పంపండి, లేదా ఒక శాంపిల్ బట్ట తీసుకురండి.",
        "tenglish": "Measurements pampandi, leda oka sample piece teesukuraandi.",
    },
    "service_field_measurements": {
        "en": "measurements {value}",
        "te": "కొలతలు {value}",
        "tenglish": "measurements {value}",
    },
    "service_field_design_noted": {"en": "design noted", "te": "డిజైన్ వివరాలు", "tenglish": "design noted"},
    "service_field_sizes_noted": {"en": "sizes noted", "te": "సైజు వివరాలు", "tenglish": "sizes noted"},
    "service_field_measurements_noted": {
        "en": "measurements noted",
        "te": "కొలతల వివరాలు",
        "tenglish": "measurements noted",
    },
    "service_field_date_noted": {"en": "date noted", "te": "తేదీ వివరాలు", "tenglish": "date noted"},
    "service_field_notes": {"en": "note: {value}", "te": "గమనిక: {value}", "tenglish": "note: {value}"},
    "service_field_notes_noted": {"en": "notes noted", "te": "ఇతర వివరాలు", "tenglish": "notes noted"},
    "service_no_new": {
        "en": "The owner confirms the price and date. Shall I pass your request to the owner?",
        "te": "ధర, తేదీని ఓనర్ నిర్ధారిస్తారు. మీ వివరాలు ఓనర్‌కి పంపమంటారా?",
        "tenglish": "Price, date owner confirm chestaru. Mee details owner ki pampamantara?",
    },
    "service_handover": {
        "en": "I've noted it: {fields}. The owner will reply here with the price and date.",
        "te": "నమోదు చేశాను: {fields}. ఓనర్ ధర, తేదీతో ఇక్కడే సమాధానం ఇస్తారు.",
        "tenglish": "Note chesanu: {fields}. Owner price, date tho ikkade reply istaru.",
    },
    # ---- purchase ----------------------------------------------------------------------
    "order_summary": {
        "en": "{item} — {price}. I'll pass this to the owner to confirm and keep it for you. "
        "They will reply here.",
        "te": "{item} — {price}. ఇది ఓనర్‌కి పంపుతాను; వారు నిర్ధారించి మీ కోసం ఉంచుతారు. "
        "వారు ఇక్కడే సమాధానం ఇస్తారు.",
        "tenglish": "{item} — {price}. Idi owner ki pamputanu; vaaru confirm chesi meekosam unchutaru. "
        "Vaaru ikkade reply istaru.",
    },
    "order_ask_size": {
        "en": "Sure! {name} — which size do you want: {options}?",
        "te": "సరే! {name} — ఏ సైజు కావాలి: {options}?",
        "tenglish": "Sare! {name} — e size kavali: {options}?",
    },
    "order_ask_colour": {
        "en": "Sure! {name} — which colour do you want: {options}?",
        "te": "సరే! {name} — ఏ రంగు కావాలి: {options}?",
        "tenglish": "Sare! {name} — e colour kavali: {options}?",
    },
    "order_colour": {"en": "colour {value}", "te": "రంగు {value}", "tenglish": "colour {value}"},
    "order_size": {"en": "size {value}", "te": "సైజు {value}", "tenglish": "size {value}"},
    "order_quantity": {"en": "× {value}", "te": "× {value} పీసులు", "tenglish": "× {value}"},
    "price_each": {"en": "{price} each", "te": "ఒక్కొక్కటి {price}", "tenglish": "okkokati {price}"},
    "order_ask_quantity": {
        "en": "Sure! {item} — {price}. How many do you want?",
        "te": "సరే! {item} — {price}. ఎన్ని కావాలి?",
        "tenglish": "Sare! {item} — {price}. Enni kavali?",
    },
    "anything_else": {
        "en": "Anything else you need?",
        "te": "ఇంకా ఏమైనా కావాలా?",
        "tenglish": "Inka emaina kavala?",
    },
    "pick_none": {
        "en": "None of these has {want}. Available: {have}.",
        "te": "వీటిలో {want} లేదు. ఉన్నవి: {have}.",
        "tenglish": "Veetilo {want} ledu andi. Unnavi: {have}.",
    },
    # ---- returning customer ------------------------------------------------------------
    "welcome_back": {
        "en": "Welcome back! Continue where we left off ({summary}) or start a new search?\n"
        "1 — Continue\n2 — New",
        "te": "మళ్లీ స్వాగతం! ముందు చూసినది ({summary}) కొనసాగించాలా, కొత్తగా వెతకాలా?\n"
        "1 — కొనసాగించు\n2 — కొత్తది",
        "tenglish": "Welcome back andi! Mundu choosindi ({summary}) continue cheddama, leda kotha search aa?\n"
        "1 — Continue\n2 — Kotha",
    },
    "welcome_back_plain": {
        "en": "Welcome back! Continue where we left off or start a new search?\n1 — Continue\n2 — New",
        "te": "మళ్లీ స్వాగతం! ముందు చూసినది కొనసాగించాలా, కొత్తగా వెతకాలా?\n1 — కొనసాగించు\n2 — కొత్తది",
        "tenglish": "Welcome back andi! Mundu choosindi continue cheddama, leda kotha search aa?\n"
        "1 — Continue\n2 — Kotha",
    },
    "welcome_back_product": {
        "en": "You're asking about {name}.",
        "te": "మీరు {name} గురించి అడుగుతున్నారు.",
        "tenglish": "Meeru {name} gurinchi adugutunnaru.",
    },
    "resume_continue": {
        "en": "Sure, let's continue. What would you like to see or know?",
        "te": "సరే, కొనసాగిద్దాం. ఏం చూడాలి లేదా తెలుసుకోవాలి?",
        "tenglish": "Sare, continue cheddam. Em choodali leda telusukovali?",
    },
    # ---- order status ------------------------------------------------------------------
    "order_status_head": {
        "en": "Your recent orders:",
        "te": "మీ ఇటీవలి ఆర్డర్లు:",
        "tenglish": "Mee recent orders:",
    },
    "order_status_new": {
        "en": "waiting for the owner to confirm",
        "te": "ఓనర్ నిర్ధారణ కోసం వేచి ఉంది",
        "tenglish": "owner confirm kosam waiting",
    },
    "order_status_done": {
        "en": "confirmed/handled by the owner",
        "te": "ఓనర్ నిర్ధారించారు",
        "tenglish": "owner confirm chesaru",
    },
    "order_status_none": {
        "en": "No orders yet from this number. Can I help you find something?",
        "te": "ఈ నంబర్ నుండి ఇంకా ఆర్డర్లు లేవు. ఏదైనా వెతకడంలో సహాయం చేయమంటారా?",
        "tenglish": "Ee number nundi inka orders levu. Emaina vetakadam lo help cheyyala?",
    },
    "service_request": {"en": "Service request", "te": "సర్వీస్ అభ్యర్థన", "tenglish": "Service request"},
    "service_ask_date": {
        "en": "By what date do you need it?",
        "te": "ఏ తేదీకి కావాలి?",
        "tenglish": "E date ki kavali?",
    },
    "service_complete": {
        "en": "I've noted these details for the owner.",
        "te": "ఈ వివరాలు ఓనర్ కోసం నమోదు చేశాను.",
        "tenglish": "Ee details owner kosam note chesanu.",
    },
    "service_owner_confirms": {
        "en": "The owner confirms the price and date.",
        "te": "ధర, తేదీని ఓనర్ నిర్ధారిస్తారు.",
        "tenglish": "Price, date owner confirm chestaru.",
    },
    # ---- policy and scope -------------------------------------------------------------
    "discount_unknown": {
        "en": "The listed price is {price}; I can't confirm a discount. Would you like the owner to check?",
        "te": "లిస్ట్ ధర {price}; డిస్కౌంట్‌ను నేను నిర్ధారించలేను. ఓనర్‌తో చెక్ చేయించాలా?",
        "tenglish": "Price {price} andi; discount nenu confirm cheyyalenu. Owner tho check cheyinchala?",
    },
    "policy_unknown": {
        "en": "I don't have the shop's {topic} details recorded. Would you like the owner to answer?",
        "te": "షాప్ {topic} వివరాలు నా దగ్గర నమోదు కాలేదు. ఓనర్‌ను అడగమంటారా?",
        "tenglish": "Shop {topic} details naa daggara record cheyyaledu. Owner ni adagamantara?",
    },
    "topic_discount": {"en": "discount", "te": "డిస్కౌంట్", "tenglish": "discount"},
    "topic_delivery": {"en": "delivery", "te": "డెలివరీ", "tenglish": "delivery"},
    "topic_returns": {"en": "returns", "te": "రిటర్న్", "tenglish": "returns"},
    "topic_payment": {"en": "payment", "te": "పేమెంట్", "tenglish": "payment"},
    "topic_location": {"en": "location", "te": "అడ్రస్", "tenglish": "location"},
    "topic_hours": {"en": "opening hours", "te": "సమయాల", "tenglish": "timings"},
    "topic_other": {"en": "policy", "te": "పాలసీ", "tenglish": "policy"},
    "unrelated": {
        "en": "I can only help with our shop's clothing, printing and custom orders.",
        "te": "మా షాప్ దుస్తులు, ప్రింటింగ్, కస్టమ్ ఆర్డర్ల విషయంలో మాత్రమే సహాయం చేయగలను.",
        "tenglish": "Nenu ma shop clothes, printing, custom orders gurinchi matrame help cheyagalanu.",
    },
    # ---- media and failures (V1 is text only) -----------------------------------------
    "media_photo": {
        "en": "Photo matching isn't available yet. Please describe the item, size or colour you want.",
        "te": "ఫోటో గుర్తింపు ఇంకా అందుబాటులో లేదు. కావాల్సిన దుస్తులు, సైజు లేదా రంగు టెక్స్ట్‌లో చెప్పండి.",
        "tenglish": "Photo matching inka available ledu. Kavalsina item, size leda colour text lo cheppandi.",
    },
    "media_voice": {
        "en": "Voice messages aren't supported yet. Please type your request.",
        "te": "వాయిస్ మెసేజ్‌లు ఇంకా సపోర్ట్ కావు. దయచేసి టైప్ చేసి పంపండి.",
        "tenglish": "Voice messages inka support kaavu. Dayachesi type chesi pampandi.",
    },
    "media_video": {
        "en": "Videos aren't supported yet. Please type what you're looking for.",
        "te": "వీడియోలు ఇంకా సపోర్ట్ కావు. ఏం కావాలో టైప్ చేసి పంపండి.",
        "tenglish": "Videos inka support kaavu. Em kavalo type chesi pampandi.",
    },
    "media_document": {
        "en": "I can't read documents in this version. Please type your clothing enquiry here.",
        "te": "ఈ వెర్షన్‌లో డాక్యుమెంట్లు చదవలేను. మీ దుస్తుల వివరాలు ఇక్కడ టైప్ చేయండి.",
        "tenglish": "Ee version lo documents chadavalenu. Mee dress details ikkade type cheyyandi.",
    },
    # Never suggests "reply owner": a later "ok" must not read as an owner choice.
    "temporary_failure": {
        "en": "Sorry, I couldn't check that just now. Please try again in a moment.",
        "te": "క్షమించండి, ఇప్పుడు చెక్ చేయలేకపోయాను. కాసేపటి తర్వాత మళ్లీ ప్రయత్నించండి.",
        "tenglish": "Sorry, ippudu check cheyyalekapoyanu. Konchem sepu tarvata malli try cheyyandi.",
    },
    "forwarded_price": {
        "en": "Our listed price for {name} is {price}. I can't confirm the price in a forwarded message; "
        "shall I ask the owner?",
        "te": "{name} మా ధర {price}. ఫార్వర్డ్ మెసేజ్‌లోని ధరను నేను నిర్ధారించలేను; ఓనర్‌ను అడగమంటారా?",
        "tenglish": "{name} ma price {price} andi. Forward message lo price nenu confirm cheyyalenu; "
        "owner ni adagamantara?",
    },
    "compare_prices": {
        "en": "{a} is {pa} and {b} is {pb} — {cheaper} is cheaper.",
        "te": "{a} {pa}, {b} {pb} — {cheaper} తక్కువ ధర.",
        "tenglish": "{a} {pa}, {b} {pb} — {cheaper} takkuva andi.",
    },
    "compare_prices_same": {
        "en": "{a} is {pa} and {b} is {pb}.",
        "te": "{a} ధర {pa}, {b} ధర {pb}.",
        "tenglish": "{a} {pa}, {b} {pb} andi.",
    },
    "compare_fabric": {
        "en": "Fabric: {a} — {fa}; {b} — {fb}.",
        "te": "ఫ్యాబ్రిక్: {a} — {fa}; {b} — {fb}.",
        "tenglish": "Fabric: {a} — {fa}; {b} — {fb}.",
    },
    "fact_not_recorded": {"en": "not recorded", "te": "నమోదు కాలేదు", "tenglish": "record cheyyaledu"},
    # Always the product's own name, never a noun left over from an earlier search.
    "cheapest_already": {
        "en": "{name} ({price}) is already the lowest price we have right now.",
        "te": "{name} ({price}) — ప్రస్తుతం మా దగ్గర ఇదే తక్కువ ధర.",
        "tenglish": "{name} ({price}) — ippudu ma daggara idhe takkuva price andi.",
    },
    "nothing_cheaper": {
        "en": "Nothing cheaper than {name} ({price}) right now.",
        "te": "{name} ({price}) కంటే తక్కువ ధరలో ఇప్పుడు ఏమీ లేవు.",
        "tenglish": "{name} ({price}) kante takkuva ippudu emi levu andi.",
    },
    # Cheapest from a search: say what it is the cheapest of ("cheapest vest", "under ₹400").
    "cheapest_in": {
        "en": "Our cheapest {summary}: {name} — {price}.",
        "te": "మా దగ్గర తక్కువ ధర {summary}: {name} — {price}.",
        "tenglish": "Ma daggara takkuva rate {summary}: {name} — {price} andi.",
    },
    "cheapest_of_shown": {
        "en": "{name} is the cheapest — {price}.",
        "te": "{name} అన్నిటికంటే తక్కువ — {price}.",
        "tenglish": "{name} anni kante takkuva — {price}.",
    },
    # Bargaining: the product in view, its listed price, and an owner offer.
    "bargain": {
        "en": "{name} is {price}. The owner confirms any discount — shall I ask them?",
        "te": "{name} ధర {price}. డిస్కౌంట్ ఓనర్ నిర్ధారిస్తారు, అడగమంటారా?",
        "tenglish": "{name} {price} andi. Discount owner confirm chestaru, adagamantara?",
    },
    "service_also_noted": {
        "en": "I've also noted your {kind} request for the owner.",
        "te": "మీ {kind} రిక్వెస్ట్ కూడా ఓనర్ కోసం నమోదు చేశాను.",
        "tenglish": "Mee {kind} request kuda owner kosam note chesanu.",
    },
    "and_word": {"en": "and", "te": "మరియు", "tenglish": "and"},
    "forwarded_unverified": {
        "en": "I can't verify details in a forwarded message. Tell me the item you want and I'll check current stock.",
        "te": "ఫార్వర్డ్ చేసిన మెసేజ్ వివరాలను నేను నిర్ధారించలేను. కావాల్సిన ఐటెమ్ చెప్తే ప్రస్తుత స్టాక్ చూస్తాను.",
        "tenglish": "Forward chesina message details nenu confirm cheyyalenu. Kavalsina item cheppandi, current stock chustanu.",
    },
}

# Keys whose text is the same fixed bilingual message in every language.
BILINGUAL_KEYS = frozenset({"welcome_language", "language_again"})

# Telugu names for canonical categories (used only in Telugu-script replies).
CATEGORY_TE: dict[str, str] = {
    "shirt": "షర్ట్",
    "t-shirt": "టీ-షర్ట్",
    "hoodie": "హూడీ",
    "jeans": "జీన్స్",
    "raincoat": "రెయిన్‌కోట్",
    "sweater": "స్వెటర్",
    "saree": "చీర",
    "kurta": "కుర్తా",
    "shorts": "షార్ట్స్",
}

# Telugu words for recorded fabrics and audiences (Telugu-script replies never echo the
# English filter word when a Telugu one exists). Unknown values are shown as recorded.
FABRIC_TE: dict[str, str] = {
    "cotton": "కాటన్",
    "polyester": "పాలిస్టర్",
    "denim": "డెనిమ్",
    "silk": "సిల్క్",
    "wool": "ఉన్ని",
    "woollen": "ఉన్ని",
    "linen": "లినెన్",
    "rayon": "రేయాన్",
    "khadi": "ఖాదీ",
    "nylon": "నైలాన్",
    "fleece": "ఫ్లీస్",
    "lycra": "లైక్రా",
    "chiffon": "షిఫాన్",
    "georgette": "జార్జెట్",
    "leather": "లెదర్",
}
AUDIENCE_TE: dict[str, str] = {
    "men": "మగవారి",
    "women": "ఆడవారి",
    "boys": "అబ్బాయిల",
    "girls": "అమ్మాయిల",
    "kids": "పిల్లల",
    "unisex": "అందరి",
}


def fabric_name(fabric: str, lang: Language) -> str:
    """'Cotton' -> 'కాటన్' in Telugu-script replies; as recorded otherwise."""
    if lang != "te":
        return fabric
    words = fabric.split()
    return " ".join(FABRIC_TE.get(w.lower(), w) for w in words)


def audience_name(audience: str, lang: Language) -> str:
    return AUDIENCE_TE.get(audience.strip().lower(), audience) if lang == "te" else audience

_MAX_LINES = 3
_MAX_COLOURS_PER_LINE = 3


def t(key: str, lang: Language, **kw: object) -> str:
    """Template text for `key` in `lang` (English when the language is unknown)."""
    texts = TEMPLATES[key]
    return (texts.get(lang) or texts["en"]).format(**kw)


def price(p: ProductFacts | Decimal | float) -> str:
    """₹799 for whole amounts, ₹799.50 otherwise, with thousands separators.
    Raises ValueError for a product whose price is not recorded: callers must say so instead."""
    value = p.price if isinstance(p, ProductFacts) else p
    if value is None:
        raise ValueError("price not recorded")
    amount = Decimal(str(value))
    if amount == amount.to_integral_value():
        return f"₹{int(amount):,}"
    return f"₹{amount.quantize(Decimal('0.01')):,}"


def _price_or_owner(p: ProductFacts, lang: Language) -> str:
    return price(p) if p.price is not None else t("price_owner", lang)


def colour_name(key: str, lang: Language) -> str:
    """Palette colour name in the reply language (Tenglish uses the English names)."""
    info = COLOUR_INFO.get(key)
    if info is None:
        return key
    return info[1] if lang == "te" else info[0]


def _category_name(category: str, lang: Language) -> str:
    return CATEGORY_TE.get(category.lower(), category) if lang == "te" else category


def _name(p: ProductFacts, lang: Language) -> str:
    """Product name as recorded, in Telugu when that title exists."""
    if lang == "te" and p.title_te:
        return p.title_te
    return p.title_en


def _single_colour(p: ProductFacts) -> str | None:
    keys = {v.colour_key for v in p.available() if v.colour_key != UNTAGGED}
    return next(iter(keys)) if len(keys) == 1 else None


def label(p: ProductFacts, lang: Language) -> str:
    """Short label for options and captions, e.g. "Adidas Cotton Hoodie (blue) ₹799".
    Uses the product's own name (as the customer sees it in lists), so the same item is never
    called two different things in one chat."""
    from app.whatsapp_catalogue import (
        is_placeholder_title,  # local: keeps this module light
    )

    words = _name(p, lang).split()
    if is_placeholder_title(p.title_en) and (p.brand or p.category):
        # A placeholder name ("item 7") means nothing to a customer: describe it instead.
        words = [x for x in (p.brand, _category_name(p.category, lang) if p.category else t("item_noun", lang)) if x]
    name = " ".join(words[:5]) + ("…" if len(words) > 5 else "")
    colour = _single_colour(p)
    if colour:
        c = colour_name(colour, lang)
        name = f"{name} ({c if lang == 'te' else c.lower()})"
    if p.price is not None:
        name = f"{name} {price(p)}"
    return name


def _sizes(sizes: set[str] | list[str]) -> str:
    return ", ".join(sorted(set(sizes), key=lambda s: (size_sort(s), s)))


def _stock(variants: list[Variant], lang: Language, quantities: bool = False) -> str:
    """Compact "Blue: M, XL · Black: L" (with "(2)" counts only when asked)."""
    chunks: list[str] = []
    for v in variants[:_MAX_COLOURS_PER_LINE]:
        ordered = sorted(v.sizes, key=lambda s: (size_sort(s[0]), s[0]))
        sizes = ", ".join(f"{s} ({q})" if quantities else s for s, q in ordered)
        if v.colour_key == UNTAGGED:
            chunks.append(sizes)
        else:
            chunks.append(f"{colour_name(v.colour_key, lang)}: {sizes}")
    extra = len(variants) - _MAX_COLOURS_PER_LINE
    return " · ".join(chunks) + (f" · +{extra}" if extra > 0 else "")


def _colours(variants: list[Variant], lang: Language, quantities: bool = False) -> str:
    out = []
    for v in variants:
        if v.colour_key == UNTAGGED:
            continue
        name = colour_name(v.colour_key, lang)
        out.append(f"{name} ({sum(q for _, q in v.sizes)})" if quantities else name)
    return ", ".join(out)


def _next_question(variants: list[Variant], f: Filters, lang: Language, many: bool, offer_photo: bool = False) -> str:
    """The single next decision: size, then colour, then which/photo-or-details. "Photo?" is
    offered only when a photo exists and is not being sent with this reply (`offer_photo`)."""
    sizes = {s for v in variants for s, _ in v.sizes}
    colours = {v.colour_key for v in variants if v.colour_key != UNTAGGED}
    if f.size is None and len(sizes) > 1:
        return t("ask_size", lang)
    if f.colour is None and len(colours) > 1:
        return t("ask_colour", lang)
    if many:
        return t("ask_which", lang)
    return t("ask_photo_or_details" if offer_photo else "ask_more_details", lang)


def has_photo(p: ProductFacts) -> bool:
    return any(v.photo_key for v in p.variants)


def render_results(
    products: list[ProductFacts],
    f: Filters,
    lang: Language,
    photos: bool = False,
    known: Filters | None = None,
    offer_photo: bool | None = None,
    question: str | None = None,
) -> str:
    """At most three compact product lines, then one next question. `photos`: the reply is sent
    with product photos, so it does not offer a photo (nor does it when no shown product has
    one; `offer_photo` overrides). `known`: size/colour the customer said even if not a filter;
    a product without that size says so in its line ("XL ledu — L undi"). `question` replaces
    the next question (e.g. "Inka chupinchala?" after a browse page)."""
    shown = [p for p in products if p.available(f.size, f.colour)][:_MAX_LINES]
    if not shown:
        return render_no_match(f, None, 0, lang)
    want = known.size if known is not None and known.size and not f.size else None
    lines = [t("results_intro_many" if len(shown) > 1 else "results_intro_one", lang)]
    all_variants: list[Variant] = []
    for n, p in enumerate(shown, 1):
        variants = p.available(f.size, f.colour)
        all_variants += variants
        brand = f" ({p.brand})" if p.brand and p.brand.lower() not in _name(p, lang).lower() else ""
        stock = _stock(variants, lang)
        if want and not p.available(want, f.colour):
            stock = t("size_missing_line", lang, size=want, stock=stock)
        lines.append(f"{n}. {_name(p, lang)}{brand} — {_price_or_owner(p, lang)} — {stock}")
    if question is None:
        if offer_photo is None:
            offer_photo = not photos and len(shown) == 1 and has_photo(shown[0])
        question = _next_question(all_variants, known or f, lang, many=len(shown) > 1, offer_photo=offer_photo)
    lines.append(question)
    return "\n".join(lines)


def render_details(
    p: ProductFacts, topic: DetailTopic, lang: Language, size: str | None = None, colour: str | None = None
) -> str:
    """Verified facts about one product. Only `availability` states quantities. A requested
    size/colour that isn't in stock gets a plain "M ledu — XL matrame undi" answer."""
    name = _name(p, lang)
    variants = p.available()
    if p.archived or not variants:
        return t("no_longer_available", lang, name=name)

    if topic == "price":
        if p.price is None:
            return t("missing_fact", lang, fact=t("fact_price", lang), name=name)
        return t("details_price", lang, name=name, price=price(p))
    if topic == "fabric":
        if not p.fabric:
            return t("missing_fact", lang, fact=t("fact_fabric", lang), name=name)
        return t("details_fabric", lang, name=name, fabric=fabric_name(p.fabric, lang))
    if topic == "measurements":  # never recorded in V1 facts
        return t("missing_fact", lang, fact=t("fact_measurements", lang), name=name)
    if topic == "photo":
        if not any(v.photo_key for v in p.variants):
            return t("missing_fact", lang, fact=t("fact_photo", lang), name=name)
        return t("details_photo", lang, name=name)

    if colour and colour in COLOUR_INFO and topic in ("availability", "sizes", "colours", "general"):
        coloured = p.available(size, colour)
        if not coloured:
            if not p.available(None, colour):
                names = _colours(variants, lang) or _stock(variants, lang)
                return t("availability_colour_no", lang, colour=colour_name(colour, lang), name=name, colours=names)
            # the colour exists, just not in this size: fall through to the size answer
        else:
            return t("availability_colour_yes", lang, name=name, colour=colour_name(colour, lang),
                     sizes=_sizes([s for v in coloured for s, _ in v.sizes]))

    if size:
        sized = p.available(size)
        if not sized:
            return t(
                "availability_size_no",
                lang,
                name=name,
                size=size,
                sizes=_sizes([s for v in variants for s, _ in v.sizes]),
            )
        if topic == "availability" or topic in ("sizes", "colours"):
            colours = _colours(sized, lang, quantities=topic == "availability")
            if not colours:  # only uncoloured stock
                colours = _stock(sized, lang, quantities=topic == "availability")
            return t("availability_size_yes", lang, name=name, size=sized[0].sizes[0][0], colours=colours)
        variants = sized

    if topic == "sizes":
        return t("details_sizes", lang, name=name, sizes=_sizes([s for v in variants for s, _ in v.sizes]))
    if topic == "colours":
        colours = _colours(variants, lang)
        if not colours:
            return t("missing_fact", lang, fact=t("fact_sizes", lang), name=name)
        one = len([v for v in variants if v.colour_key != UNTAGGED]) == 1
        return t("details_colour_one" if one else "details_colours", lang, name=name, colours=colours)
    if topic == "availability":
        return t("details_availability", lang, name=name, stock=_stock(variants, lang, quantities=True))

    # general
    first = t("details_general", lang, name=name, price=_price_or_owner(p, lang), stock=_stock(variants, lang))
    fabric = t("fabric_recorded", lang, fabric=fabric_name(p.fabric, lang)) if p.fabric else t("fabric_not_recorded", lang)
    question = _next_question(variants, Filters(size=size), lang, many=False, offer_photo=has_photo(p))
    return f"{first} {fabric} {question}"


def _filter_summary(f: Filters, lang: Language) -> str:
    """Customer's requested constraints, e.g. "blue Adidas hoodie in size XL under ₹800"."""
    core: list[str] = []
    if f.colour:
        name = colour_name(f.colour, lang)
        core.append(name if lang == "te" else name.lower())
    if f.brand:
        core.append(f.brand)
    if f.style:
        from app.whatsapp_catalogue import style_name

        core.append(style_name(f.style, lang))
    if f.style in ("vest", "trunk", "brief"):
        pass  # "vest" already names the clothing type ("vest inners" reads oddly)
    else:
        core.append(_category_name(f.category, lang) if f.category else t("summary_items", lang))
    parts = [" ".join(core)]
    if f.audience:
        parts.append(t("summary_audience", lang, audience=audience_name(f.audience, lang)))
    if f.fabric:
        parts.append(t("summary_fabric", lang, fabric=fabric_name(f.fabric, lang)))
    if f.size:
        parts.append(t("summary_size", lang, size=f.size))
    if f.budget is not None:
        parts.append(t("summary_budget", lang, price=price(f.budget)))
    return " ".join(parts)


def _constraint(field: FilterField, f: Filters, lang: Language) -> str | None:
    if field == "budget":
        return t("constraint_budget", lang, price=price(f.budget)) if f.budget is not None else None
    value = getattr(f, field)
    if not value:
        return None
    if field == "size":
        return t("constraint_size", lang, size=value)
    if field == "colour":
        return colour_name(value, lang)
    if field == "category":
        return _category_name(value, lang)
    if field == "fabric":
        return fabric_name(str(value), lang)
    if field == "style":
        from app.whatsapp_catalogue import style_name

        return style_name(str(value), lang)
    if field == "audience":
        return audience_name(str(value), lang)
    return str(value)


def render_no_match(f: Filters, blocking: FilterField | None, incomplete: int, lang: Language) -> str:
    """Distinguish "possible item needing owner confirmation", "one blocking constraint"
    and "no matching recorded item"; never silently drop a requirement."""
    if incomplete > 0:
        if f.brand:
            article = "an" if f.brand[:1].lower() in "aeiou" else "a"
            subject = t("subject_brand", lang, brand=f.brand, article=article)
        else:
            subject = t("subject_any", lang)
        return t("incomplete_metadata", lang, subject=subject)
    constraint = _constraint(blocking, f, lang) if blocking else None
    if blocking and constraint:
        if blocking == "budget":
            others = t("others_budget", lang, price=price(f.budget))
            scope = ""
        else:
            others = t(f"others_{blocking}", lang)
            scope = t("scope_budget", lang, price=price(f.budget)) if f.budget is not None else ""
        return t("no_match_blocking", lang, constraint=constraint, others=others, scope=scope)
    return t("no_match", lang, summary=_filter_summary(f, lang))


def render_clarify(reason: ClarifyReason, options: list[ProductFacts], lang: Language) -> str:
    """One short clarification. Options are named by short labels, never full titles."""
    if reason == "ambiguous_reference" or (reason == "missing_item" and options):
        if len(options) >= 2:
            labels = [f"{n}) {label(p, lang)}" for n, p in enumerate(options[:_MAX_LINES], 1)]
            joined = ", ".join(labels[:-1]) + f" {t('or_word', lang)} " + labels[-1]
            return t("clarify_which", lang, choices=joined)
        if len(options) == 1:
            return t("only_one_result", lang, label=label(options[0], lang))
        return t("reference_unknown", lang)
    if reason == "missing_item":
        return t("reference_unknown", lang)
    return t("clarify_unclear", lang)


def _clean(value: str) -> str:
    """Customer-typed service text, echoed without any price symbol."""
    return " ".join(value.replace("₹", "").split())


_TE_SCRIPT = re.compile(r"[ఀ-౿]")
_LATIN = re.compile(r"[A-Za-z]")


def _service_value(field: str, value: str, lang: Language) -> str:
    """Customer/model text for a service field, kept only when it fits the chat language:
    English words are not echoed into a Telugu reply (and Telugu script not into an English or
    Tenglish one); a template phrase ("డిజైన్ వివరాలు") is used instead."""
    v = _clean(value)
    if (lang == "te" and _LATIN.search(v) and not _TE_SCRIPT.search(v)) or (
        lang != "te" and _TE_SCRIPT.search(v)
    ):
        return t(f"service_field_{field}_noted", lang)
    return t(f"service_field_{field}", lang, value=v)


def service_fields(service: ServiceFields | None, lang: Language) -> str:
    """"printing, design logo, 20 pieces" in the chat language (no price, ever)."""
    s = service or ServiceFields()
    known: list[str] = []
    if s.kind:
        known.append(t(f"service_kind_{s.kind}", lang))
    if s.design:
        known.append(_service_value("design", s.design, lang))
    if s.quantity:
        known.append(t("service_field_quantity", lang, value=s.quantity))
    if s.sizes:
        known.append(_service_value("measurements" if s.kind == "tailoring" else "sizes", s.sizes, lang))
    if s.date:
        known.append(_service_value("date", s.date, lang))
    for n in s.notes[-3:]:
        known.append(_service_value("notes", n, lang))
    return ", ".join(dict.fromkeys(known))


def render_service(service: ServiceFields | None, lang: Language) -> str:
    """Confirm known service fields, ask for one missing one, and say the owner confirms
    price and date. Never quotes a price. Tailoring asks design -> measurements (or a sample)
    -> date; printing and custom orders ask design -> quantity -> sizes -> date."""
    s = service or ServiceFields()
    if not s.kind:
        ask = "service_ask_kind"
    else:
        order = ("design", "sizes", "date") if s.kind == "tailoring" else ("design", "quantity", "sizes", "date")
        missing = next((f for f in order if not getattr(s, f)), None)
        if missing is None:
            ask = "service_complete"
        elif missing == "sizes" and s.kind == "tailoring":
            ask = "service_ask_measurements"
        else:
            ask = f"service_ask_{missing}"

    parts = []
    fields = service_fields(s, lang)
    if fields:
        parts.append(t("service_noted", lang, fields=fields))
    parts.append(t(ask, lang))
    parts.append(t("service_owner_confirms", lang))
    return " ".join(parts)


def render_policy(topic: PolicyTopic | None, selected: ProductFacts | None, lang: Language) -> str:
    """No owner-approved policy text exists yet, so policies are "not recorded" with an
    owner offer. A discount question states only the recorded list price."""
    if topic == "discount" and selected is not None and selected.price is not None:
        return render_bargain(selected, lang)
    return t("policy_unknown", lang, topic=t(f"topic_{topic or 'other'}", lang))


def render_bargain(p: ProductFacts, lang: Language) -> str:
    """'takkuva cheyandi' / 'any discount on this?': the product's name and listed price, and
    that the owner confirms a discount (the caller sets the owner offer)."""
    return t("bargain", lang, name=_name(p, lang), price=_price_or_owner(p, lang))


MAX_STATUS_LINES = 3


def render_order_status(requests: Sequence[dict[str, Any]], lang: Language) -> str:
    """This customer's recent orders/service requests (newest first), facts only: item, colour,
    size, × quantity, price and status. Interest-only requests are not orders."""
    rows = [r for r in requests if isinstance(r, dict) and r.get("kind") in ("order", "service")][:MAX_STATUS_LINES]
    if not rows:
        return t("order_status_none", lang)
    lines = [t("order_status_head", lang)]
    for n, r in enumerate(rows, 1):
        item = str(r.get("title") or "").strip()[:80]
        if not item:
            item = t("service_request", lang) if r.get("kind") == "service" else t("item_noun", lang)
        parts = [item]
        colour = r.get("colour")
        if colour:
            key = next((k for k, v in COLOUR_INFO.items() if k == colour or v[0] == colour), None)
            parts.append(t("order_colour", lang, value=colour_name(key, lang) if key else str(colour)))
        if r.get("size"):
            parts.append(t("order_size", lang, value=str(r["size"])))
        text = ", ".join(parts)
        try:
            qty = int(r.get("quantity") or 1)
        except (TypeError, ValueError):
            qty = 1
        if qty > 1:
            text += " " + t("order_quantity", lang, value=qty)
        amount = r.get("price")
        if amount not in (None, ""):
            try:
                text += f" — {price(Decimal(str(amount)))}"
            except (ArithmeticError, ValueError):
                pass
        status = str(r.get("status") or "")
        state = t(f"order_status_{status}", lang) if status in ("new", "done") else status
        lines.append(f"{n}. {text}: {state}" if state else f"{n}. {text}")
    return "\n".join(lines)
