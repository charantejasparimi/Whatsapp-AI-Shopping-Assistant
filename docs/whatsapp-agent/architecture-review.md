# WhatsApp shopping assistant: architecture review

## Recommendation

Keep one conversation coordinator, typed read-only catalogue tools, PostgreSQL as the source of stock truth, and a small bounded conversation state. Improve reference resolution and filter updates before adding vector retrieval or multiple runtime agents.

A clothing inventory is mostly structured: brand, category, audience, size, colour, price and confirmed quantity. SQL can enforce these together and recheck the actual stock before answering. The language model should interpret the customer's words and optionally phrase a verified result; it must not create prices, quantities, product identifiers, policies or promises.

This is a recommendation for this shop's current workload, not a claim that SQL solves every semantic search problem. Add semantic retrieval later if a measured set of enquiries cannot map reliably to catalogue attributes, synonyms or a modest text index. Retrieve candidate product IDs, then apply current availability and price constraints in SQL. Use retrieval over owner-approved policy documents when those documents exist; do not treat generated chat replies as authoritative policy.

## Observed implementation gaps

The reviewed implementation sends only the current text and prior search filters to intent extraction. It does not pass the recent dialogue, selected result list, quoted-message identity or structured selection. A follow-up such as “tell me more about this” therefore has no dependable referent.

The bridge previously extracted the text of a reply but omitted its quoted-message context. Product photos were sent without returning their actual WhatsApp message IDs and catalogue references to the conversation store. This prevents the backend from resolving a customer's reply to a particular product photo.

The search path splits free-text search words and requires a match for every word. That is safe from invented availability, but it can also turn normal conversational language, plural forms, brand spelling differences and service questions into an over-constrained catalogue query. Search intent and search tokens should be separate.

The reported failure sequence—browse suggestions, an Adidas shirts enquiry, unintelligible text, a budget update, then a quoted “tell me more” follow-up—is a useful regression case. This review did not independently inspect private message contents; the sequence was provided as a failure summary. It must be reproduced offline against fixtures before reporting a measured improvement.

## Proposed conversation state

Keep only the latest ten retained messages as requested. Alongside that bounded text window, store small structured state:

- Current constraints: category, brand, audience, size, colour, budget and language, with explicit set/clear/unchanged operations.
- Last result references: product IDs, displayed list positions and the specific eligible variants shown. These are references, not cached truth about quantity or price.
- Selected product/variant, if the customer made an unambiguous selection.
- At most ten recent delivery references mapping a WhatsApp message ID to a product ID and optional colour key, within this chat only.
- Session state, revision and expiry for consent, owner takeover, cancellation and the existing ten-minute inactivity rule.

Structured references must not become a second unbounded chat archive. Drop old delivery references and clear stale selections when the owner resets the conversation, eligibility changes, or the session expires. Revalidate any retained product reference against the current database before displaying details.

## Turn processing

1. Enforce approved-contact and self-chat controls. Apply replay protection and owner takeover before model work.
2. Resolve explicit context first: a quoted WhatsApp message ID in this same chat, a valid displayed result number, or an explicit product name. A quote is context, not permission to execute actions.
3. If a quote references a delivered product photo or single-product detail message, select that product deterministically. If several products were in the quoted text and the selection is ambiguous, ask one short question instead of choosing arbitrarily.
4. Interpret the turn as a search, refinement, detail request, service enquiry, acknowledgement, unclear input, unrelated question or owner request. Use recent conversation and structured state as data.
5. Apply only the requested filter changes. “Under 200” changes budget while preserving the prior category and brand. “Any brand” clears the brand. Unintelligible input does not erase the last valid shopping context.
6. Call read-only tools with validated arguments: search catalogue, get one product, get eligible variant photos, or get an owner-approved service/policy answer.
7. Render price, fabric, sizes, colour and availability from fresh database results. Missing information should be named plainly; never substitute a guess.
8. Preserve the send-permit check after model work. Record actual delivery references only for messages that the bridge successfully acknowledged as sent.

## Quoted and forwarded messages

