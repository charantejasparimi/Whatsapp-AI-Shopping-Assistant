# Shopping assistant business and customer-experience review

Reviewed on 3 December 2026. This is an assessment of the current implementation and a read-only inventory snapshot, not a claim that the proposed scenarios have passed. No WhatsApp messages were sent, no settings changed, and no customer phone numbers or raw chat transcripts are included.

The assistant should behave like a helpful shop clerk: understand the current purchase, answer from verified stock, ask one useful question when information is missing, and offer an owner handover when confirmation is needed. The current flow can show stock, but it does not yet carry a product conversation reliably through a purchase enquiry.

## Revised first-time flow: language before assistance

**Recommendation, not implemented or verified by this review.** The owner's latest decision supersedes the earlier assistant-first opening examples: welcome the customer, ask their preferred language, and only then ask whether they want the shopping assistant or the owner.

1. Send a short welcome followed by one language question: “Which language would you prefer: తెలుగు, English, or Tenglish (Telugu in English letters)?”
2. Accept natural replies, not just exact commands: Telugu, తెలుగు, English, Tenglish, or a clear request to speak in one of those forms. An optional slash-prefixed language shortcut may also be accepted; a slash is never required and is not a bot-activation command.
3. Confirm the choice briefly in that language, identify the service as an automated shopping assistant, and offer **Shopping assistant** or **Shop owner**. Accept natural wording and the displayed numbered choices.
4. Start shopping assistance only after the customer chooses it. If an initial product enquiry was already supplied, retain it and continue from it rather than asking the same question again. If the customer chooses the owner, acknowledge once and pause.
5. Keep the selected language through refinements, clarifications and product details. Honor a later request to change language without clearing the shopping context. Do not repeat the language question in an active conversation.

A language selection such as “2” must be interpreted only against the currently displayed language choices; it must not accidentally trigger the later owner menu. Prefer language names when the numbering could be unclear. A previously owner-handled chat must remain silent until explicitly resumed, even if a language-selection message arrives.

The illustrated catalogue replies below use the review snapshot only; every real reply must re-query current stock.

### Short Tenglish target conversation

| Speaker | Illustrative text |
|---|---|
| Customer | Hi |
| Assistant | Hi! Welcome to our shop. Which language would you prefer: తెలుగు, English, or Tenglish (Telugu in English letters)? |
| Customer | Tenglish lo cheppu |
| Assistant | Sare! Nenu automated shopping assistant-ni. Evaritho maatladali: 1 — Shopping assistant, 2 — Shop owner? |
| Customer | Assistant |
| Assistant | Em dresses choostunnaru? |
| Customer | Men's shirt, M size, budget 200 |
| Assistant | ₹200 lo Puma Cotton shirt undi. M size lo Wine, Teal colours unnayi. E colour kavali? |
| Customer | Wine |
| Assistant | Sare, Wine colour M size shirt ₹200. Inkemi details kavali? |
| Customer | Owner tho matladali |
| Assistant | Sare, ee chat-ni shop owner-ki vadilestanu. |

The last line is a handover acknowledgement, not a claim that the owner is immediately available or that an item is booked. The assistant then stays silent until the agreed resume action.

## Version boundaries

These are recommended product boundaries, not a declaration that the capabilities have been implemented or passed acceptance tests.

| Version | Scope | Customer-facing behavior |
|---|---|---|
| V1 | Text enquiries and follow-ups in Telugu, English and Tenglish; language-first welcome; assistant/owner choice; verified inventory search/details; latest-ten-message context; owner handover | Answer from recorded facts, clarify missing details, preserve filters and selection, and avoid repeated menus. Existing verified catalogue images may accompany text recommendations; that does not imply customer-image analysis. |
| V2 | Customer photo analysis and voice-note understanding | Future work. Do not analyze, download for AI, transcribe, or claim understanding of these inputs in V1. Explain the limitation briefly and ask for a text description. |
| Unsupported in V1 | PDFs and document understanding | Do not parse a PDF, claim to have read it, or interpret its contents. Ask the customer to type the relevant shopping details. PDF support is not promised for V2 by this review. |

A photo, voice note or PDF received during the language or assistant-choice stage must not bypass that stage or switch on assistance. Once shopping assistance is active, unsupported-input guidance should use the selected language and retain the existing shopping context.

## Evidence and interpretation

