# WhatsApp conversation quality: review, proposed solution and test handoff

Updated: 3 December 2026. Written for the shop owner and the developer/bot reviewing the next version.

**Status:** this document separates verified current behaviour from proposed improvements. The existing text-testing bot is connected. The language-first conversation design, complete product-reference handling and improved response planner described here are **not yet deployed**. Offline evaluation does not send WhatsApp messages or change live customer sessions.

## 1. What the owner wants

A small clothing shop needs a helpful shopping assistant, not a rigid catalogue menu. Customers may use English, Telugu script, or Telugu written with English letters (Tenglish). They may send short fragments, switch language, change a budget, reply to a product message, forward someone else's message, ask a product question or request the owner.

Version one should understand ordinary text, remember the current shopping context, answer from actual inventory, ask one useful question when needed, and stay quiet when the owner takes over. Keep the existing approved-contact restriction, explicit self-chat test mode, ten-minute inactivity rule, duplicate protection and latest-ten-message retention.

The opening must welcome the customer, establish language preference, then offer shopping assistant or owner. Commands may be shortcuts, but normal typing must work. Photo-based matching and voice transcription are version two. PDFs and other documents are unsupported: explain this plainly and invite a text enquiry.

## 2. What was actually reviewed

- The latest ten retained messages for the enabled test conversations were read through the app's history API. There was no full-history import or review of unrelated WhatsApp chats.
- The current bridge, FastAPI conversation handler, inventory search and owner controls were inspected.
- A read-only inventory check compared the recorded products with the customer's enquiries.
- A technical architect reviewed context, tools, retrieval and message metadata.
- A retail/customer-experience reviewer checked purchase-blocking replies and catalogue completeness.
- A QA reviewer prepared synthetic customer conversations and an offline benchmark. Its executed results and limitations belong in the [benchmark report](../benchmark-report.md); planned acceptance cases are not measured passes.

No customer phone numbers or raw private conversation transcript are copied into this handoff. Synthetic fixtures are used for repeatable testing.

## 3. Verified failures and likely causes

| Observed behaviour | Verified implementation gap | Required correction |
|---|---|---|
| A follow-up asking for more about a product produced a temporary-error fallback. | There is no product-details intent, selected product ID or last-result list in conversation state. Only filters and language were retained. The extractor receives current text and filters, not the recent conversation. | Resolve a known product reference first, then fetch that product's current facts. If ambiguous, ask which product. Investigate extraction failures separately from no stock. |
| Replies to product messages do not reliably identify the referenced item. | The running bridge drops quoted-message identity/text. The next bridge revision has tested metadata preparation, but backend reference persistence/resolution is still pending. | Carry bounded quote metadata; map actual sent product-message IDs to product IDs in the same chat. |
| Unclear/random text receives another stock-search failure. | The current intent schema has search/printing/unrelated/owner only. It lacks an explicit clarification action. | Ask one focused clarification and preserve the last valid filters and selection. |
| A budget-only follow-up repeats the same generic no-match response. | A failed brand/category combination remains active, but the response does not explain which requirement cannot be confirmed or ask permission to relax it. | Treat budget as a filter patch. Ask whether the customer wants to keep the brand or consider another brand within that budget. |
| A brand enquiry can fail even though an item with that brand exists. | The inspected Adidas-labelled item has a placeholder title and missing category/audience. It cannot safely be called a shirt or men's item. | Explain the missing information, request owner confirmation, and improve the catalogue. Never say the entire brand is absent based only on this search. |
| Conversation feels mechanical. | Numbered browsing menus and fixed long stock lists substitute for answering the current question. There is no first-class greeting, thanks, details, policy uncertainty or clarification intent. | Use a conversation planner and concise fact-grounded replies. A menu is optional help, not a mandatory path for every turn. |
| Telugu written in Latin characters has inconsistent handling. | A Telugu-script detector alone cannot infer Tenglish preference. | Store explicit language preference and test Telugu, English and Tenglish paraphrases. Let the customer change language naturally. |

An AI/provider error is not proof of no stock. No matches, missing catalogue data, ambiguous input and a temporary service failure must produce different replies.

## 4. Proposed customer flow

### First contact

A short bilingual welcome can say:

> Namaskaram! Welcome to our shop. Which language would you prefer: Telugu, English, or Tenglish? You can type your choice normally.

Recognize Telugu/తెలుగు, English, Tenglish/Telugu in English letters, equivalent natural wording and optional shortcuts such as `/te`, `/en`, `/tenglish`. Do not require exact commands. If the customer has already supplied a shopping enquiry, retain it while establishing preference; do not make them repeat it.

