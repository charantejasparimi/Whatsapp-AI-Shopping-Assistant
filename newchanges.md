# New changes, for testing

This file lists what changed after the README was written (commit `009f4a8`), and how to test each change. Run the app and API as in [README.md](README.md):

```bash
npm run dev:api      # API on http://localhost:8000
npm run dev:app      # Expo; press w for the browser
```

Test at phone size: Expo Go on a phone, or the browser at 375 px wide. Switch to **తెలుగు** at least once on every screen.

| Commit | What |
|---|---|
| `b07bf49` | Stock dropdowns (who for, clothing type, fabric), optional brand, and the collage split. This came from another session; most of the collage was removed again in `656294f`. |
| `656294f` | Photo-first Add stock: each photo can get a colour, or none. The chooser, WhatsApp-post paste and collage were removed. |
| `0bf6594` | Orders: tailoring and printing orders, customers, payments (advance and balance), status steps, reference photos. |
| `0c18747` | Fixes from [fix.md](fix.md): quantities kept when photos change colour, stock history kept, Save locks the form, drafts survive a refresh, faster sizes, "Quantity not entered". |
| `f38b3fa` | Phase 7: Order statistics screen (Stats tab), `/stats/orders` and `/stats/stock`, and a plain-SQL check script. |
| `2192c9c` + this commit | Phase 8: Downloads — stock list (Excel/PDF), catalogue PDF, photos ZIP, orders list (Excel/PDF). Safer test clean-up. |

---

## 1. Stock dropdowns (`b07bf49`)

**What changed**
- Stock has two tabs: **Stock items** and **Dropdowns**.
- Dropdowns is where you add, rename (English/Telugu) and hide or show these lists:
  - **Who is it for:** Men, Unisex.
  - **Clothing type:** Inners, Shirts, T-shirts, Trousers, Hoodies, Tracks, Shorts, Raincoats, Jeans, Kurtas, Jackets, Sweatshirts.
  - **Fabric:** Cotton, Polyester, Cotton blend, Linen, Denim, Viscose, Fleece, Loop knit, Hosiery, Nylon, Lycra.
- Hidden choices stay on items that already use them.
- Brand and code are optional now.
- The stock list can filter by who it's for and by clothing type.
- Database: migration `0005_stock_options`, already applied to Neon.
- API: `GET/POST /stock/options`, `PATCH /stock/options/{id}`, and `audience_id` / `category_id` on models.

**Test**
1. **Dropdowns tab:** add a clothing type "Sweaters" / "స్వెటర్లు". Rename it, hide it, then show it again.
2. **Add stock:** the new type appears in the Clothing type picker. A hidden type doesn't appear.
3. **Picking a type:** choosing a clothing type fills an empty model name, and you can still change the name.
4. **Fabric:** choose **Other** and type a one-off fabric. It is saved on the item, but it is not added to the dropdown.
5. **Filter:** on the stock list, filter by Men or Unisex and by a clothing type. Only matching items show.

## 2. Photo-first Add stock (`656294f`)

**What the owner asked for:** no "How do you want to add it?" screen, no WhatsApp-post paste, and no collage. **Add stock** opens straight on photo upload, Flipkart style: each colour has its own photos (White 3, Green 2). When there's no time, photos can be saved without a colour.

**What changed**
- **Add stock** opens the **Add model** screen. The order is:
  1. **Photos.** Tap **Add photos**. On a phone this offers camera or gallery, up to 20 at once; on the web it opens a file picker.
     - Photos show at once and upload in the background, two at a time. Each tile shows a spinner, then ✓, or "Failed. Tap to retry". **×** removes a photo.
     - Tap photos to select them. A bar shows "N photos selected · Clear · **Give colour**". Give colour opens the colour list, with **No colour** first.
     - A summary row shows counts per colour, e.g. **No colour 1 · Green 2**. Tapping a chip selects that group.
  2. **Details.** Who is it for, clothing type, brand and code (optional), model name (with **Translate**), fabric, price (empty means market price), and the low-stock alert.
  3. **Sizes and pieces.** Optional and collapsible. There is one editor per colour used in the photos, plus **Add a colour without photos**.
  4. **Save model.** It waits while photos upload ("Uploading 2 of 5 photos…") and won't save while an upload has failed. Only the model name is required.
- **Product page**
  - Colour chips show "N photos · M pcs". **No colour** comes first, with a dashed circle.
  - Open a photo, then **Change colour** moves it to another colour. When the last photo leaves **No colour**, that group disappears by itself.
  - **Add photo** works on any colour, including **No colour**.