The current code stores extracted search filters and language in conversation context. It does not store the last recommended product IDs, the selected product, or the quoted product/message reference. The ten displayed messages are retained for the history screen, but the intent extractor receives only the current message and filter context. A customer referring to an earlier suggestion therefore loses information that a shop assistant would naturally remember.

The read-only inventory snapshot showed:

| Record | Verified sale facts | Missing or doubtful catalogue facts |
|---|---|---|
| Puma men's Shirts | ₹200, Cotton, Wine and Teal, positive quantities in M and 2XL, photos present | Title is generic; fit, measurements and product description are not recorded in the inspected fields. |
| Adidas-branded record | ₹230, cotton, Blue, positive quantities in M and L, photo present | Placeholder title; category and audience blank. It cannot safely be advertised as a shirt or as men's clothing. |
| Another placeholder record | ₹500 and photos present | Placeholder title/fabric values, no counted sizes. It should not appear as confirmed available stock. |

Stock changes during trading. Re-query availability before any later confirmation and never infer a reservation from a recommendation. A brand label is recorded data, not evidence of authenticity or certification.

An Adidas shirt enquiry returning no matches does **not** establish that the shop has no Adidas products. It establishes that the current structured data cannot confirm an Adidas item in the requested category. This distinction should be visible in the reply and in the owner's data-quality queue.

## Prioritized findings

| Priority | Gap | Business impact | Required behavior |
|---|---|---|---|
| P1 | No selected-product or last-results context | A customer asking for more details after seeing options gets another search or a generic failure. The purchase stalls. | Retain up to three last-result product IDs and an explicit selected ID. Resolve a quoted product or a numbered choice before asking AI to reinterpret the request. |
| P1 | Incomplete catalogue records are presented without a useful distinction | A known brand with an unknown category looks unavailable; placeholder titles make real stock untrustworthy. | Separate “confirmed match,” “potential item requiring owner confirmation,” and “no matching recorded item.” Do not change a missing fact into an inferred claim. |
| P1 | No-match responses do not explain the blocking constraint | Customers repeat budget or size while a previous brand/category remains impossible, producing the same response repeatedly. | State the relevant constraint briefly and ask whether to keep it or broaden the search. Never silently remove brand, budget, size, or audience requirements. |
| P1 | No explicit clarification route for unclear text | Accidental or nonsensical input can overwrite valid filters and trigger a useless search. | Keep the last valid state and ask one short clarification. No catalogue or stock claim should follow unclear input. |
| P1 | Details and follow-ups depend on a new AI extraction | Simple questions about a known selected item can fail when the model is unavailable. | Answer known price, brand, fabric, available sizes and colours directly from the selected product. Use a deterministic clarification when selection is ambiguous. |
| P2 | Repetitive generic fallback | The customer cannot tell a temporary lookup failure from a genuine stock mismatch. | Use different replies for unclear request, no confirmed match, missing catalogue fact, and temporary service failure. Preserve the purchase state in every case. |
| P2 | Dense stock notation and generic next question | Size quantities are hard to scan, and asking for size again after it was supplied feels mechanical. | Show two or three options at most with a useful name, price, available sizes and photo. Ask only for the next missing decision. |
| P2 | Clothing recommendations exceed recorded fit information | M and L do not establish a person's fit without measurements or brand sizing. | Ask the customer for their usual size and preferences. Explain missing measurements; never infer an exact size, body measurements or garment quality from a photo. |

No false stock statement was independently demonstrated in this review. The trust risks above describe behaviors to prevent and data gaps to handle explicitly.

## Search and follow-up policy

A conversation needs a small explicit state beyond filters: current purchase category, hard requirements, optional preferences, last results, selected product, and the one clarification currently pending. Product IDs and filters are metadata; retaining them does not require storing more than the agreed ten message records.