Then, in the selected language:

> Would you like help from our shopping assistant, or would you prefer the shop owner?

Accept ordinary wording as well as the contextual options 1 and 2. The opening choice is not repeated within an active session. If the customer chooses owner at any stage, acknowledge once and pause. The greeting must identify the assistant as automated; natural conversation must not pretend a human is replying.

### After assistant selection

Use an open question such as:

> What are you looking for today? You can tell me the clothing type, size, or budget.

If an enquiry was already supplied, answer it instead. A compact set of shop services may be shown on request; avoid repeatedly sending a generic numbered menu. Do not ask for size, colour and budget together if the customer has already supplied them. Ask the single next question that materially narrows the choice.

### Short realistic examples

These are target examples, not claims that the current bot already behaves this way. Product facts refer to the synthetic benchmark catalogue rather than live stock promises.

**English**

- Customer: “Hi”
- Assistant: welcome and language preference.
- Customer: “English”
- Assistant: assistant or owner choice.
- Customer: “Bot is fine. Need blue Adidas hoodie XL below 800.”
- Assistant: “The Adidas cotton hoodie is ₹799, with blue XL in stock. Would you like its photo or more details?”
- Customer: “What material?”
- Assistant: “It is recorded as Cotton. Stretch and care instructions are not recorded.”
- Customer: “Can you do 600?”
- Assistant: “The listed price is ₹799; I can’t confirm a discount. Would you like the owner to check?”

**Tenglish**

- Customer: “Telugu English letters lo cheppu”
- Assistant: “Sare, Tenglish lo maatladukundam. Shopping assistant help kavala, owner tho maatladala?”
- Customer: “Assistant. Green raincoat L size 700 lopu unda?”
- Assistant: “Green raincoat L size stock lo undi, listed price ₹650. Daani details kavala?”
- Customer: “Dani fabric enti?”
- Assistant: “Polyester ani record chesaru. Inka measurements details levu.”

**Ambiguous reference**

- Customer replies to a message containing two products: “Tell me about this.”
- Assistant: “Do you mean the hoodie or the formal shirt?”
- Customer replies to the individual hoodie photo instead: “This one.”
- Assistant resolves the known photo reference and looks up current hoodie details.

**Unsupported input in version one**

- PDF/document: “I can’t read documents in this version. Please type your clothing enquiry here.”
- Voice note: “Voice messages aren’t supported yet. Please type your request.”
- New customer photo: “Photo matching isn’t available yet. Please describe the item, size or colour you want.”
- A reply to a previously sent shop product photo can still use its message reference; this does not require recognizing a new image.

## 5. Recommended architecture

Use **one conversation coordinator with validated read-only tools**. Multiple development reviewers are useful; several runtime bots talking to one another are unnecessary at this stage and would add latency and failure paths.

The coordinator should:

1. Check approved contact, self-chat mode, event freshness, duplicate IDs and owner takeover.
2. Resolve same-chat quoted references or explicit result selection before using AI.
3. Supply at most the latest ten retained messages, current language, valid filter state and bounded result references as context.
4. Classify the turn and produce a typed action: language choice, owner/assistant choice, search, refinement, product details, printing/custom enquiry, clarification, acknowledgement or out-of-scope response.
5. Validate tool arguments on the server and call narrow tools.
6. Render the returned facts in the chosen language, keeping stock, price and commitments constrained to verified data.
7. Recheck cancellation and send permission immediately before sending.

Recommended tools and boundaries:

| Tool | Inputs | Returns / rule |
|---|---|---|
| `search_catalogue` | category/query, audience, brand, size, colour, fabric, maximum price | At most three current eligible products with stable IDs and exact constraints applied in SQL. |
| `get_product_details` | verified product ID and optional variant | Current price, fabric, colours, sizes, counted quantities and explicit missing facts. |
| `get_product_photos` | verified product/variant | Only actual uploaded photos; preserve message-to-product references after sending. |
| `get_shop_policy` | supported policy topic | Owner-approved policy content only; otherwise state uncertainty and offer owner help. |
| `capture_service_enquiry` | design/type, quantity, sizes, requested date | Confirm what is known and collect one missing fact at a time. No invented final quote or deadline. |
| `handover_to_owner` | current eligible chat | Pause the assistant and cancel pending work. Do not promise immediate owner availability. |

The language model must not receive arbitrary SQL, unrestricted HTTP fetching, stock-edit tools, payment confirmation authority or access to unrelated chats. Native function calling is an implementation option; a validated typed action dispatcher also satisfies this design. Tool arguments remain untrusted until validated.

### Minimal state