- **Removed:** the Add stock chooser, the WhatsApp-post paste screen, the collage screen and API, and Pillow. `POST /ai/whatsapp-parse` still exists in the API for the WhatsApp bot later, but no screen uses it.
- **Fixed:** the Brand/Code and Fabric/Price rows no longer go off the right edge of a 375 px screen.

**API changes**
- A special colour key **`untagged`** means "No colour" (`రంగు ఇవ్వలేదు`, `#D8D3C7`). It is not in `GET /stock/palette`. Every colour in a model response has `untagged: true/false`, and the untagged colour is listed first.
- `POST /stock/models` takes an optional `photos: [{upload_id, thumb_upload_id, width, height, colour_key}]`, up to 60. A `colour_key` of `null` or `"untagged"` means No colour.
  - The server creates any colours it needs and attaches the photos in order, all in **one transaction**.
  - A missing upload returns 409 and saves nothing. An unknown colour returns 422.
- `POST /stock/models/{id}/photos` takes `{photos: [...]}` in the same shape, and adds photos to an existing model.
- `POST /stock/photos/{id}/colour` takes `{key}` and moves a photo to another colour of the same model, creating the colour if needed.
- The collage endpoints and `source_collage_id` are gone from responses. The database column stays, unused.

**Test**
1. Stock → **Add stock** opens **Add model** straight away, with no chooser screen.
2. **Upload:** add 3 photos. All three show ✓ within a few seconds, and the summary says **No colour 3**.
3. **Give colour:** select 2 photos → **Give colour** → Green. The summary shows **No colour 1 · Green 2**, and each tile's pill shows its colour.
4. **Save without a colour:** leave 1 photo with no colour, type a model name, and tap **Save model**. The product page opens with chips **No colour (1 photo)** and **Green (2 photos)**.
5. **Change colour:** open the No colour photo → **Change colour** → White. After it saves (reload if needed), the chips are **Green 2** and **White 1**, and **No colour** is gone.
6. **Hurry path:** add a model with 3 photos and no colours. It saves, and all 3 are under **No colour**.
7. **Sizes:** add a model with sizes for Green (L 3, XL 2). The product page shows them, and +/- works.
8. **Required name:** tap **Save model** with an empty name. "Required" shows under the name and nothing is saved.
9. **Failed upload:** go offline while photos upload. The tile shows "Failed. Tap to retry", and Save stays disabled until you retry or remove it.
10. **Removed screens:** the WhatsApp-paste and collage screens can no longer be reached, and opening `/stock/add` doesn't show the chooser.
11. **Telugu:** repeat steps 2–5 in Telugu. Every label is in Telugu, and nothing goes off the screen at 375 px.

**Automated checks run**
- Typecheck, lint and the web export pass.
- API: 21 fast tests and 4 tests against Neon pass. The Neon tests cover create with photos, rollback on a missing upload, adding photos later, and moving them between colours.
- Browser at 375×812: steps 1–5 above passed. Test data was deleted afterwards.

## 3. Orders (`0bf6594`)

**What it does:** the blue Orders side from the design. Tailoring covers shirts, pants, suits, sherwanis, blouses, kurtas, wedding dresses and alterations. Printing covers T-shirts, sports jerseys, polos and wedding shirt prints.

**Defaults chosen (change them if the owner wants):**
- **Tailoring steps:** New → Measuring → Stitching → Ready → Delivered.
- **Printing steps:** New → Design → Printing → Ready → Delivered.
- **Advance:** a list of payments, not one field. The advance is the sum of the payments, and the balance is the total minus that.

**Screens**
- **Orders list** (`/orders`)
  - Header: "N tailoring orders open".
  - Tabs: **Tailoring · n** / **Printing · n**.
  - Search by name, phone or item.
  - Each row shows the name, the item, "Due 10 Dec" (red **Overdue** when late), "₹x due" and a status pill.
  - **New order** button. "Order archived · Undo" bar after an archive.
