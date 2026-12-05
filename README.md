# Retail Clothing Shop Assistant

A phone app for Retail Clothing Shop, a men's clothing and tailoring shop. The app replaces the stock notebook. It also runs a **WhatsApp shopping assistant** that answers customers from the real stock and passes orders to the owner. Every screen works in English or Telugu.

- **WhatsApp pairing:** [bridge setup](whatsapp-bridge/README.md)

**Status (5 Dec 2026):** stock, orders, statistics, downloads and the WhatsApp assistant (v3) all work. Everything runs on a local machine against a Neon Postgres project. The API is not deployed yet and there is no APK yet (Phase 9).

## Demo

### WhatsApp shopping assistant

Two real conversations with the assistant against the shop's stock, from the app's offline simulator (same bot, nothing sent to WhatsApp).

<table>
  <tr>
    <th>Tenglish: "banian undha" → vests → order</th>
    <th>English: styles and "cheapest under ₹450"</th>
  </tr>
  <tr>
    <td valign="top"><img src="docs/screenshots/whatsapp-tenglish.jpg" width="300" alt="Customer asks 'banian undha' in Tenglish; the assistant shows three vests with photos and prices, then takes 'rendodi M size 2 kavali' as an order for the second vest, size M, quantity 2"></td>
    <td valign="top"><img src="docs/screenshots/whatsapp-english.jpg" width="300" alt="Customer asks 'any checks shirt?' and gets the one checkered shirt in stock, then 'cheapest hoodie under 450?' and gets the ₹430 hoodie with photos"></td>
  </tr>
</table>

- "banian undha" (any vests?) finds vests, not trunks. "rendodi M size 2 kavali" (the second one, size M, two pieces) becomes an order for the owner.
- "any checks shirt?" understands the style. "cheapest hoodie under 450?" says what it searched and names the ₹430 hoodie.
- Every price, size and colour in a reply comes from the database. A fact checker blocks anything else.

### Admin app

<table>
  <tr>
    <td align="center"><img src="docs/screenshots/home.jpg" width="200" alt="Home screen with Stock and Orders tiles"><br><sub>Home</sub></td>
    <td align="center"><img src="docs/screenshots/stock-list.jpg" width="200" alt="Stock list with search, brand and clothing-type filters and low-stock chips"><br><sub>Stock list</sub></td>
    <td align="center"><img src="docs/screenshots/stock-item.jpg" width="200" alt="Item page with colour photos and plus/minus pieces per size"><br><sub>Item: pieces per size</sub></td>
    <td align="center"><img src="docs/screenshots/requests.jpg" width="200" alt="Customer requests from WhatsApp grouped by product, with Mark done, Open chat and Call"><br><sub>WhatsApp requests</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/screenshots/dropdowns.jpg" width="200" alt="Manage dropdowns: clothing types with their size format and range"><br><sub>Clothing types and sizes</sub></td>
    <td align="center"><img src="docs/screenshots/new-order.jpg" width="200" alt="New tailoring order form"><br><sub>New tailoring order</sub></td>
    <td align="center"><img src="docs/screenshots/downloads.jpg" width="200" alt="Downloads: stock list, photo catalogue, photos ZIP and orders list in Excel and PDF"><br><sub>Downloads</sub></td>
    <td align="center"><img src="docs/screenshots/home-telugu.jpg" width="200" alt="Home screen in Telugu"><br><sub>Every screen in Telugu</sub></td>
  </tr>
</table>

<sub>The product photos are sample listings used for testing. Customer names and phone numbers are blurred.</sub>

## What is built

### Stock
- **Photo-first Add stock:** colours chosen Flipkart-style, each with its own photos. A photo can also have no colour.
- **Sizes and quantities** are optional when adding. Each clothing type shows its own size buttons (see Dropdowns).
- **Item page:** +/- per size (never below zero, every change logged), add colour, add size, photos per colour.
- **Delete item:** asks for confirmation and hides the item from stock, downloads and the WhatsApp assistant. Undo is available straight after.
- **Stock list:** search, brand dropdown, Men/Unisex filter, clothing-type dropdown, and a low-stock chip.
- **Three tabs:**
  - **Stock items**
  - **Dropdowns:** audiences, clothing types and fabrics in English and Telugu. Each clothing type has its own **size format and range**: letters S–3XL, waist 28–40, free size, or automatic. Trousers, jeans, tracks and shorts default to waist sizes.
  - **Requests:** which customer asked about or ordered which product on WhatsApp. It is grouped by product, and each request shows the name, number, colour, size, quantity and time, with **Mark done**, **Open chat** and **Call**.