Keep the ten-message retention rule. Add small structured state, not another transcript archive:

- Preferred reply language: English, Telugu, or Tenglish.
- Active shopping filters and the difference between unchanged, explicitly set and explicitly cleared fields.
- Last result IDs/positions (maximum three), selected product/variant and same-chat delivery references (maximum ten).
- Current service-enquiry fields, if applicable, with bounded lengths.
- Session state/revision, expiry and owner-handled flag.

Product references are not stock truth. Re-query live prices and quantities for each answer. Expiry/reset/eligibility changes clear stale selections. Cross-chat or unknown quoted IDs must never resolve to another customer's context.

### Filter rules

“Budget 200” updates only budget. “Any brand” explicitly clears the brand. “Actually, show shorts instead” starts a new category request and must not silently carry incompatible old constraints. Gibberish changes no valid shopping filters. If the previous search had no matches, ask which requirement can change; do not silently increase a budget, switch a brand, or treat unknown audience as unisex.

## 6. Is RAG required?

**Not as the first fix.** The observed failures are missing dialogue state, missing quoted IDs, unsupported turn types and incomplete catalogue fields. A vector database does not reconstruct information that was discarded.

Current stock is structured and changes frequently. Use PostgreSQL queries for size/colour/price/quantity constraints. Add aliases for common clothing names and Telugu/Tenglish phrases, with typed model interpretation and tests.

Consider retrieval later in two measured cases:

- Owner-approved policy/service documents that require semantic lookup.
- Descriptive or visual similarity queries that cannot reliably map to catalogue fields. Retrieve candidate product IDs, then recheck current stock and hard filters in SQL.

Version-two photo matching may need image understanding and image embeddings; a text-only RAG index is not sufficient. Voice transcription is a separate media-processing step. The repository currently uses **Groq**, not an assumed Grok integration; confirm provider/model support before implementing either media feature.

## 7. Catalogue fixes that improve accuracy immediately

A quick-entry product may have optional brand/code, but customer-facing claims need known facts. Add a visible “needs details” queue for placeholder title, missing category/audience, uncounted sizes, unknown price and missing photo/colour association. An owner-facing publish/ready switch can separate incomplete stock entry from recommendation-ready stock.

Unknown brand is “brand not recorded,” not “unbranded.” Unknown audience is not “unisex.” Missing price cannot satisfy a hard maximum budget. Never infer missing fabric, fit, stretch or measurements from a generic product name. Correct the actual category/audience of the existing Adidas-labelled entry through owner-confirmed data rather than changing bot prompts to guess it.

## 8. Offline benchmark: what to test

Use synthetic inventory and customer personas, with an in-memory conversation state. Replace the database retrieval boundary with a faithful fixture catalogue and replace WhatsApp sending with a collector. Call the same conversation functions directly. No QR, phone or live WhatsApp send is needed for these tests.

Separate the layers so results remain meaningful:

1. **Deterministic state/tool tests:** known typed actions, exact filter patches, quote resolution, fresh stock, unsupported media, handover and expiry. No AI key required.
2. **Real-model interpretation tests:** send the same synthetic user turns through the configured model and compare action/filters with labelled expectations.
3. **End-to-end simulated conversations:** the next user turn depends on the previous reply, as a real customer would respond. Use scripted personas plus separately labelled assertions. An LLM customer/judge may add paraphrases but cannot be the only judge of factual accuracy.
4. **Small WhatsApp transport smoke test later:** verify real delivery and reply/forward metadata. This is separate from the offline score and must use only approved test contacts.

The human-customer tester role should cover a budget shopper, brand-specific shopper, Telugu speaker, Tenglish speaker, terse customer, indecisive shopper, custom-printing customer and customer requesting the owner. Include typos and unexpected turns, not only perfect commands.

### Required regression cases

- English/Telugu/Tenglish language selection by natural text; optional shortcuts.
- Greeting containing an initial product enquiry: preserve it across onboarding.
- Brand/category search → unclear text → budget-only update → details request.
- Single-product details, second-product selection, ambiguous multi-product quote and unknown/cross-chat reference.
- Brand-specific missing data and explicit permission to relax brand.
- New category versus a refinement, plus explicit clearing of size/colour/budget.
- Zero quantity, archived stock, unknown price, missing fabric and stock changing after a recommendation.
- Forwarded price claims: never treat them as shop truth.
- PDF/document rejection; truthful version-one photo/voice response.
- Printing enquiry: no invented quote or guaranteed deadline.
- Owner intervention during a slow model call, duplicate messages, old replay, inactivity and self-chat echo.

### Metrics and release gates