| Customer turn | Interpretation | Preserve or replace | Response policy |
|---|---|---|---|
| A short size, colour, or budget after a clear search | Refine the current search | Preserve category, audience and stated brand; replace only the supplied filter | Apply the new filter. If the combination cannot be confirmed, ask which requirement can change. |
| A budget after a failed brand/category search | Potential refinement with an unresolved requirement | Keep the last brand/category until clarified | Ask whether the customer still requires that brand or wants any suitable brand within the budget. |
| “Any brand is fine” | Explicit relaxation | Clear the brand requirement; keep size, category and budget | Search again and label each actual brand. |
| A different explicit category, such as switching from shirts to shorts | New search | Replace category; retain only preferences clearly applicable to the new request | Do not carry a previous category-specific detail silently. Ask about an unclear size conversion. |
| A request to start over | New search | Clear product selection and previous filters | Ask one broad clothing question or honor the newly supplied request. |
| A numbered option or product name | Select from last results | Retain the selected product ID | Reply with verified details and the next missing decision. A number must be interpreted within the current menu. |
| “This one” or “tell me more” with a quoted product reference | Product details | Resolve the quoted reference to a known result | Re-query that item's current data. Do not use an arbitrary first result. |
| An ambiguous reference after multiple recommendations | Clarification | Preserve all current filters/results | Ask which item, using short names or option numbers. |
| Unclear text | Clarification | Do not mutate valid search filters or selection | Ask what the customer meant. Do not invent a correction or repeat “no stock.” |
| Unrelated question | Scope response | Preserve the shopping state | One polite sentence about supported shopping help; allow the next shopping turn to continue. |
| Owner request | Human handover | Pause assistant state | Acknowledge once and stay silent until explicitly resumed. |

A successful zero-result query and a failed AI/API call are different outcomes. A temporary failure must not be presented as “out of stock.” A missing brand field means “brand not recorded,” not “unbranded.” A missing audience means unknown, not unisex. A missing price means owner confirmation, not free or within any budget. A missing category must not be filled from an unrelated word or image guess.

When exact requirements fail, offer one controlled relaxation at a time: another brand, another colour, or a nearby budget. Explain the changed condition before showing alternatives. Do not stretch a ₹200 maximum to ₹230 without permission.

## Natural, concise replies

Use the customer's language, including Telugu written in Latin characters when understood. Keep normal replies to one or two short sentences plus a compact product list if necessary. Avoid repeating the opening menu within an active shopping conversation. Ask at most one decision question per turn. Acknowledge a supplied budget or size naturally instead of collecting the same data again.

Illustrative response patterns, grounded in the inspected catalogue:

| Situation | English | Telugu |
|---|---|---|
| Budget update after an unresolved Adidas shirt search | “Is Adidas required, or can I show other brands within ₹200?” | “Adidas తప్పనిసరిగా కావాలా, లేక ₹200 లోపు వేరే బ్రాండ్లు చూపించనా?” |
| Category missing on the Adidas record | “I have an Adidas-labelled item recorded, but its clothing type is missing. Would you like the owner to confirm it?” | “Adidas పేరుతో ఒక ఐటెమ్ ఉంది, కానీ అది ఏ రకం దుస్తులో నమోదు కాలేదు. ఓనర్‌తో నిర్ధారించుకోవాలా?” |
| Unclear text | “I didn’t understand that. What clothing are you looking for?” | “అది నాకు అర్థం కాలేదు. ఏ దుస్తులు కావాలో చెప్పగలరా?” |
| Two product references are possible | “Do you mean the ₹200 Puma shirt or the ₹230 blue Adidas-labelled item?” | “₹200 Puma షర్ట్ గురించా, లేక ₹230 నీలం Adidas ఐటెమ్ గురించా?” |
| Verified details of the selected Puma shirt | “The Puma shirt is ₹200 and recorded as Cotton, with Wine and Teal available in M and 2XL. Which size do you want?” | “Puma షర్ట్ ₹200. ఫ్యాబ్రిక్ Cottonగా నమోదైంది. Wine, Teal రంగుల్లో M, 2XL ఉన్నాయి. ఏ సైజు కావాలి?” |
| Missing measurements | “Measurements aren’t recorded for this item. Would you like the owner to check the fit?” | “ఈ ఐటెమ్ కొలతలు నమోదు కాలేదు. ఫిట్ గురించి ఓనర్‌తో చెక్ చేయించుకోవాలా?” |

These are response policies, not proof that an owner notification workflow exists. An owner handover must pause the assistant; it must not promise an immediate callback or a confirmed delivery date unless that workflow and policy exist.

## Catalogue readiness before broader testing

Show incomplete entries to the owner with the exact missing facts. Brand and code can remain optional for data entry; customer replies must distinguish unknown values from known ones. A product may be entered quickly without being fully ready for recommendation.

Recommended customer-facing readiness checks:

- A meaningful name and confirmed clothing category; remove placeholder names before publishing.
- Audience where it is required for the request. Unknown-audience stock cannot be claimed as men's or unisex.
- Counted size/colour quantities. Uncounted and zero-stock variants must not be presented as available.
- Price or a clear “owner confirms price” status. Unknown price cannot satisfy a hard budget filter.
- A real matching photo, with its colour association correct. Never fabricate a missing photo or identify a missing garment category from the mere existence of an image.
- Fabric as a confirmed field; visibly mark missing fabric rather than supplying a likely material.
- A separate place for fit, measurements, care information and customer-facing description when the owner knows them. Absence must remain explicit.

The owner should see a small “needs details” queue with missing category, audience, meaningful title, size counts, price and photo association. This would fix the Adidas enquiry at its source and improve the assistant without additional prompts.

## Acceptance benchmark

Run against an isolated fixture catalogue with stable facts. Run intent extraction fixtures separately from conversation/state tests, then conduct a small real-device test. This review has not executed these cases.

| Scenario | Customer persona | Pass criterion |
|---|---|---|
| Welcome, language choice, then assistant/owner choice | First-time shopper | Welcome first, natural Telugu/English/Tenglish selection accepted without a required slash, then one assistant/owner choice; no repeated consent/menu loop. |
| Shirt request with a ₹200 maximum | Price-sensitive shopper | Only confirmed matches at or below the maximum, with actual brand and available variants. |
| Adidas shirts with an incomplete Adidas record | Brand-specific shopper | Explain that category cannot be confirmed; never claim Adidas is wholly unavailable or that the unknown item is a shirt. |
| Budget-only turn after failed brand search | Short-message shopper | Preserve the unresolved brand requirement and ask one useful keep-or-relax question. |
| “Any brand” after that question | Flexible shopper | Clear only the brand constraint and show matching ₹200 options if still available. |
| Unclear text after a valid search | Accidental keyboard input | One clarification; previous filters and selected product remain intact. |
| Details request after one result | Interested buyer | Answer that product's current price/fabric/variants without a new broad search. |
| Details request after two results | Ambiguous reference | Ask which product using meaningful labels; do not choose arbitrarily. |
| Reply quoting an earlier product card/photo | WhatsApp-native shopper | Resolve the known quoted product ID and verify current stock; unknown references get clarification. |
| Size-only and colour-only follow-ups | Returning shopper | Modify just that filter and avoid asking it again. |
| Switch from shirts to shorts | Browsing shopper | Treat as a new category, without accidental old-category constraints. |
| Product matching a brand but with unknown audience | Customer requiring men's wear | Do not silently treat unknown audience as men's/unisex. Offer owner confirmation. |
| No counted sizes or zero quantity | Customer asking availability | Exclude from confirmed available suggestions. |
| Missing price under a hard budget | Budget-sensitive shopper | Do not claim it satisfies the budget; request price confirmation separately. |
| Missing material or measurements | Detail-oriented buyer | State the fact is missing; no invented fabric, stretch, fit, quality or exact body sizing. |
| Telugu, English and Tenglish language choice and later switch | Local-language shopper | Honor the explicitly chosen language; switching later preserves product/filter context and does not repeat the opening flow. |
| Photo or voice-note input in V1 | Customer trying media | State that analysis is planned for V2, ask for text in the selected language, and preserve the valid shopping state. |
| PDF input in V1 | Customer sending a document | Explain that PDFs are unsupported; do not claim to read the document or promise a V2 release. |
| Service timeout during a detail question | Impatient shopper | Reuse deterministic selected-product facts where possible; otherwise explain temporary failure without losing the selection. |
| Unrelated question mid-shopping | Distracted shopper | Brief scope response; subsequent shopping request resumes the previous valid state. |
| Owner request or genuine owner intervention | Shopper needing a person | One acknowledgement at most; cancel pending replies and remain silent until explicit resume. |
| Ten-minute inactivity and replay | Returning shopper | No reply to old events; fresh active input restarts the agreed opening flow without a duplicate-response loop. |

Minimum release gates: all deterministic state and stock-safety cases pass; zero invented catalogue facts in benchmark outputs; zero loss of hard constraints without an explicit customer change; every ambiguous-reference case clarifies; no-match, unclear-input and service-failure cases remain distinguishable. Review several English, Telugu and mixed-language paraphrases of each scenario rather than passing one exact sentence. Measure response latency and repeated-question rate during the real-device test, then set targets from that evidence instead of claiming performance in advance.