- **New order** (`/orders/new`)
  - **Type:** a Tailoring / Printing toggle.
  - **Customer:** name, +91 phone and address. Typing 2+ letters or digits suggests earlier customers; tapping one reuses them. The same phone always reuses the same customer.
  - **Order:**
    - "What to make", with quick chips
    - colour and details
    - due date: chips for Today, 3 days, 1 week, 2 weeks, or typed as DD/MM/YYYY
    - notes
  - **Tailoring:** measurements in inches or cm. There are six default fields (Chest, Waist, Length, Shoulder, Sleeve, Neck), plus **Add measurement**.
  - **Printing:** pieces by size (S, M, L, XL, 2XL, 3XL, or a custom size) with a total.
  - **Reference photos and designs:** upload in the background, like the stock photos.
  - **Money:** Total, Advance paid now, and a live "Balance ₹x".
  - **Checks:** name and item are required, and the phone must be 10 digits starting 6–9. The advance can't be more than the total. Save waits for uploads to finish.
- **Order page** (`/orders/{id}`)
  - Customer name, then "Item · due date".
  - **5-step bar:** tap a step to set the status. Going back a step asks first.
  - Item, colour and notes, plus reference photos: add, full size, remove with Undo.
  - Measurements, or pieces by size. Customer phone and address.
  - **Total / Advance / Balance** tiles; Balance is red while money is owed.
  - **Add payment**, with a "Full balance ₹x" shortcut. Each payment shows the date and "Advance" or its note, and can be removed with Undo.
  - **Call** and **WhatsApp** buttons, shown only when there's a phone. WhatsApp opens `wa.me/91…` with a short message in the current language.
  - **Edit** opens the same form, filled in, with **Archive order** at the bottom.
- **Home:** the Orders card shows "N new" and, in bold, "N due this week" when they are above zero.

**API (new)**
- Database: migration `0006_orders`, already applied to Neon. Tables `customers`, `orders`, `order_items`, `order_payments`, `order_status_history` and `order_files`.
- `GET /customers?q=` returns up to 10 matches by name or phone.
- `GET /orders?type=tailoring|printing&q=&status=&open=true` lists orders. Overdue ones come first, then by due date.
- `GET /orders/summary` returns `{tailoring_open, printing_open, new, due_this_week, to_collect}`.
- `POST /orders` creates an order. It takes `{type, customer:{id?,name,phone?,address?}, title, due_date?, total?, colour?, notes?, measurements?, measure_unit?, items?, advance?, files?}`. All of it is saved in one transaction.
- `GET /orders/{id}` and `PATCH /orders/{id}` read and edit an order.
- `POST /orders/{id}/status {status}` must be a step of the order's type (422 otherwise). Every change is logged in the history.
- `POST /orders/{id}/payments {amount, note?}` adds a payment. `POST /orders/payments/{id}/remove` and `/restore` take it back.
- `POST /orders/{id}/files {files:[…]}` adds reference photos. `POST /orders/files/{id}/remove` and `/restore` take one back.
- `POST /orders/{id}/archive` and `/restore`.
- Money is in rupees. `paid` is the sum of payments that haven't been removed, and `balance = total − paid`.

**Test**
1. **New tailoring order:**
   - Orders → **New order**, with Tailoring selected.
   - Name "Test Ravi", phone 90000 00077, then tap the **Sherwani** chip and the **1 week** chip.
   - Chest 40, Waist 34, Total 12000, Advance 4000.
   - The form shows **Balance ₹8,000**. Tap **Save order**.
2. **Order page:**
   - It shows "Sherwani · due <date>" and step 1 **New** highlighted.
   - The measurements show Chest 40 and Waist 34.
   - The tiles show **₹12,000 / ₹4,000 / ₹8,000**, and the payments list has "₹4,000 · Advance".
3. **Status:** tap **Stitching**. It's highlighted at once. Tap **New** again; it asks before moving back.
4. **Payment:** **Add payment** → 3000 → Save. The sheet closes, and Advance shows **₹7,000** with Balance **₹5,000**. Remove that payment, and the balance goes back to ₹8,000; Undo brings it back.
5. **List:** the Orders list (Tailoring tab) shows the row with **Stitching** and "**₹5,000 due**", and the tab says **Tailoring · 1**.
6. **Printing order:** switch to Printing → New order → **T-shirt printing**. Add sizes M 10, L 12 and XL 2; the total says 24 pieces. Add a reference photo, then save. The order page shows the pieces by size and the photo, and the steps are New / Design / Printing / Ready / Delivered.
7. **Customer reuse:** start a new order and type "Test" or "90000". The earlier customer is suggested, and tapping it fills the name, phone and address.
8. **Overdue:** edit an order and set its due date to yesterday. The list shows it first, with a red **Overdue**.
9. **Due this week:** an order that is new or due within 6 days shows on Home as "N new" or "N due this week".
10. **Checks:** saving with no name or item, a 9-digit phone, or an advance above the total each shows an error and saves nothing.
11. **Call / WhatsApp:** Call opens the dialler with +91…; WhatsApp opens a chat with a prefilled message. On an order with no phone, both buttons are hidden.
12. **Archive:** Edit → **Archive order**. The list shows "Order archived · Undo", and Undo brings it back.
13. **Telugu:** repeat 1–6 in Telugu. All labels, statuses and the WhatsApp message are in Telugu, and nothing goes off the screen at 375 px.