Record model ID, corpus version, number of conversations/turns, exact pass/fail counts, errors and latency. Report separately:

- Intent and filter accuracy; unchanged-filter preservation and explicit-clear accuracy.
- Product-reference resolution and ambiguous-reference clarification.
- Factual grounding: every price/quantity/material statement must match current fixture facts.
- Language/preference adherence, repeated-question rate and human-reviewed clarity.
- Provider failures separately from semantic failures; median and 95th-percentile latency with sample size.

Hard failures: invented stock/price, exceeding a stated hard budget without permission, losing a mandatory constraint, cross-chat leakage, unapproved replies or sending after a confirmed owner takeover. These must be zero in the acceptance suite. Do not average them away with friendly greetings. Agree a latency target from measured data rather than inventing one.

Passing scripted tests does not prove human-level conversation. Keep failed cases in the corpus, add customer-like paraphrases and rerun the exact same corpus before claiming an improvement.

## 9. How another bot can review and compare

Read this document, the [technical review](../architecture-review.md), [business review](../business-review.md) and [benchmark report](../benchmark-report.md). Use the synthetic [conversation fixtures](../../../api/tests/fixtures/whatsapp_conversations.json). Do not export the owner's full chat history or modify live settings to run a benchmark.

The benchmark runner is [benchmark_whatsapp.py](../../../api/scripts/benchmark_whatsapp.py). Run it from the repository root using its documented flags (`--help` lists the supported options). The report identifies what the current runner actually measures; language-first onboarding and any proposed action schema must have dedicated tests before being marked implemented.

Compare the current implementation and a proposed candidate using the same inventory, conversations and assertions. Keep deterministic-oracle results distinct from real-model results. Report unsupported scenarios and model/provider failures rather than dropping them from the denominator. Review factual claims against fixture data independently of any LLM judge.

Deliverables for the next implementation: tested language-first state flow; typed turn/actions and filter patches; same-chat quote/product selection; fact-grounded concise responses; catalogue-readiness feedback; repeatable before/after report. Version-two media work is deliberately separate.

## 10. Dedicated WhatsApp-style Chats tab (requested next)

This is a UI requirement for the next implementation, not an existing new screen. The current history panel sits inside the WhatsApp settings page.

- Add a dedicated **Chats** destination, for example `app/src/app/chats.tsx`, reachable from the admin navigation. Keep QR pairing and approved-contact settings separate from conversation reading.
- Desktop/tablet: approved test contacts on the left and the selected conversation on the right. Mobile: contact list followed by a full-width conversation with an obvious back control.
- Use readable incoming/outgoing chat bubbles, contact heading, local timestamps, compact date separators, selected-product photo thumbnails when already available, and a quoted-message preview. Distinguish customer/test input, bot replies and owner messages; self-chat test inputs should remain distinguishable from bot output even though both originate from the paired account.
- Show the active state: language choice, assistant/owner choice, assistant active, owner handling, expired or disabled. Offer explicit resume only where it already applies. Do not repeat onboarding just because the admin opens the tab.
- Render only the latest ten retained records. If older messages are unavailable, say so. Do not add an infinite-scroll history importer or silently collect all chats.
- Delivery must reflect actual evidence. “Sent to WhatsApp” is not a delivered/read receipt; do not draw blue ticks that imply a read event the app has not received.
- Viewing or switching contacts must never send anything. A manual live-send composer is not part of this handoff's required V1 work; keep the live thread read-only unless a separate owner-reply feature is explicitly implemented and tested.
- An optional **Offline simulator** mode can use the same bubble UI with a prominent Simulation label and a text composer. Its backend must call the conversation engine with isolated fixture state and a fake sender, never the live event/bridge send path. Resetting it must not reset a live customer chat.
- Preserve owner access, in-memory keys and focused/foreground polling. Do not persist chat content in a global browser cache. Provide loading, unavailable, retry and empty states, accessible controls and Telugu font support.

## 11. Exact implementation order for the next bot