- **Sample catalogue:** 82 real men's products from Flipkart (7 per category, with photos, prices, colours and sample quantities). Each is tagged "Sample from Flipkart (id …)" in its saved note, so they can be removed together.

### Orders
- Tailoring and printing orders, with customers, a list of payments (balance = total − paid) and status steps:
  - **Tailoring:** new → measuring → stitching → ready → delivered
  - **Printing:** new → design → printing → ready → delivered
- **Order statistics:** month view, in shop time (Asia/Kolkata).

### Downloads
Stock list (Excel and PDF), a catalogue with photos (PDF), all photos (ZIP), and the orders list (Excel and PDF), in English or Telugu. Files are built in the background and opened with a 1-hour signed link.

### WhatsApp shopping assistant (v3)
- **Every new chat** starts with a language choice: తెలుగు, English or Tenglish (Telugu in English letters). The bot then keeps to that language.
- **Understands everyday messages** from basic and educated customers:
  - "naku jeans kavali 32 size", "chupinchu" (show me), "rendodi" (the second one), "teesukuntanu" (I'll take it)
  - styles within a type: "banian" (vests, not trunks), "formal shirt", "checks shirt", "striped", "printed", "plain"
  - "show more" / "inka chupinchu" (the next page of the same clothing type)
  - "cheapest hoodie under 450" (says what it is the cheapest of)
  - swipe-replies to product photos
  - "M size i want 10 quantity"
  - "naa order emaindi" (what happened to my order?)
  - "That's it thank you"
- **How it answers:**
  1. Fixed rules handle simple replies instantly.
  2. Otherwise one AI call plans the reply. The AI sees a shortlist of matching in-stock products and drafts a reply.
  3. A **fact checker** sends the draft only if every price, size, colour, product name and phone number matches the database. If not, a safe template reply is sent instead.
- **AI:** Isoquant first (paid, zero data retention), Groq as backup. Set `WHATSAPP_ENGINE=v2` to go back to the previous bot.
- **Orders:**
  - the bot asks the size, colour and **quantity**, then sends a summary to the owner and keeps helping, so several orders are possible;
  - every order and product enquiry becomes a **request** in the app;
  - "order status" answers from those requests.
- **Returning customers:** after 10 quiet minutes the bot asks "Continue where we left off or start new?" in the saved language. Older than 7 days starts fresh.
- **Owner handover:** "owner" hands the chat over. The bot sends one "owner will reply" note, still answers shop address, hours and phone, and "menu" brings it back.
- **Safety:**
  - only approved test contacts (up to 3) get replies;
  - self-chat testing is a separate switch;
  - only the latest 10 messages per chat are kept;
  - late replies are dropped when the customer has already sent a newer message.
- **Admin app:**
  - **Home → WhatsApp:** connect by QR, approved contacts, on/off switches.
  - **Home → Chats:** live chats, Requests, and an **offline simulator** that never sends to WhatsApp.
  - The bridge **reconnects by itself** if WhatsApp drops.

### Look
"Midnight lime" theme:
- **Stock pages:** black-to-charcoal gradient headers with neon-lime accents.
- **Orders pages:** black-to-navy gradient headers with blue accents.
- **Home:** a light layout with a pale green Stock tile and a pale blue Orders tile.

## How it fits together

```
Expo app (Android + web, one codebase)        WhatsApp (shop number)
   │  EXPO_PUBLIC_API_URL                            │
   ▼                                                 ▼
FastAPI server (/api) ◀──── private calls ──── Baileys bridge (/whatsapp-bridge, 127.0.0.1)
   ├── Neon Postgres (pooled URL for the app, direct URL for migrations)
   ├── Neon Object Storage, bucket "uploads" (private; signed links)
   ├── Isoquant (deepseek-v4.1-flash, zero data retention) — WhatsApp planner, primary
   └── Groq (gpt-oss-120b) — backup planner, translate
```

- **Database migrations** are in [api/migrations/versions](api/migrations/versions), up to `0012`:
  - 0002 stock, 0003 photos, 0005 dropdowns, 0006 orders, 0007 exports
  - 0008–0009 WhatsApp contacts and conversations
  - 0010 sizes per clothing type
  - 0011 customer requests, 0012 request quantity
- **WhatsApp code** in `api/app`:
  - `whatsapp_agent.py` connects to the bridge (locks, freshness, handover, requests).
  - `whatsapp_dialogue.py` runs the conversation.
  - `whatsapp_planner.py` makes the one AI call.
  - `whatsapp_checker.py` checks the drafted reply against the facts.
  - `whatsapp_catalogue.py` does the database search (with a per-message cache).
  - `whatsapp_rules.py` holds the instant replies, and `whatsapp_replies.py` the reply templates in three languages.
- **Language files:** [en.json](app/src/i18n/en.json) and [te.json](app/src/i18n/te.json) have the same keys.

## Running it

You need Node 22 (`nvm use`), [uv](https://docs.astral.sh/uv/) for Python 3.12, and the Neon CLI.

```bash
npm install && npm --prefix app install && npm --prefix whatsapp-bridge install
neon deploy          # writes the Neon variables to .env.local
npm run migrate      # database tables, up to 0012
```

Add these to `.env.local` (git-ignored; [.env.example](.env.example) lists every name):

```
GROQ_API_KEY=...
ISOQUANT_API_KEY=...            # WhatsApp planner (primary)
WHATSAPP_BRIDGE_SECRET=...      # any long random string
SHOP_NAME="Your Shop Name"
SHOP_ADDRESS="Your shop address"
SHOP_PHONE="+91 90000 00000"    # your shop phone
SHOP_HOURS="10 AM - 8 PM"
# optional: WHATSAPP_ENGINE=v2 (old bot), AI_REASONING_EFFORT=none (faster, slightly less accurate)
```

Then run these in three terminals:

```bash
npm run dev:api        # API on http://localhost:8000
```
```bash
npm run dev:app        # Expo; press w for the browser
```
```bash
npm run dev:whatsapp   # WhatsApp bridge; pair once from Home → WhatsApp
```

To stop, press **Ctrl+C** in each terminal. The WhatsApp login is saved in `whatsapp-bridge/.runtime/session`, so the next start needs no QR.

**Keep private:** `.env.local` (keys and database address) and `whatsapp-bridge/.runtime/` (the shop's WhatsApp login) are git-ignored and must never be uploaded.

To test the assistant on WhatsApp:
1. Turn on **Automatic replies** in Home → WhatsApp.
2. Add your number as an approved contact, or turn on **Self-chat test**.
3. Send "hi".

### Checks

```bash
npm run build                                    # web export, API compile and tests
cd api && uv run pytest -q tests/                # ~1,000 tests; database tests are off by default
RUN_DB_TESTS=1 uv run pytest -q tests/           # database tests: point DATABASE_URL at a Neon test branch first
npm --prefix whatsapp-bridge test                # bridge tests
cd api && uv run python -m scripts.benchmark_whatsapp --fixtures tests/fixtures/whatsapp_holdout.json --live-ai --output /tmp/h.json
cd api && uv run python -m scripts.sim_chat --session /tmp/s.json --catalogue shop "hi"   # chat with the bot offline
```

Database tests are **off by default**, because they write to whatever database `.env.local` points at (the live shop).

**Assistant scores** (latest, live AI):
- gold set: 137 of 147, with no invented facts;
- unseen-phrasing set: 107 of 116. One reply mentioned an item in a size the customer had not asked for; tightening the fact checker for this is the next fix.

## What is remaining

- **Deploy the API near the database (Render, US East).** Each Neon call from the laptop takes about 0.7 s. AI replies on WhatsApp take about 10–15 s now; on a nearby server they should take about 5 s.
- **Phase 9:**
  - EAS APK for the phones;
  - a shared shop key or PIN before the API is public (there is no login);
  - CORS allowlist, rate limits and backups;
  - clean-up of unattached uploads.
- **WhatsApp assistant:** tighten the fact checker so a draft cannot mention an item in another size, and answer "which brand?" directly. The four fixes from the real-catalogue tests are done: banian/vest, formal/checks styles, "show more" within the same type, and "cheapest" naming what it searched.
- **Sample data:** the 82 Flipkart products and their photos are for testing. Remove them (search the note "Sample from Flipkart") before real use.

Decided while building:
- no login;
- models are hidden (archived), not hard-deleted;
- the +/- audit log is kept;
- photos go in the Neon bucket;
- the WhatsApp assistant only states facts from the database.
