# WhatsApp Shopping Assistant — Implementation Plan

**Status:** local text-testing implementation is running; both owner switches default off. Production features below remain a roadmap.

**Updated:** 3 December 2026.

**Implemented first slice:** [Admin QR pairing](../../whatsapp-bridge/README.md) now provides connection status, QR display/expiry and saved-session reconnect handling. Approved contacts and bounded text-shopping test sessions are implemented. Automatic replies and self-chat testing have separate owner switches, off by default.

**Conversation-quality review:** [Current failures, revised multilingual flow, architecture and offline benchmark handoff](conversation-quality/README.md).

**Latest requirement update:** the next conversation version welcomes the customer, asks a natural-language preference (Telugu, English or Tenglish), then offers assistant or owner. Normal text is accepted; commands are optional. This replaces the older opening-flow proposal below. Photo matching and voice transcription remain version two, and PDFs/documents are unsupported in version one. See the linked handoff for implementation status and offline benchmark limits.

**Audience:** the Shop owner and the developer implementing the WhatsApp phase.

The customer uses WhatsApp to find products, see real product photos, refine choices and ask about printing or tailoring. The existing Shop admin app remains the place where the owner maintains products, inventory, orders and assistant controls.

## 1. Final decisions

These decisions supersede the earlier slash-command and manual contact-selection proposals.

| Topic | Agreed behaviour |
|---|---|
| Test audience | Only the two or three contacts explicitly approved by the owner. The numbers have not yet been supplied in this plan. |
| Other contacts | No automated replies and no AI processing of their conversations. |
| Groups, channels and status | Outside the initial test. No automated posting, monitoring or replies. |
| Activation | No `/agent` command is required. An eligible fresh greeting or shopping enquiry receives the opening choice. |
| Customer choice | Shopping assistant or Shop owner. Start shopping assistance only after the customer selects it. |
| Owner choice | One acknowledgement, then silence until the owner explicitly resumes the assistant. |
| Owner intervention | A normal owner reply pauses the assistant for that chat. |
| Subject scope | Shop products, availability, clothing suggestions, printing, tailoring and related shop policies. |
| Unrelated questions | A short scope response; no general-purpose chatbot conversation. |
| Timeout | Ten minutes without a new customer message expires an assistant session. This is an inactivity timeout, not a hard ten-minute limit on an active conversation. |
| Old messages | Never auto-reply to history sync/replay or messages already over ten minutes old. |
| Cloud AI | The owner approved sending the message/image content needed for the selected conversation to the existing cloud AI provider. |
| Language | Customer replies can use Telugu, English or mixed language. This implementation document is in English. |
| Initial release | Customer-initiated enquiries, catalogue search, photos and human handover. No promotional campaigns or automatic payment collection. |

Only reply after receiving a message. Merely adding a number to the allowlist does not send it a greeting.

## 2. Opening messages and conversation flow

### Opening choice

> Hi! Welcome to our shop. I’m the automated shopping assistant. Who would you like to speak with?
>
> 1 — Shopping assistant
>
> 2 — Shop owner

Use the equivalent wording in the customer's language. Plain numbered text is the baseline; do not depend on interactive WhatsApp buttons until their behaviour is verified for the chosen Baileys version.

Recognise natural choices such as “bot,” “assistant,” “owner,” and their Telugu equivalents, as well as the numbers. Interpret a numeric choice using the menu currently pending, rather than treating every “2” as owner takeover.

### After choosing the assistant

> What are you looking for?
>
> 1 — Browse clothing
>
> 2 — Find items by size and budget
>
> 3 — Send a photo for suggestions
>
> 4 — T-shirt printing or tailoring
>
> 5 — Speak to the owner

After this, support normal conversation. Do not repeatedly show menus or ask permission to continue. Ask one or two necessary questions at a time when information is missing. Reuse details the customer has already given.

For example, “Green hoodie, XL, below ₹1,000” already supplies type, colour, size and budget. Search directly after assistant selection; do not ask those questions again. Retain the initial shopping enquiry while waiting for the customer's bot/owner choice.

### Handover

> I’ll leave this conversation with the shop owner now.

Send this acknowledgement at most once per handover. Cancel unsent automated replies. The assistant remains silent even if the customer sends “Hi” again, until the owner explicitly resumes it through admin controls.