The bridge now forwards optional bounded `reply_to_id`, `quoted_text` and `is_forwarded` fields. Quoted text is limited to 1,000 characters; identifiers are limited to 150 characters. Wrapped text and media captions are handled without fetching the customer's media. These fields remain untrusted customer context.

Prefer an actual message-ID reference from this chat. Quoted product names can be a fallback only when they uniquely match the current result references and the selected product still exists. A forwarded message from elsewhere is not evidence that this shop has the advertised product or price. State uncertainty and search the actual catalogue instead.

For outbound product images, the backend may include `product_id` and `colour_key` beside the image URL. The bridge reports actual sent image IDs in delivery `references`. A single-product text reply may use the same top-level product fields. A multi-product list must not be tagged as a single product. References describe items actually sent; failed or skipped photos are not recorded as delivered product references.

## Tool and retrieval boundaries

The model does not receive arbitrary SQL execution, HTTP fetch, stock edits, payment confirmation, unrestricted messages, or access to unrelated chats. Product-photo URLs originate from the backend's storage signing function. Policy answers must originate from owner-approved content or be handed to the owner.

A separate planning agent, search agent and critic agent would add latency and coordination without fixing the missing reference data. Use one coordinator with a narrow, validated tool interface first. Benchmark model alternatives offline for interpretation accuracy and latency only after the task representation is stable.

PostgreSQL text search or a maintained synonym map can improve candidate lookup without changing the authority of stock data. Embeddings are optional candidate retrieval, not a replacement for live stock constraints, structured filter merging or quote resolution.

## Offline acceptance benchmark

Run deterministic tool fixtures and recorded/synthetic dialogue cases. Do not send test outputs through WhatsApp, alter the owner's live conversation state, or print private phone numbers or raw chat transcripts in benchmark reports.

| Case | Expected result |
|---|---|
| Browse two products, then “second one” | Select result 2 and fetch current details. |
| Reply to a product photo with “tell me more” | Resolve actual sent photo ID to its product; show verified details. |
| Reply to a multi-product list with “this one” | Ask which product, unless another unique selection is present. |
| Brand/category query, then gibberish | Ask for clarification and preserve valid filters. |
| Then “budget 200” | Update budget only, preserving brand/category and selection where applicable. |
| “Any brand, keep the same size” | Clear brand, retain size. |
| Telugu or transliterated Telugu refinement | Produce the same typed filter change as its English equivalent. |
| Forwarded price claim for a missing item | Do not confirm stock or match that price; use the database or owner handover. |
| Previously shown item becomes unavailable | State current unavailability; do not repeat stale quantities. |
| Missing fabric, price or service policy | Identify missing data or ask the owner; do not invent facts. |
| Unknown or cross-chat quoted ID | Do not resolve it to another chat's product; ask a focused question. |
| Owner takeover during model execution | No pending assistant send is permitted. |

Report separate measures for intent accuracy, filter-preservation accuracy, reference-resolution accuracy, factual grounding, clarification quality and latency. Hard failures are invented stock/price, cross-chat leakage, sending after owner takeover, or replying to an unapproved contact. Count these explicitly; a friendly reply alone is not success. Document model/version, fixture corpus, case count, passing count and any untested limitations. Do not present planned cases as executed benchmark results.

## Sources checked

- [PostgreSQL text-search introduction](https://www.postgresql.org/docs/current/textsearch-intro.html) describes text-search facilities for matching natural-language documents. A text index can retrieve candidates; this review's requirement to recheck structured inventory is an application design decision.
- [Groq structured outputs](https://console.groq.com/docs/structured-outputs) documents schema-constrained output support. Validate returned arguments server-side and account for actual model compatibility; structured output alone does not establish factual correctness.
- [Baileys receiving updates](https://github.com/WhiskeySockets/baileys.wiki-site/blob/main/docs/socket/receiving-updates.md) documents incoming message events. The bridge implementation was also checked against the installed package's message structures; historical availability is not guaranteed by the event interface.

## Validation for this change

The Node bridge tests cover nested quoted/forwarded context, field bounds, no media fetch, actual sent product-reference IDs, skipped invalid references and partial photo failures. No WhatsApp sends, bridge restart or live conversation mutation is part of these tests. Backend interpretation and retrieval benchmark results belong in the separate benchmark report.