**Automated checks run**
- Typecheck, lint and the web export pass, and the English and Telugu files have the same keys.
- API: 35 fast tests pass, and 10 order tests against Neon pass. The Neon tests cover create, customer reuse, steps, payments and balance, PATCH, list order and overdue, summary, archive, and a real photo upload.
- Browser at 375×812: steps 1–5 and the list passed. Test data was deleted afterwards.

## 4. Fixes from fix.md (`0c18747`)

These are the four required fixes from [fix.md](fix.md), plus two of its suggested improvements.

| fix.md item | What changed |
|---|---|
| **1 [P1] Quantities lost when a photo changes colour** | On Add model, sizes and pieces are kept per colour on their own and no longer depend on which photos are in a colour. Recolouring or removing photos never drops or moves pieces. A colour with pieces but no photos stays, marked "No photos". Removing a colour or size that has pieces asks first. |
| **2 [P2] History deleted with an empty No colour group** | The API only deletes a No colour group that never had sizes, stock movements or photos (removed ones included). Otherwise the group is kept and the product page hides it when it is empty, with a **Show hidden No colour** link. Movements are never moved to another colour. |
| **3 [P2] Edits thrown away while saving** | While saving, photos, details and sizes are locked and dimmed, with "Saving… please wait. Changes are paused until it finishes." A guard stops a double tap from making two models. If saving fails, everything unlocks with nothing lost. |
| **4 [P2] No draft after a refresh** | The form autosaves on the device every half second (key `stock-new-draft`): details, sizes, and photos that finished uploading. Opening Add stock again shows "Unsaved item from <time>: **Resume / Discard**". Resume shows the photos again from the bucket using `GET /uploads/preview`. Leaving the screen asks first, and the browser warns before a reload. A successful save clears the draft. Drafts expire after 7 days. |
| **Faster sizes** | "Sizes for all colours" chips (S M L XL 2XL 3XL and Other size) add a size to every colour at once, at 0 pieces. A **colour × size table** has a number box per cell and a total per colour. Quantities are never copied between colours. |
| **Uncounted vs zero** | A colour or model with no sizes shows **Quantity not entered** (పరిమాణం ఇవ్వలేదు) instead of "0 pcs", on the list rows, the colour chips and the size section. A size that exists at 0 still shows 0. Uncounted items are never marked Low. |

**New API:** `GET /uploads/preview?ids=1,2,3` (1–60 ids) returns `[{upload_id, url, exists}]` for uploads that are still pending (not yet attached). Unknown and attached ids are left out. Any future cleanup of pending uploads must keep the last 7 days, because drafts on phones still use them.