If the owner intervenes while a response is being generated, pause immediately and suppress that pending response.

### Unrelated questions

> I can help with shopping, product availability, printing and tailoring only.

Do not pretend to answer unrelated questions. Avoid repeatedly sending the same scope message to rapid duplicate messages.

### Expired session

After ten idle minutes, stop pending follow-ups. Do not send a proactive “session expired” message. A later fresh customer message can receive the opening choice again, unless the chat is owner-handled.

Only customer activity refreshes the inactivity deadline. Outgoing bot messages, delivery events and retry attempts do not extend it.

## 3. What exists today

The application already uses an Expo/React Native admin frontend, a FastAPI backend, Neon Postgres, private Neon Object Storage and Groq for AI requests. Stock is organised by model, colour and size, with photos per colour and logged quantity adjustments.

The current photo-first flow supports multiple photos, optional colours, optional brand/code, editable audience/category/fabric choices, and uncounted stock. Orders for printing and tailoring have also been added by the parallel implementation work.

The root README contains older phase descriptions, including the removed collage workflow. Use [newchanges.md](../../newchanges.md) and current code to verify the latest implemented behaviour. The fixes listed in [fix.md](../../fix.md) have a subsequent implementation commit, `0c18747`; recheck its acceptance cases rather than assuming those issues are still unfixed.

**The WhatsApp shopping assistant described here is not implemented.** In particular, the existing Shop API has no bridge-specific ingest route, customer conversation state machine or outgoing WhatsApp product-photo flow.

### Existing bridge candidates

| Candidate | Local source | Declared dependency | Assessment |
|---|---|---|---|
| Modular bridge | `/home/charantejas/Documents/Projects/Ultrascan/ultrascan-/amr/bridge` | `baileys` `7.0.0-rc14` | Preferred starting point to evaluate: separate extraction, filtering and retry modules, with offline tests. |
| Earlier bridge | `/home/charantejas/Documents/Projects/amruth29sep` | `@whiskeysockets/baileys` `6.7.5` | Reference only initially. Its scripts point to a missing `src/index.js`, while a root `index.js` exists. |

The modular bridge entry point is `src/index.js`; supporting modules include `extract.js`, `groups.js` and `retryQueue.js`. Its 42 extraction/group-store tests passed during the earlier inspection. This does not establish installed-package resolution, live pairing or delivery compatibility.

Adapt a Shop-specific copy/module under this repository, proposed as `/whatsapp-bridge`. Keep the source projects and their sessions untouched. Do not copy another project's WhatsApp credentials or automatically start both implementations on the same account.

### Changes required in the modular bridge

