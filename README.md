# Shop Admin

A phone app for two brothers who run a clothing and tailoring shop. It replaces the stock notebook and the daily WhatsApp posting. Stock and Orders are two separate sides, and every screen works in English or Telugu.

- **Plan:** [Shop Admin App: Understanding and Build Plan](https://claude.ai/artifact/DHvwvztMk7veXEYx1tTreg)
- **Screens:** [Tailor Shop Admin design canvas](https://claude.ai/artifact/Wi5JfkAoQgrDdxdFnQWeSj)
- **WhatsApp assistant plan:** [Approved behaviour and implementation phases](docs/whatsapp-agent/README.md) — test-contact restrictions, bot/owner handover, product recommendations, photos and the existing Baileys bridge.
- **WhatsApp QR connection:** [Pairing setup and controls](whatsapp-bridge/README.md) — Home → WhatsApp; run `npm run dev:whatsapp` alongside the API and app. Automatic replies are disabled.

**Status (3 Dec 2026):** phases 0–5 are implemented, including collage splitting. Orders, statistics, downloads and the APK are still to build. Nothing is deployed yet; it all runs on the laptop against the Neon project `purple-pine-23595123`.

## What is built

| Phase | What works | Commit |
|---|---|---|
| 0. Setup | `/app` (Expo) and `/api` (FastAPI) in one repo, linked to Neon. `/health` reads the database, and the Phase 0 screen showed "API ok" from it. | `497cc46`, `a1bd4d4` |
| 1. Shell and language | The Home screen from the design (orange Stock card, blue Orders card) and an English/Telugu switch on every screen. The chosen language is remembered after a restart. **No login**, at the owner's request. | `0027137` |
| 2. Stock | Brands, models, colours (from a fixed list of 27) and sizes with quantities. The +/- buttons update instantly and never go below zero. Every change is logged. Search, brand filter, low-stock filter, and archive with Undo. | `b34eb13` |
| 3. Photos | Photos for each colour from the camera or gallery. The phone shrinks each one (1600 px, normally under 400 KB) and makes a 400 px thumbnail, then uploads both straight to the private Neon bucket. Remove with Undo. | `6f5762f` |
| 4. AI help | Paste a WhatsApp post and Groq fills the Add model form. Filled fields show a yellow "check this", and anything not actually in the post is dropped. A translate button on the model name works English↔Telugu. All 10 sample posts parse correctly. | `9706ec9` |
| 5. Collage split | AI crop suggestions, drag/resize and manual boxes, colour assignment, server-side crops and thumbnails, retained originals. English and Telugu. | Working tree |

### Stock dropdowns

Stock now has **Stock items** and **Dropdowns** tabs. Use Dropdowns to add or rename audiences, clothing types and fabrics in English/Telugu, or hide/show a choice. Hidden choices remain attached to existing items. Clothing types can be shared by all audiences or scoped to one when created.

New stock starts with quick **Men / Unisex** choices, a searchable clothing-type selector, and a searchable fabric selector. Selecting a clothing type fills blank product names; you can change them. Add a new type or fabric directly from the selection sheet, or choose fabric **Other** and enter a one-off name. Brand and code are optional. The stock list supports audience and clothing-type filters.

Migration `0005_stock_options` adds the option table and nullable audience/category fields, makes brand optional and seeds Men/Unisex, 12 common clothing types (including inners, shirts, T-shirts, trousers, hoodies, tracks, shorts and raincoats) and 11 common fabrics. Existing stock stays unclassified until you edit it; quantities and photos are preserved. Fabric names on saved items remain as entered when a dropdown label is renamed.

### Collage split

Choose **Add stock → One photo, many colours**, enter the model details and save, then choose a collage. You can also open **One photo, many colours** from an existing model.

Groq vision suggests up to 16 crop boxes and palette colours. Select a numbered box, drag it to move it, drag its orange corner to resize it, or use the fine adjustment buttons. Add/remove boxes and change their colours before saving. If AI is unavailable, add boxes manually. When you save, the server uses Pillow to crop the image and attaches each photo and thumbnail to its colour. Missing colours are created with no sizes or quantities; add those on the model screen. Existing quantities are unchanged.

The uploaded source (compressed on the phone, like other photos) is retained. Open a cropped photo and tap **View original collage** to see it. The existing `photos.source_collage_id` stores the source Upload ID, so this phase needs no migration. Reusing an already consumed upload is rejected to prevent duplicate crops.

### Checks that passed

These were run in Expo web at phone size, not on a real phone.

- **Phase 0:** each Neon service was proven end to end:
  - Postgres: `/health`.
  - Object storage: a file was written, read back and deleted.
  - Realtime: a live query picked up a new row.
  - Groq: a reply came back.
- **Phase 2:** a model with 3 colours was added, +/- was tapped, and the quantities were the same after a reload.
- **Phase 3:** a 1.9 MB 4000×3000 photo landed in the bucket as 194 KB at 1600×1200, plus a 21 KB thumbnail.
- **Phase 4:** a pasted post filled brand, code, name, fabric, market price, 6 colours and sizes M–2XL. The Telugu name was translated, and the post text was saved with the model.
- **Phase 5:** a four-panel synthetic collage was cropped and read back from Neon storage, with correct colour assignment, retained source and unchanged quantities. Groq returned four correct boxes/colours on a synthetic shirt collage. At a 390 px browser width, upload, suggestions, dragging/resizing, add/remove, colour assignment, save navigation and English/Telugu switching passed (API responses mocked for this UI check).
- **Dropdown update checks:** 29 fast unit tests, 4 dropdown API integration tests and 3 stock regression checks passed against a temporary Neon branch. Phone-size browser checks covered add/edit forms and dropdown management, plus a real save/reload/filter flow against the running API. The browser test item was removed afterwards. Web export, typecheck and lint passed.
- **Earlier phase checks:** 11 stock/photo/collage API tests passed against Neon.

## How it fits together

```
Expo app (Android APK + web, one codebase)
   │  only setting: EXPO_PUBLIC_API_URL
   ▼
FastAPI server (/api) ── holds every secret
   ├── Neon Postgres (pooled URL for the app, direct URL for migrations)
   ├── Neon Object Storage, bucket "uploads" (private; photos go up and down with signed links)
   └── Groq (gpt-oss-120b for text, qwen3.8-27b for images, whisper-large-v3 for voice)
```

- **Database:** schema changes are Alembic migrations in [api/migrations/versions](api/migrations/versions):
  - 0001 is an empty baseline.
  - 0002 adds the stock tables.
  - 0003 adds photos and uploads.
  - 0004 keeps the pasted WhatsApp post on the model.
  - 0005 adds editable stock dropdowns and optional brands.
- **Neon services:** [neon.ts](neon.ts) declares Postgres, the `uploads` bucket and Realtime. The AI Gateway is off, because the account has no AI credits.
- **Language:** all app text lives in two files, [en.json](app/src/i18n/en.json) and [te.json](app/src/i18n/te.json), which have the same keys.

### API

| Route | Purpose |
|---|---|
| `GET /health` | Reads the database. The app calls it on launch. |
| `GET /stock/models?q=&brand_id=&low=` | Stock list with search and filters |
| `GET/POST /stock/options`, `PATCH /stock/options/{id}` | List, add, rename, hide/show and order stock dropdown choices |
| `POST /stock/models`, `GET/PATCH /stock/models/{id}` | Add, read and edit a model |
| `POST /stock/models/{id}/archive` and `/restore` | Hide a model, or bring it back (no hard delete) |
| `POST /stock/models/{id}/colours`, `POST /stock/colours/{id}/sizes` | Add a colour or a size |
| `POST /stock/adjust` | The +/- buttons. Atomic, never below zero, and logged in `stock_movements`. |
| `GET /stock/summary`, `/stock/brands`, `/stock/palette` | Counts for Home, the brand chips, and the fixed colour list |
| `POST /uploads/photo` | Signed upload links for a photo and its thumbnail. Each link accepts only that exact size. |
| `POST /stock/colours/{id}/photos` | Attach uploaded photos after checking they arrived |
| `POST /stock/photos/{id}/remove` and `/restore` | Hide a photo, or bring it back |
| `POST /collages/suggest` | Groq vision suggests normalized crop boxes and palette colours for a pending upload |
| `POST /collages/models/{id}/split` | Validates boxes, creates crops and thumbnails, attaches them and retains the uploaded source |
| `GET /collages/sources/{upload_id}` | Signed link to the original of an attached collage crop |
| `POST /ai/whatsapp-parse`, `POST /ai/translate` | AI helpers, limited to 20 calls a minute per client |
| `POST /checks/storage`, `POST /checks/ai` | Service checks. These are turned off when `APP_ENV=production`. |

## Running it

You need Node 22 (`nvm use`), [uv](https://docs.astral.sh/uv/) for Python 3.12, and the Neon CLI (`npm i -g neon`).

```bash
npm install && npm --prefix app install
neon deploy          # applies neon.ts and writes the Neon variables to .env.local
npm run migrate      # database tables
```

Add the variables that Neon doesn't manage to `.env.local` by hand. That file is git-ignored; [.env.example](.env.example) lists every name.

```
GROQ_API_KEY=...
```

Then, in two terminals:

```bash
npm run dev:api      # API on http://localhost:8000
```

```bash
npm run dev:app      # Expo. Press w for the browser, or scan the QR code with Expo Go
```

To use Expo Go on a phone, the app can't reach `localhost`. Put your laptop's network address in `app/.env`:

```
EXPO_PUBLIC_API_URL=http://192.168.x.x:8000
```

### Checks

```bash
npm run build                               # web export plus API compile and tests
npm run verify                              # with the API running: Postgres, storage and Groq PASS/FAIL
cd api && uv run python -m scripts.eval_parse   # scores the WhatsApp parser on the sample posts
```

The database tests in `api/tests` run against the Neon database in `.env.local` and delete everything they create. Without that file they are skipped.

## What is remaining

### Build phases left

| Phase | Work | Done when |
|---|---|---|
| 6. Orders | Customers, tailoring and printing orders, payments (advance and balance), 5 status steps with history, reference photos and files, measurements. Screens: orders list, order detail, new order. | Five statuses and payments work, and the balance is correct |
| 7. Order statistics | `/stats/orders` and `/stats/stock` for the Order statistics screen and the Orders chips on Home | The numbers match a hand-checked SQL query |
| 8. Downloads | Stock list (Excel), catalogue with photos (PDF), photo ZIP and orders list, using WeasyPrint with Noto Sans Telugu | All exports open on phone and web, with Telugu shown correctly |
| 9. APK and hardening | EAS `preview` APK, deploy the API to Render, CORS allowlist, rate limits, backups, cleaning up unattached uploads | The APK passes a smoke test against Render |

### Open items from the work so far

- **Deploy the API to Render, in US East (Ohio), next to Neon.** From this laptop each database call takes about 0.7 s, so saving a model takes about 15 s and attaching a photo about 20 s. Next to Neon these should be close to instant.
- **Protect the API before it goes public.** With no login, anyone who has the API address can read and change stock. Add at least a shared shop key or PIN before deploying.
- **Test on a real phone in Expo Go:** camera, gallery, the phone's own photo compression, and Telugu fonts. So far everything has been tested in Expo web only.
- **Try real WhatsApp posts.** The parser was checked on 10 posts written to match the plan's examples. Add 10 or more real posts from the group to [whatsapp_posts.json](api/tests/fixtures/whatsapp_posts.json) and run `eval_parse`.
- **Rotate the Groq API key.** It was pasted in a chat; replace it in `.env.local` (and later on Render).
- **Realtime is enabled but unused.** It could keep both brothers' phones in sync. The app would use Neon's TypeScript library, and the API would need a small endpoint that signs each live query.
- **Call `/health` on launch.** Since Phase 1 replaced the Phase 0 screen, the app no longer calls it. The plan wants a "waking the server" message while the free Render server starts. Today that message only shows on the stock list while it loads.
- **Smaller gaps:**
  - Kids' age sizes ("2-3 yrs") are dropped by the parser.
  - Colours outside the fixed list are dropped.
  - Voice input (Whisper, Telugu) is not built.
  - In the design, the Share on WhatsApp and Download buttons on the model screen are still to come (Phase 8).

### Decisions still to confirm (from the plan)

- Printing status steps: the same as tailoring, or New, Design, Printing, Ready, Delivered?
- Advance: a table of payments (recommended), or a single field?
- Where does voice input go first: order notes, or the Add stock form?

Already decided while building:
- No login.
- Sizes are free text with quick buttons.
- The +/- audit log is kept.
- Models are archived, not deleted.
- AI runs on Groq directly.
- Photos go in the Neon bucket, not R2 or S3.

Conversation quality and offline testing: [WhatsApp review and proposed solution](docs/whatsapp-agent/conversation-quality/README.md).