**Test** (these are fix.md's acceptance checks)
1. **The reproduction:** add 1 photo with no colour. In Sizes and pieces, tap **+ M** and type 3 under No colour. Select the photo → **Give colour** → Green. The table still shows **No colour · No photos · M 3**, and Green has an empty M box. Save. The product page shows **No colour 3 pcs** and **Green 1 photo · Quantity not entered**. Reload and check again, in English and in Telugu.
2. **Remove the last photo:** enter pieces for a colour, then remove its last photo. The pieces stay, marked "No photos".
3. **Move some photos:** with 3 Green photos and Green L 5, move 1 photo to Blue. Green still has L 5, and Blue has no pieces.
4. **History kept:** create a product with No colour M 3 and one photo. On the product page, tap − three times to reach 0, then move the photo to Green with **Change colour**. No colour disappears from the chips, and **Show hidden No colour** brings it back with M 0. The API tests check that the stock movements survive.
5. **Saving locks the form:** fill the form and tap **Save model**. While "Saving…" shows, nothing can be edited. A double tap creates **one** model only.
6. **Failed save:** go offline and tap Save. An error shows, the form unlocks, and nothing is lost.
7. **Draft:** add photos, colours, a name and sizes, then refresh the page. Tap **Resume** and everything returns, including the photos. Try it again and tap **Discard**: the form is empty, and the banner doesn't come back.
8. **Leaving:** with unsaved work, tap the back link. It asks before leaving, and the draft can still be resumed later.
9. **Sizes for all colours:** with 2 colours, tap **+ L**. Both rows get an L box, empty, and nothing is copied.

**Checked here**
- **Browser at 375×812:**
  - Check 1 (the reproduction) passed: M 3 was kept after recolouring and saved under No colour, and Green showed "Quantity not entered".
  - Check 7 passed: after a refresh, Resume brought back the photo from the bucket, its Green colour, the name and M 3.
  - Check 5 passed: the "Saving… Changes are paused" lock showed, and a double tap created one model.
  - The draft was cleared after saving, and the test data was deleted afterwards.
- **API:** 35 fast tests pass. 5 tests against Neon pass: history kept, unused group cleaned up, remove/restore, draft preview, and moving between colours.
- **App:** typecheck and lint pass, and the English and Telugu files have the same keys.

**From fix.md, not done yet** (larger changes; the owner should decide):
- Receive stock / Sale / Return / Damage / Count correction buttons with reasons, instead of plain +/-.
- Draft / Ready states for items.
- Putting the less-used optional fields under "More details".
- In printing orders, telling shop-supplied garments apart from the customer's own, so printing a customer's T-shirt doesn't reduce shop stock.
- The WhatsApp bridge notes (Baileys projects) are kept in fix.md for the WhatsApp phase.

## 5. Order statistics, Phase 7 (`f38b3fa`)

**What it does:** the Order statistics screen from the design. Open it from the new **Stats** tab on the Orders list, next to Tailoring and Printing.

- **Month pill:** "December ▾" opens a list of the months that have orders or payments. It shows Telugu month names when the app is in Telugu.
- **Money still to collect:** "₹x · from N orders". This covers every open order (not delivered) that still owes money, from any month.
- **Order value:** the total value of orders created in the chosen month, with how many orders that was.
- **Received this month:** payments taken in the chosen month. Removed payments don't count.
- **Where are the orders?** A bar and counts for New, In work (measuring, stitching, design, printing) and Ready right now, plus Delivered during the chosen month.
- **Tailoring and printing:** value and order count of each, for orders created in the month, with bars.
- **Due soon:** open orders that are overdue or due in the next 7 days, at most 10. Each has an **Overdue** / **Today** / date pill, the customer, the item and "₹x due". Tapping a row opens the order.
- Pull down to refresh. Every order change (status, payment, archive) also refreshes the statistics.
- **Rules:** archived orders never count. Dates use shop time (Asia/Kolkata). Orders with no due date are left out of Due soon.

**API**
- `GET /stats/orders?month=YYYY-MM` (default this month; a bad value returns 422) returns `{month, months, to_collect:{amount, orders}, orders_created, order_value, received, by_status:{new, in_work, ready, delivered}, by_type:[{type, orders, value}], due_soon:[…]}`.
- `GET /stats/stock` is for a stock summary later and isn't shown on a screen yet. It returns:
  - `models`, `pieces`, `uncounted_models`, `low_models`
  - `stock_value` (pieces × price) and `unpriced_pieces`
  - `by_category`, and `low` (the 20 lowest sizes)
- Each endpoint is one SQL statement, so one round trip to the database.
- **"Done when numbers match a hand-checked SQL query":** `cd api && uv run python -m scripts.check_stats [YYYY-MM]` recalculates all 23 numbers with separate plain SQL and prints PASS or FAIL for each.

**Test**
1. **Create three orders:**
   - **A:** tailoring, total 12000, advance 4000, due in 2 days.
   - **B:** printing, total 4800, advance 1600, due 3 days ago. Edit the due date if needed.
   - **C:** tailoring, total 1500, no advance, due in 5 days. Set it to **Ready**.
2. **Open Orders → Stats.** You should see:
   - To collect **₹12,700 from 3 orders**
   - Order value **₹18,300** (3 orders)
   - Received **₹5,600**
   - New **2**, In work **0**, Ready **1**
   - Tailoring **2 orders ₹13,500**, Printing **1 order ₹4,800**
   - Due soon: B first with a red **Overdue** pill and ₹3,200 due, then A, then C
3. **Payment:** on A, add a payment of 8000. To collect drops to **₹4,700 from 2 orders**, and Received rises to ₹13,600.
4. **Delivered:** set C to **Delivered**. Ready goes to 0, **Delivered this month** to 1, and C leaves Due soon and To collect.
5. **Archive:** archive B. It disappears from every number. Restore it and it comes back.
6. **Months:** the month pill lists only months that have data. Picking an earlier month changes the month figures, but To collect and the New/In work/Ready counts don't change.
7. **Telugu:** check every label and the Overdue pill ("గడువు దాటింది"); nothing is cut off at 375 px.
8. **SQL check:** run `uv run python -m scripts.check_stats`. It should print **23/23 numbers match**.

**Checked here**
- Three sample orders matching step 1 gave exactly the numbers in step 2. I also worked them out by hand. `check_stats.py` on that data printed **23/23 numbers match**.
- The Stats tab and screen were checked at 375×812 in English and Telugu. Two bugs were fixed: the Stats tab was pushed off the screen, and the Telugu Overdue pill was cut off.
- **API tests:** 35 fast tests pass. 4 tests against Neon pass: exact month figures from backdated data, an order made at 23:30 IST counting in the right month, removed payments and archived orders excluded, stock figures, and bad months returning 422.
- Typecheck, lint and the web export pass. The sample orders were deleted afterwards.

## 6. Downloads, Phase 8 (`2192c9c` and this commit)

**What it does:** the Download screen from the design. Open it with the **download icon** in the orange Stock header or the blue Orders header. Files are made in the app's current language, English or Telugu.

| Card | Buttons | File |
|---|---|---|
| **Stock list** | Excel / PDF | Every model × colour × size with quantities. Excel adds a Summary sheet per clothing type. Low sizes are highlighted, and "Quantity not entered" shows where no sizes exist. |
| **Catalogue with photos** | PDF / Share, plus "Catalogue of one model only" | A cover page, then one page per model: name (and the other-language name), brand/code/fabric, a price badge or "market price", and for each colour its sizes in stock plus 2-column photos. Made to send to customers on WhatsApp. |
| **All photos** | ZIP / One model only | Folders `Brand/Model (code)/Colour/photo-1.jpg`, full-size photos. |
| **Orders list** | Excel / PDF, with an Open orders / All orders toggle | Customer, phone, item, type, stage, due date (red when overdue), total, paid, balance, with totals. |

- Each button shows **Making file…**, then **Ready · 30 KB** with **Open** (or **Share**). On a failure it shows "Could not make the file." with **Try again**.
- On a phone, Open and Share download the file and open the share sheet, so you can send it on WhatsApp. On the web it downloads in the browser.
- **Recent downloads** lists the last 10. Their links last 1 hour.
- **Shop name:** set `SHOP_NAME` in `.env.local` to print the shop name on the PDF headers and the catalogue cover. Today the cover shows only "Catalogue" and the date.

**API**
- `POST /exports {kind, lang, model_id?, orders?}` returns 202 `{id, status: "queued"}`. `kind` is one of `stock_xlsx`, `stock_pdf`, `catalogue_pdf`, `photos_zip`, `orders_xlsx`, `orders_pdf`.
- `GET /exports/{id}` returns `{status: queued|running|done|failed, filename, bytes, url}`. `url` is a signed download link, valid for 1 hour.
- `GET /exports?limit=10` lists recent exports.
- Database: migration `0007_exports`, already applied to Neon.
- **PDFs** are made with WeasyPrint, using the Noto Sans Telugu and Inter fonts bundled in `api/app/fonts`. **Excel** files use openpyxl.
- **Deploying:** on the server, WeasyPrint needs `libpango-1.0-0`, `libpangoft2-1.0-0`, `libharfbuzz-subset0` and `fontconfig`.
- **Bucket errors:** the Neon bucket sometimes returns a short-lived 500, so the export jobs retry reads and writes. A photo whose file is missing is skipped: in the ZIP it is left out, and in the catalogue it shows "photos coming soon".

**Test**
1. Stock → **download icon** opens the Download screen. Switch to **తెలుగు**.
2. Tap **Excel** and **PDF** on Stock list, **PDF** on Catalogue, **ZIP** on All photos, and **Excel** and **PDF** on Orders list. Each shows "Making file…", then Ready with a size.
3. Open each file:
   - **Excel files:** the headers are in Telugu, the sizes and pieces match the stock screen, and the orders' balance equals total minus paid.
   - **Stock and orders PDFs:** the Telugu letters are joined correctly (no broken vowel signs), and there are page numbers.
   - **Catalogue PDF:** one page per model, with each colour's photos under its colour and "photos coming soon" where a colour has none.
   - **ZIP:** a folder per brand, model and colour.
4. **One model only:** use it on All photos and on Catalogue. Only that model is in the file.
5. **All orders:** switch to All orders and make the Excel. Delivered orders are included.
6. **On a phone (Expo Go):** Share on the catalogue opens the share sheet, and WhatsApp can send the PDF.
7. **Failure:** with the API stopped, a download fails with "Could not make the file." and Try again works once the API is back.

**Checked here**
- In the browser at 375×812 in Telugu, all six buttons made their files.
- I downloaded and opened each one:
  - **Stock Excel:** Telugu headers, plus a Summary sheet.
  - **Orders Excel:** the test order with total 12000, paid 4000, balance 8000.
  - **Stock PDF and orders PDF:** 1 page each.
  - **Catalogue PDF:** 4 pages.
  - **Photos ZIP:** brand/model/colour folders.
- Each download has the right file name, set by the download link's `Content-Disposition`.
- Telugu PDF pages were rendered to images and checked by eye: words like స్టాక్ జాబితా and నారో ఫిట్ జాగర్స్ are shaped correctly.
- **Tests:** 16 PDF tests pass in English and Telugu. The exports tests against Neon cover all six kinds, one-model-only, bad input, and a failed job.

**Fixed while testing**
- **Test clean-up deleted other people's photos.** The orders and exports tests deleted *every* upload created while they ran, so running them while someone added stock could delete real photos. They now delete only the uploads and exports they created themselves (`tests/conftest.py`, `track_owned`).
- **Running the database tests:** don't run them against the live shop database while the owner is using the app. A Neon test branch is safer.
- **Error message:** the Download screen shows "Could not make the file." instead of the server's technical error.

## Known limits

- **Speed from this laptop:** each database call to Neon takes about 0.7 s, so Save model and Change colour take 15–20 s here. The screen updates when the server answers; reload if you are unsure. On a server in US East (Ohio), next to Neon, this should be about a second.
- **Not tried on a real phone yet:** the camera, gallery and the phone's own photo compression have only been tested in Expo web.
- **No login:** anyone with the API address can change data. Add a shop key or PIN before deploying.
- **The APK and deploying to Render** (Phase 9) are not done yet. `GET /stats/stock` has no screen yet.
- **Payment sheet closes slowly in the browser:** after saving a payment, the sheet's closing animation can take a moment on the web. Check that it closes on a phone.

## WhatsApp approved test contacts

- Added a database-backed contact manager under Home → WhatsApp with optional names, phone validation/normalization, editing, enable/disable and confirmed removal.
- Up to three contacts can be enabled. Duplicate normalized numbers are rejected; disabled entries do not consume a slot. No numbers are prefilled.
- Applied migration `0008_whatsapp_contacts`; existing stock/photo/size/order counts were checked before and after and remained unchanged.
- Added English and Telugu labels. The existing owner-access guard protects the API, and contact responses are private with no caching.
- Automatic replies remain unimplemented/off. Saving contacts does not send a WhatsApp message or start the assistant.
- Validation: 29 pairing/contact rule tests and 2 isolated PostgreSQL integration tests passed; TypeScript, Expo lint and web export passed; mobile browser CRUD checks passed.

## 7. Stock screen tidy-up (uncommitted)

- **Brand filter is now a dropdown** (Stock list). It opens the same searchable sheet as "Clothing type". The first row, "All brands", clears the filter. The "Low stock" chip sits next to it. Both filter sheets now say "All brands" / "All clothing types" instead of "Not set".
- **Item page: the size box is hidden** until you tap "+ Add size". Type the size and tap Add size; the box closes after the size is added. The × closes it without adding.
- Test: Stock → Brand → pick Puma → only Puma items show; pick "All brands" → all items show. Open an item → only the sizes and a "+ Add size" button show; tap it → box appears; add "L" → it shows as a new tile.

## WhatsApp messaging and self-chat test mode

- Added separate owner controls for automatic replies and self-chat testing, both off by default; migration `0009_whatsapp_agent` stores settings and bounded conversations.
- Only enabled approved direct contacts reach the message handler. Groups, status, unknown contacts and unresolved identities are excluded. Self-chat requires its explicit test switch.
- Shows and retains only the latest ten message records per test chat; no full-history import is requested. Supplied history/append records never trigger replies.
- Added greeting and assistant/owner choice, text clothing search using current quantities/prices, optional existing product photos, printing/custom enquiry prompts, owner handover/resume and ten-minute inactivity expiry.
- Added duplicate suppression, persisted pre-send bot IDs to prevent self-chat loops, cancellation checks and a fresh send permit before each text/image. No arbitrary-recipient send API exists.
- Incoming image/voice analysis and reservations/checkout remain outside this text-test slice. Sent status is not recipient-read confirmation.
- Validation: 23 bridge tests, 33 focused API/rule tests, isolated PostgreSQL conversation-flow test, current-database catalogue read, live AI filter extraction, mobile mocked controls/history checks, TypeScript/lint and web export passed. No real WhatsApp messages were sent by tests.

- Local deployment verified: migration applied without changing existing stock/photo/size/order counts; updated bridge reconnected using saved credentials, messaging_ready=true. Live mobile controls loaded with both switches off. No real messages sent.

## 8. WhatsApp assistant v2 (branch `whatsapp-v2`, not live yet)

Built from the handoff in `docs/whatsapp-agent/conversation-quality/README.md` §11 and the plan in `docs/whatsapp-agent/v2-implementation-plan.md`. Nothing is live until the branch is merged; the live API and the WhatsApp bridge were not touched or restarted, and no WhatsApp messages were sent.

**How a chat goes now**
1. The first message gets a welcome and a language question: తెలుగు, English or Tenglish. Normal words work ("Tenglish lo cheppu", "English"); digits 1/2/3 also work, but only at this step.
2. Then: Shopping assistant or Shop owner. Here "2" means owner. If the customer types what they want instead, the bot keeps it and asks once more; a second shopping message starts the assistant.
3. The first shopping message is remembered through these steps and answered as soon as the assistant starts.
4. In the assistant: search, refine ("any brand", "any size", "cheaper?", "budget 200"), pick ("second one", "rendo di"), details ("fabric?", "price?"), reply-to-a-product-photo, printing/tailoring enquiry, and owner handover at any time.
5. Gibberish gets "I didn't understand…" and keeps the earlier filters. No match explains which requirement blocks it ("Is Adidas required, or can I show other brands within ₹200?").
6. Photos, voice notes, videos and PDFs get a short "please type it" reply. Analysing them is version 2.

**Safety rules (tested)**
- The AI only reads the message; every reply is written by the server from current stock. Prices, fabric and sizes come only from the database; missing facts are said to be "not recorded", never guessed.
- Out-of-stock, uncounted and archived items are never offered. Unknown price never matches a budget.
- A forwarded message's price claim is never used. Replies to unknown messages never pick another chat's product.

**AI providers**
- Groq first. The free Groq plan allows about 8,000 tokens a minute (about 4 AI calls). When Groq is busy or fails, the **Isoquant backup** (`ISOQUANT_API_KEY`, model `deepseek-v4.1-flash-1017-fast`, zero data retention requested) answers at once. If both fail, it waits up to 12 s for Groq, then sends a short "please try again" message.
- About a third of messages are handled by rules (language, choices, "second one", "any size", "cheaper?", owner) and need no AI.

**Admin app: new Chats tab** (Home → Chats)
- Live chats: approved test contacts, the last 10 messages, chat state (language/choice/assistant/owner/expired), Resume for owner-handled chats. Read-only; viewing sends nothing.
- Offline simulator: chat as a pretend customer against the sample catalogue or your real stock (read-only). Clearly labelled; nothing is sent to WhatsApp. Enter sends (Shift+Enter for a new line); tap a bot message to reply to it.
- Needs details: products the assistant can't describe well (missing clothing type, for whom, sizes, price, photo, fabric), each linking to its edit screen.

**Test steps (worktree test servers: API :8001, app :8082)**
1. Open Chats → Offline simulator → Sample catalogue. Send: `Hi need blue hoodie XL` → `English` → `1`. Expect the Adidas Cotton Hoodie ₹799, Blue XL.
2. Send `fabric?` → "recorded as Cotton… fit details aren't recorded". Send `asdkjh` → "I didn't understand". Send `owner please` → handover; later messages get no reply.
3. Reset. Send `Hi` → `Tenglish` → `1` → `shirt under 300` → `cheaper?` → `any colour is fine`.
4. Live chats: open a contact; messages and state show; nothing is sent.
5. Needs details lists products missing a clothing type, etc.

**Checks**: API tests, bridge tests, app typecheck and lint pass. Offline benchmark (98 scripted turns): v2 98/98, v1 28/98, 0 hard failures. Live-AI numbers are in `docs/whatsapp-agent/benchmarks/v2-live-c2.md`.

**To go live** (owner's decision): merge `whatsapp-v2` into main (the running API reloads at once), and restart the WhatsApp bridge so it sends reply/quote/forward details. No database migration is needed.