1. **Read and reproduce.** Read this handoff, the architecture/business reviews and the measured benchmark. Run the adapter checks and baseline commands below before changing prompts. Record existing scores and failed cases; do not assume the current bot already supports the target flow.
2. **Extract a transport-independent dialogue service.** Keep WhatsApp event authentication, freshness, self-chat gates, send permits and cancellation in the adapter. A dialogue function should accept recent messages, typed state and injectable read-only catalogue tools, and return reply text, structured state, product references and proposed handover. It must not call WhatsApp itself. This is the offline simulator/test boundary.
3. **Implement language-first onboarding.** Add a language-choice state, persist English/Telugu/Tenglish preference, then assistant/owner choice. Update the history UI's state union and translations. Preserve the first shopping enquiry; keep existing owner-handled sessions paused. Test natural text plus optional language shortcuts, without reintroducing `/agent` activation.
4. **Fix turn interpretation and context.** Add details, refinement, clarify, greeting/thanks and policy-uncertainty actions; validate schemas and filter patches. Distinguish unchanged/set/clear fields. Keep last result IDs and bounded selection state. Use at most the ten-message window and do not let gibberish overwrite good filters.
5. **Complete quote/forward references end to end.** Bridge preparation exists in source and has unit tests. Add bounded backend event fields and delivery-reference handling, persist same-chat ID-to-product references, resolve single-product replies deterministically and clarify ambiguous lists. Do not restart the bridge merely to deploy half of this contract. Forwarded claims remain unverified.
6. **Improve response quality and catalogue readiness.** Answer the actual question using fresh product facts and short language-appropriate wording. Explain missing category/audience rather than guessing. Add owner-visible missing-details feedback; correcting catalogue facts requires the owner's confirmation, not automatic relabelling by a model.
7. **Build the Chats tab and optional simulator.** Follow section 10, keeping simulation separate from live history/sending. Update navigation, types and translations together. Test narrow mobile widths, Tenglish/Telugu, unavailable history and owner-handled status.
8. **Run acceptance and compare.** Reuse the same fixture corpus, add new onboarding/reference/media-policy assertions and run deterministic plus real-model tests. Inspect the failed replies manually. Preserve all hard stock/ownership gates. Report before/after scores and remaining gaps; only deploy the complete slice after required checks pass.
9. **Later: version-two media.** Add bounded image interpretation/similarity and voice transcription as separate capabilities after text quality is satisfactory. Confirm the configured provider/models and keep document rejection explicit.

No new database provider, vector service, multi-agent runtime or auth migration is required to begin these steps. Existing JSON conversation state may support the new fields; if schema changes are necessary, use a reviewed Alembic migration and test it on an isolated branch first. Preserve other in-progress inventory/UI changes in this workspace.

### Reproducible commands

From the repository root, enter the API directory once:

```bash
cd api
uv run python -m scripts.benchmark_whatsapp --help
uv run python -m scripts.benchmark_whatsapp --self-check-only
uv run python -m scripts.benchmark_whatsapp --label "current offline baseline" --output ../docs/whatsapp-agent/benchmarks/current-offline.json --report ../docs/whatsapp-agent/benchmarks/current-offline.md
```

For real-model interpretation over the **same synthetic catalogue**, with the existing server AI key configured:

```bash
uv run python -m scripts.benchmark_whatsapp --live-ai --label "current live-AI baseline" --output ../docs/whatsapp-agent/benchmarks/current-live-ai.json --report ../docs/whatsapp-agent/benchmarks/current-live-ai.md
```

`--live-ai` uses the cloud model and measures its actual replies; it still does not connect to WhatsApp, the shop database or product storage. Keep provider failures in the report. Use `--max-turns` for a smaller diagnostic run and report that smaller sample size explicitly. Timing in offline fixture mode is local harness timing, not customer-visible WhatsApp latency.

After implementing the candidate, run the same commands with different candidate output/report filenames so baseline evidence is preserved. The current runner's fake SQL adapter must be updated or replaced by injected tools when retrieval code changes. Its supported assertions are not a substitute for onboarding, live-session cancellation or UI tests.

From the repository root, run the existing relevant checks as well:

```bash
npm --prefix whatsapp-bridge test
cd api
uv run pytest -q tests/test_whatsapp_agent.py tests/test_whatsapp_contact_rules.py tests/test_whatsapp_pairing.py
```

For UI changes, run app typecheck, Expo lint and the web export. Read `app/AGENTS.md` and the matching Expo SDK documentation before changing React Native/Expo APIs. Do not run live database integration tests against the owner's conversations merely to obtain a benchmark score.

## 12. Sources and further detail

- [Groq structured outputs](https://console.groq.com/docs/structured-outputs): schema adherence does not guarantee semantic accuracy. Server validation and benchmark assertions remain necessary.
- [Groq reasoning controls](https://console.groq.com/docs/reasoning): token/effort settings vary by model and must be checked when tuning extraction latency and truncation behaviour.
- [Baileys receiving updates](https://github.com/WhiskeySockets/baileys.wiki-site/blob/main/docs/socket/receiving-updates.md): transport events supply message updates; they are not a conversation-memory implementation.

The recommendation to fix structured context before adding RAG/runtime agents is an architectural judgement based on the inspected failures, not a claim that retrieval is never useful.