- Direct-message capture currently defaults to disabled. Enable it only together with strict approved-contact filtering; enabling every direct message is not the intended test configuration.
- It currently forwards to `POST /ingest/whatsapp`, which is not part of the Shop API. Replace this with the Shop event contract below.
- Its current `/send-message` route sends text only. Add a validated product-image/caption send path.
- It captures the account's own messages for conversation history. Distinguish bot sends from genuine owner replies to prevent echo loops and accidental handover.
- Its group/channel discovery, history syncing and capture defaults do not match this test. Remove or disable that processing for the Shop adapter; do not reuse the whole ingestion configuration unchanged.
- Apply contact and freshness checks before media download, persistence or AI calls. Reapply freshness checks when draining the retry queue.
- Keep useful reconnect and retry logic, but add database deduplication, per-chat ordering and outgoing-message tracking.
- Verify the chosen package version, runtime requirements and real media sends before pinning it. Version 6 and version 7 are not drop-in interchangeable; see the [official Baileys repository and migration notice](https://github.com/WhiskeySockets/Baileys).

## 4. Architecture and responsibility boundaries

```text
Customer WhatsApp
    -> Shop Baileys bridge
    -> contact/freshness checks
    -> authenticated FastAPI event ingestion
    -> persisted event + per-chat worker
    -> conversation policy + AI intent extraction
    -> validated catalogue search
    -> final stock/policy validation
    -> outgoing-message record
    -> bridge sends text and/or actual product photos
```

The bridge handles WhatsApp transport. FastAPI owns business rules and authorisation. Postgres owns conversation state, deduplication and delivery records. Groq interprets language/images and helps phrase responses; it does not decide permissions, invent inventory or execute arbitrary database queries.

AI may request only narrow, validated operations such as catalogue search, product details, shop-policy lookup and owner handover. Ordinary customer chat cannot edit stock, prices, payments or other customers' orders.

For the initial deployment, a Postgres-backed event queue/outbox is sufficient to evaluate. A separate worker consumes it; the HTTP ingest request should acknowledge durable receipt quickly rather than waiting for AI and WhatsApp delivery. Add another queue service only if measured load requires it.

## 5. Event eligibility and identity

Perform checks in this order:

1. Verify bridge authentication and the configured shop account.
2. Determine whether this is a fresh incoming customer message, an owner message, a known bot echo, or a replay/delivery event.
3. Resolve the direct-chat identity against the explicit test allowlist. Handle WhatsApp phone-number and LID addressing using the paired account's verified mapping. Do not assume every chat identifier contains a phone number. An unresolved identity receives no automatic reply and is shown to the owner as a mapping issue.
4. Reject non-allowlisted contacts, groups, channels and status broadcasts from bot processing.
5. Reject historical/replayed events and customer messages older than 600 seconds, even when they arrive after a reconnect. Do not silently accept events with missing or invalid timestamps as fresh customer triggers.
6. Deduplicate by `(shop_account, chat_identity, message_id)` before AI or sending.
7. Process accepted events in order within one chat. Different customer chats may run concurrently.
8. Recheck current allowlist, human-handover state, inactivity deadline and conversation generation immediately before sending.

Keep a small clock-skew allowance for valid live events, with anomalous future timestamps logged as a diagnostic. The ten-minute limit must be tested at the boundary.

Do not load other contacts' histories for context. After reconnect, an old “1” or old shopping request must never start a new bot conversation.

## 6. Conversation state machine

| State | Event | Result |
|---|---|---|
| Blocked | Any message from an unapproved contact | No bot reply and no AI call. |
| Eligible, no active session | Fresh greeting or shop-related enquiry | Send the opening choice once; enter Awaiting choice. |
| Eligible, no active session | Unrelated personal message | Do not take over an unrelated owner conversation. |
| Awaiting choice | Customer chooses assistant | Enter Bot active; use a retained shopping request or show the shopping menu. |
| Awaiting choice | Customer chooses owner | Enter Human handled; acknowledge once. |
| Awaiting choice | Ambiguous response | Give one short choice clarification; do not start shopping actions silently. |
| Bot active | Shop-related request | Search, clarify missing details, or recommend products. |
| Bot active | Unrelated request | Give the short scope response. |
| Any bot-managed state | Genuine owner reply or customer asks for owner | Enter Human handled; cancel unsent bot work. |
| Any bot-managed state | Ten minutes of customer inactivity | Expire the session without a proactive message. |
| Human handled | Customer message | Bot stays silent. |
| Human handled | Owner explicitly resumes | Permit a new opening choice on the next fresh customer message. |
| Any | Owner disables assistant or removes contact | Block new sends and cancel pending work immediately. |

Persist state across process restarts. A handover should increment a conversation generation/version; a worker holding an older generation cannot send its delayed response. Once a message has already been sent, handover cannot retract it; record that delivery accurately.

## 7. Catalogue and availability rules

Create a read-only catalogue service for the assistant instead of exposing unrestricted admin endpoints.

- Search by clothing type, audience when explicitly given, brand when relevant, colour, size, fabric, budget, occasion and fit preference.
- Begin with structured SQL filters. Add semantic similarity only when catalogue size and real search failures justify it.
- Return product and colour/size identifiers, approved descriptions, photos, price/quote status and current confirmed availability.
- Exclude archived or owner-disabled products, removed photos, uncounted variants and variants with zero available stock from “available now” recommendations.
- Add an owner-controlled assistant-publish/ready flag. A product can be shown when it has an eligible confirmed variant; other incomplete variants must not be advertised as available.
- A colour without size rows is uncounted, not confirmed zero or confirmed available. Use an explicit one-size label where appropriate rather than guessing a size.
- If product size measurements or material facts are missing, ask the owner/customer as appropriate; do not invent them.
- A null price means quote/market price, not free. Do not include an unconfirmed price as a guaranteed match under a strict budget.
- Photos must belong to the recommended colour. Untagged photos may be general reference photos only, clearly labelled; never describe them as confirmed photos of a named colour without review.
- A missing product photo is not a reason to fabricate an image. Offer verified text details or owner assistance.

Revalidate selected options before sending and again before any later purchase/reservation confirmation. A greeting or suggestion alone must not reserve stock.

## 8. AI understanding, memory and product presentation

Use the existing server-held Groq integration. Verify that the configured text/vision models support the required operations when implementation begins; keep credentials out of the app and bridge payloads.

Extract a structured intent and constraints, validate them on the server, then call catalogue operations. Required result categories include greeting, assistant choice, owner choice, search, refine search, reference-photo request, printing/tailoring enquiry, unrelated and uncertain.

Remember within the session: category, size, budget, preferred colours/fabric/fit, occasion, products shown and the selected option. Missing or low-confidence details should trigger a short question, not an invented answer.

Present at most three options initially. Each includes a real variant photo when available, product name, short selection reference, confirmed price or quote status, relevant size/colour and a brief reason for the match. Bind “the second one” to the stored recommendation list for that chat, not to a newly reordered search result.

Support “cheaper,” “same in black,” “more options” and comparisons while retaining the customer's other constraints. If there is no exact match, explain which requirement differs before offering alternatives.

Use short, natural messages. Combine rapid customer fragments into one turn using a small bounded debounce, while handling owner takeover immediately. Do not send an AI response to every typing fragment or repeat a menu after every message.

## 9. Customer/reference photos

Clarify the task when an image alone is ambiguous: similar garment, matching outfit, or general style advice.

- For a garment photo, identify visible garment type, colours, pattern and style, then compare with actual shop products.
- For a customer's own photo, provide optional outfit/colour coordination advice. Ask for usual size, preferred fit, budget and occasion only as needed.
- Never claim exact body measurements or clothing size from a photo. Use the customer's measurements and the product's size information to discuss fit.
- Avoid appearance ratings or assumptions about identity or sensitive personal traits. Colour/style recommendations should be respectful suggestions, not promises about what someone must wear.
- Keep customer-photo processing temporary by default; make the retention period explicit in configuration and the customer-facing notice.
- Decode and validate incoming files, bound their size and type, and avoid retaining duplicate copies in the bridge queue, application database and logs.

The owner approved cloud processing, so this is not a local-only design. Send only the selected conversation context and images needed for the task. Do not claim that cloud processing or deletion from the application establishes deletion from the provider's systems; check the provider's applicable retention settings separately.

## 10. Suggested database additions

These are proposed migrations, not existing tables. Choose the next free Alembic revision when implementing; another session is actively extending this repository.

| Record | Main purpose |
|---|---|
| `wa_accounts` | Shop bridge identity and enabled/connection state; no plaintext WhatsApp credentials. |
| `wa_allowed_contacts` | Explicit test contacts, verified phone/LID mapping and enabled state. |
| `wa_conversations` | Chat identity, state, generation, language, last customer activity, expiry and structured preferences. |
| `wa_messages` | Message identity, direction/origin, timestamp, necessary content/media reference and processing state. |
| `wa_events` | Durable incoming work with deduplication key, attempts, eligibility and processing status. |
| `wa_outbox` | Intended replies, originating event, conversation generation, payload references, delivery state and WhatsApp message identity. |
| `wa_recommendations` | Ordered product/colour/size selections shown in a particular conversation turn. |
| Shop settings | Assistant enable flag, hours, location, approved policies, timeout and retention settings. |
| Catalogue publication fields | Owner approval for assistant visibility and confirmed-stock metadata. |

Use unique event constraints and transactional state changes. Store recommendation references rather than treating cached prices/quantities as indefinitely valid. Keep customer-media references separate from reusable product photos.

## 11. Proposed service contracts

These routes are proposals. They are not available yet.

| Route/operation | Responsibility |
|---|---|
| `POST /whatsapp/events` | Authenticated bridge ingestion of eligible events; durable receipt and duplicate acknowledgement. |
| `POST /whatsapp/delivery-events` | Update outbound delivery/acknowledgement state without triggering AI. |
| Internal `search_catalogue` / `get_product` | Validated read-only catalogue operations. |
| `GET /whatsapp/admin/status` | Owner-only connection/worker status; no raw credentials. |
| `GET /whatsapp/admin/conversations` | Owner-only list of approved test chats and recent necessary messages. |
| `POST /whatsapp/admin/conversations/{id}/takeover` | Pause and cancel unsent bot work. |
| `POST /whatsapp/admin/conversations/{id}/resume` | Permit a new bot-choice session. |
| Owner-only assistant/contact settings | Enable/disable the assistant and manage approved contacts. |
| Private bridge text/media send operations | Send an outbox item through the paired account. |

Incoming payloads need account, stable chat identity, message ID, WhatsApp timestamp, event origin/history indicator, sender direction and text or a bounded media reference. Sign/authenticate the bridge request; never accept customer-supplied flags as proof of owner identity.

Outgoing media must use an approved product-photo reference, not an arbitrary URL suggested by the model. Mint/refresh private object links near send time, or fetch the image through a controlled server operation. Product photo links may expire while queued.

## 12. Reliability and operation

- Use one paired bridge connection per shop account initially, with durable session storage across restarts. Do not put session files on disposable storage without a persistence plan.
- The copied sample's filesystem auth helper is a prototype starting point. Evaluate a production-appropriate auth-state store for the chosen Baileys version before deployment.
- Protect both owner admin controls and bridge service calls. The current no-login development API is not a suitable public deployment boundary.
- Keep the bridge off the public browser-facing API surface. Owner-only QR/pairing controls must not expose session secrets to customers.
- Keep a global emergency stop that is checked at final send time, including by retrying workers.
- Record outbound intent before attempting to send. If the network fails after WhatsApp may have accepted a message, mark delivery as uncertain and reconcile when possible; do not blindly resend. Do not claim guaranteed exactly-once delivery across network failures.
- Persist sent bot message IDs so their echoes are not mistaken for owner replies. Serialize sends per chat and account for the echo arriving before its acknowledgement is recorded.
- Retry transient failures with bounded backoff. Expired events, cancelled generations and human-handled conversations must not reappear as replies after an outage.
- If AI/catalogue access fails, use one truthful fallback and offer owner assistance when sending is still permitted. Do not claim the owner is instantly available unless that is known.
- Log processing/delivery status and timings, not credentials, full personal photos or unnecessary conversation contents.
- Keep cloud costs observable and cap calls, image sizes and per-contact traffic. Open-source transport does not establish zero hosting, storage or AI cost.

Deployment planning should keep the API and database close enough to reduce round trips, and provide a persistent bridge/worker runtime. Measure actual end-to-end performance; a particular response time is not guaranteed by region choice alone.

## 13. Admin interface

Add a compact WhatsApp section to the existing admin app:

- Connection status, pairing controls and assistant enabled/disabled state.
- The approved test-contact list; no bulk contact import or unsolicited messaging screen in the MVP.
- Per-chat state, latest activity, last processing error and recent necessary messages.
- Take over / Resume controls with an obvious human-handled badge.
- Approved shop information: hours, location, delivery, returns, pricing/quote policy and service offerings.
- Per-product assistant visibility and incomplete-data warnings.

The earlier manual contact-selection/full WhatsApp-client proposal is out of scope. A small conversation view is for supervising and taking over actual customer enquiries, not rebuilding the entire WhatsApp application.

## 14. Printing, tailoring and purchase requests

The first release can gather the enquiry and hand it to the owner. Later, reuse the existing Orders service through explicit, narrowly scoped operations after reviewing its business rules.

- Collect garment/service type, quantity, sizes, design/reference, required date and whether garments are supplied by the customer or shop.
- Customer-supplied garments do not reduce shop stock.
- Custom printing and wedding-work quotes need approved pricing rules or an owner quote. Do not invent a final price or promised completion date.
- A customer's “I want this” is purchase interest until the relevant availability and confirmation steps succeed.
- Add transactional reservations before offering guaranteed holds. Availability is then on-hand stock minus active reservations; do not subtract reservations twice when completing a sale.
- Confirm totals and details with the customer before creating a confirmed request. Duplicate WhatsApp events must not create duplicate orders.
- Do not mark a payment received without a trusted payment event or owner confirmation. Payment integration is a later phase.
- Any order-status lookup must be tied to the requesting customer's verified identity; a guessed order number is insufficient.

## 15. Implementation phases and acceptance gates

| Phase | Work | Done when |
|---|---|---|
| 0. Inventory readiness | Recheck the completed stock fixes; add assistant publication/availability rules and approved shop policies. | Uncounted/archived items cannot be promised as available; stock and history survive photo changes. |
| 1. Shop transport adapter | Isolated bridge, contact identity mapping, fresh-event filtering, authenticated ingest, durable queue, text send and delivery tracking. | A controlled test account receives one eligible event without processing other contacts or history. |
| 2. Conversation control | Opening choice, menu, bot/human states, inactivity expiry, emergency stop and owner takeover. | Every transition and cancellation passes deterministic tests before AI is attached. |
| 3. Text catalogue assistant | Structured intent, read-only catalogue search, short-lived memory, verified prices/sizes and no-match handling. | A customer can ask, refine and compare products without repeated questions or invented stock. |
| 4. Actual product-photo replies | Variant-matched image/caption sends and signed-link refresh. | The displayed photo, colour, size and price all refer to the same selected catalogue option. |
| 5. Reference-photo assistance | Image understanding and respectful similarity/outfit suggestions. | Suggestions come from real shop products and do not guess customer measurements. |
| 6. Service/purchase workflows | Owner-approved enquiry/order capture, then reservations/payment integration only when their rules are implemented. | Confirmation, stock ownership and duplicate prevention are correct for shop and customer-supplied garments. |

Each phase should be reviewable on its own. Do not connect a live account simply to test pure extraction or state-machine logic.

## 16. Test checklist

Automated tests should use a fake clock, fake transport and fake AI wherever possible.

### Eligibility and control

- Approved contact receives one opening choice; a non-approved contact receives nothing and causes no AI call/media download.
- Group/channel/status events are ignored. LID mapping and unresolved identity are covered.
- Choosing owner suppresses subsequent automatic replies until explicit resume.
- Genuine owner replies cancel a pending AI response; bot echoes do not pause the session or create loops.
- Messages arriving as duplicates, out of order, through reconnect history or after ten minutes do not trigger stale replies.
- At ten idle minutes the session expires; a fresh later message starts a new choice, while a human-handled chat stays silent.
- Removing a contact or disabling the assistant blocks an already-queued send.
- A restart preserves human-handover state and does not resend greetings or delivered messages.

### Shopping and photos

- Full requests use supplied category/size/budget directly; partial requests ask only for missing essentials.
- “Cheaper,” “same in black” and “second one” resolve against the correct conversation context.
- Archived, uncounted, zero-stock and unpublished variants are excluded from availability promises.
- Quote-only pricing is never shown as free or a confirmed numeric budget match.
- Product photos match the selected variant; missing/expired links are handled without fabricated images.
- A customer's image does not cause guessed measurements, automatic inventory changes or unrelated catalogue matches.
- Malformed model output and adversarial message/image text cannot bypass the contact gate, handover or read-only tools.

### Failure handling and later orders

- AI timeout, catalogue outage, media-send failure and uncertain delivery have bounded recovery without duplicate replies.
- Printing customer-supplied garments leaves shop inventory untouched.
- Confirmed requests are idempotent; payment and order status are not fabricated.
- Telugu/English mixed chats are tested, with short readable replies and correct currency/size labels.

Finish with an end-to-end live test using only the owner-approved numbers, deliberate connection interruptions and a real product photo. Verify recipient-side delivery; a successful local send call alone is not proof of receipt.

## 17. Inputs needed before a live test

The plan can be implemented with mocks now. Before pairing/sending, configure:

- The two or three approved contact numbers and the dedicated shop account to pair.
- Shop name and approved shop/service policies. The generic welcome above works until a shop name is supplied.
- The subset of verified products allowed in recommendations.
- Owner-only access, bridge credentials, emergency stop and persistent session storage.
- Customer photo/message retention settings, provider settings and a small cloud AI usage budget.

Do not fill these with real contacts or credentials copied from another project. Customer selection of the assistant is required after allowlist eligibility; adding a test number alone does not activate shopping replies.

## 18. Handoff and current verification

This README is a design and implementation checklist. It does not apply migrations, change the bridge, start an account connection or send any messages.

Previously verified: both local source locations, the modular bridge's 42 offline extraction/group-store tests, and JavaScript syntax checks. Previously unverified: installed/live Baileys compatibility, Shop-specific event contracts, contact controls, product-media replies and the full conversation flow.

Preserve parallel work in the repository. Check the latest [newchanges.md](../../newchanges.md), current migration head and source before implementing. Use [fix.md](../../fix.md) as historical review evidence and regression cases, not an instruction to reapply fixes that are already committed.

### Safe checks for the existing reference bridge

These commands run its offline tests and parse its entry point. They do not pair an account or send messages:

```bash
cd /home/charantejas/Documents/Projects/Ultrascan/ultrascan-/amr/bridge
node --test test/extract.test.js test/groups.test.js
node --check src/index.js
```

Use the runtime required by the chosen package when building the actual adapter. Do not run the reference project's `start` or `dev` command as part of document verification; those start the live bridge process.

## Implemented test-contact settings

The WhatsApp page now includes Approved test contacts, backed by migration `0008_whatsapp_contacts`. The owner can save, edit, enable, disable and remove numbers, with three enabled contacts maximum. Indian ten-digit numbers are normalized to +91; international numbers require a country code. The list is empty until the owner adds numbers. These settings do not activate replies: inbound eligibility enforcement, customer choice, session expiry, catalogue replies and human handover remain future agent work.

Validation includes normalization/access tests, isolated PostgreSQL CRUD and limit tests, and a mobile browser form check. Database integration tests require `RUN_WHATSAPP_CONTACT_DB_TESTS=1` and an isolated migrated branch; they skip an existing owner list and clean up only their own test entries.

## Limited chat history for testing

The owner requested only the latest ten messages for the selected approved test chat, including self-chat testing. Do not import or retain the entire chat history or collect unrelated chats. Keep at most ten recent text/message records per eligible test chat for the initial history view and assistant context. De-duplicate by WhatsApp message ID, retain chronological order, and trim older records as new ones arrive. Bot-generated message IDs must be distinguished from genuine self-chat inputs so automated replies cannot trigger themselves. This history limit does not authorize automated replies to replayed messages.

The current bridge has no message/history handler. Existing pre-connection messages cannot be promised: availability depends on what the paired WhatsApp session actually supplies. Show available records and an explicit empty/unavailable state rather than inventing missing history. Historical records are context only; fresh-message processing must still enforce eligibility, activation and expiry rules. No outbound message is authorized by merely enabling history collection.

## Messaging test implementation

Migration `0009_whatsapp_agent` adds owner settings and bounded conversations. The bridge now processes only approved direct chats using verified phone/LID mappings; groups, status and unknown contacts are excluded. Self-chat is a separate explicit test mode. The assistant switch controls outbound replies independently of history collection. Both switches default off.

Only the latest ten message records per approved test chat are stored and shown. Short-lived message-ID metadata supports duplicate suppression without retaining older message bodies. Automatic full history sync stays disabled; the app displays messages actually supplied by WhatsApp and does not promise older pre-link history. History/append events never trigger replies.

The text flow supports opening assistant/owner choice, clothing filters, up to three current in-stock suggestions with existing product photos when available, printing/custom-enquiry collection, persistent owner handover and explicit resume. Current size quantities and prices are rendered by the server; AI extracts search filters rather than inventing stock. There is no reservation or checkout. Incoming photo/voice analysis is not implemented in this text-testing slice.

Owner intervention invalidates pending replies. A fresh permission check precedes each send; messages already submitted to WhatsApp cannot be recalled by switching the assistant off. Bot-generated IDs are persisted before sending to suppress self-chat echoes. The UI labels a successful send separately from recipient read confirmation. Cloud model access uses the existing server Groq configuration.

Implementation references: [Baileys receiving updates](https://github.com/WhiskeySockets/baileys.wiki-site/blob/main/docs/socket/receiving-updates.md), [Groq structured outputs](https://console.groq.com/docs/structured-outputs).
