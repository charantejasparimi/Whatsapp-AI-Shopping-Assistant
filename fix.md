# Stock workflow fixes and review feedback

Reviewed on 3 December 2026 against the photo-first stock changes in commit `656294f` and `newchanges.md`.

This is a fix checklist for the implementing bot. Preserve the photo-first upload flow, optional photo colours, multiple photos per colour, optional brand/code, and English/Telugu support. Do not bring back the add-stock chooser, WhatsApp-post paste screen, or collage workflow. Orders is being developed separately; do not overwrite that work.

## Required fixes

### 1. [P1] Preserve entered quantities when photo colour groups change

**Location:** `app/src/app/stock/new.tsx`, especially `sizeKeys`, `colourList`, photo removal and photo colour assignment.

**Verified reproduction:**
1. Add one photo without a colour.
2. Expand Sizes and pieces, add size M and enter quantity 3 under No colour.
3. Select the photo and assign Green.
4. The M quantity field disappears. Saving submits `colours: []` with a Green photo, silently dropping the entered stock.

**Expected fix:** Keep colour groups with entered size/quantity data independently of which photos currently belong to them. Recolouring a photo must not implicitly discard or transfer physical stock. If stock needs moving to a new colour, offer an explicit, confirmed action. Removing the last photo must also preserve that group's quantities.

**Acceptance checks:**
- Enter quantities, then recolour the last photo: all entered stock remains visible and is saved.
- Enter quantities, then remove the last photo: stock is preserved.
- Move only some of several photos: quantities are neither duplicated nor silently redistributed.
- Verify saved totals after reloading the model in English and Telugu.

### 2. [P2] Do not delete stock history while cleaning up No colour

**Location:** `api/app/stock.py`, `set_photo_colour`, the untagged-group cleanup around lines 575–584 in the reviewed snapshot.

**Code-confirmed issue:** Cleanup deletes the old untagged colour when it has no active photos and no current nonzero quantities. A group may have held stock in the past and now be at zero. Deleting it cascades to `stock_movements` and `colour_sizes`, erasing its history and size definitions.

**Expected fix:** Do not hard-delete a colour that has movement history or size definitions. Preserve historical colour identity. Hiding an empty group from the default UI is preferable to deleting its audit records. Do not silently relabel past movements as another colour.

**Acceptance checks:**
- Create No colour with M=3, adjust it down to zero, then move its final photo to Green.
- Confirm all original movement rows and size definitions survive.
- Confirm a genuinely unused empty group can still be hidden/cleaned up safely.
- Recheck remove/restore for photos previously in No colour.

### 3. [P2] Prevent edits from being discarded while Save is pending

**Location:** `app/src/app/stock/new.tsx`, `save`, `canSave`, photo controls and details/sizes controls.

**Code-confirmed issue:** Save snapshots the request, but adding/removing/recolouring photos and editing fields remain possible while `create.isPending`. A successful response redirects to the product screen, discarding corrections made after submission.

**Expected fix:** Freeze the editable form and photo actions while submission is pending, or deliberately retain and save subsequent edits. Show a clear Saving state and handle navigation away consistently. Restore editing after a failed request without clearing the draft.

**Acceptance checks:**
- Delay the save response and attempt to change the name, quantity, photo colour and photo list.
- No edit may appear accepted and then be silently discarded.
- Double taps must not create duplicate models.
- A failed save retains the entered data and allows recovery.

### 4. [P2] Recover unsaved drafts

**Location:** `app/src/app/stock/new.tsx` and the draft/upload lifecycle.

**Browser-verified issue:** Refreshing the page before Save clears the selected photos and typed product name. The form currently uses component-local state without recovery.

**Expected fix:** Automatically preserve an unfinished product, including photos, colour assignments, details and size quantities. Offer Resume draft / Discard draft. Guard accidental navigation when unsaved work exists. Persist actual recoverable image data or server-side draft attachments; saving temporary browser blob URLs alone is insufficient.

**Acceptance checks:**
- Upload photos, assign colours, enter details/quantities, refresh and resume successfully.
- Navigate back and reopen: the draft can be resumed.
- Recover after a failed upload or failed save, retrying only what is necessary.
- A completed save clears its draft; a discarded draft does not reappear.
- Ensure abandoned-upload cleanup does not delete files belonging to an active draft.

## Business and UI improvements

These are separate product improvements, not all confirmed implementation defects. Complete the required data-preservation fixes first.

### Distinguish uncounted stock from zero stock

- Photo-only capture must remain quick and allowed.
- Display **Quantity not entered** for uncounted items rather than treating them as confirmed zero stock.
- Introduce clear Draft / Ready states, or equivalent completeness indicators.
- Only use confirmed availability for the later WhatsApp stock replies. Do not infer physical quantities from the number of photos.
- Keep the existing market-price / quote-on-request option; a missing fixed price does not itself mean zero price.

### Make size entry faster

- Provide a colour-by-size quantity grid.
- Let the owner choose common sizes once and apply the size labels across colours, then enter each colour's quantities separately.
- Never copy nonzero quantities to another colour without an explicit action.

### Simplify daily use

- Keep the primary save action visible without requiring a long scroll.
- Put less-used optional details under More details.
- Keep photo upload and colour grouping prominent.
- Prefer clear Receive stock, Sale, Return, Damage and Count correction actions with recorded reasons over relying solely on unexplained +/- adjustments.

### Printing and tailoring boundary

When the separate Orders work is ready for review, distinguish shop-supplied garments from customer-supplied garments. Printing a customer-provided T-shirt must not reduce shop stock. Shop-supplied garments need an explicit, consistent stock reservation/deduction rule. This checklist does not authorize replacing the ongoing Orders implementation.

## Verification evidence and limits

- 21 fast unit tests passed during this review.
- Targeted lint for the completed stock screens/components passed.
- The latest full app typecheck passed during this review.
- A 375×812 browser test with a fully mocked API reproduced quantity loss after recolouring and draft loss after refresh.
- The history-deletion and pending-save issues were established by code/schema inspection, not a live destructive reproduction.
- No shop records or application source files were modified during the review.
- Real-phone camera/gallery behavior still requires device testing.
- Re-run relevant API integration tests, mobile web checks, typecheck, lint and web export after fixing these issues. Include regression tests for the failure cases above; happy-path tests alone did not catch them.

## Located local WhatsApp/Baileys code — future integration reference

The owner asked to locate existing integration code. These are separate local projects; neither is currently wired into the Shop app. These notes are for the later WhatsApp phase, not a request to start a bridge or send messages while fixing stock.

### Earlier scoped-package bridge

- Folder: `/home/charantejas/Documents/Projects/amruth29sep`
- `package.json` declares `@whiskeysockets/baileys` version `6.7.5`.
- Source found at `index.js` and `messageHandler.js` in that folder.
- Important startup mismatch: `main`, `start` and `dev` point to `src/index.js`, but that file is absent in this local copy. The root `index.js` exists. Resolve which source is intended before trying to run this project.
- The inspected root source has WhatsApp session handling, incoming-message events, backend forwarding and a text send endpoint.

### Modular bridge with offline tests

- Folder: `/home/charantejas/Documents/Projects/Ultrascan/ultrascan-/amr/bridge`
- Entry point: `src/index.js`.
- `package.json` declares `baileys` version `7.0.0-rc14` (the unscoped package name in this project).
- Related modules: `src/extract.js`, `src/groups.js`, and `src/retryQueue.js`.
- Code includes QR/session handling, incoming text/image capture, group/channel selection, reconnect handling and a disk-backed forwarding retry queue.
- Inbound events are forwarded to `POST /ingest/whatsapp`. The current Shop API does not implement this endpoint.
- Direct-message capture defaults to disabled unless `ALLOW_DIRECT_MESSAGES=true`; the intended customer-chat workflow must deliberately enable and route direct messages.
- Its `POST /send-message` accepts `jid` and `text` and sends text only. Sending inventory photos/captions needs an additional supported media-send path.
- It captures the account's own messages by default for conversation history. A future auto-reply handler must not reply to its own outgoing messages or to historical replay events. Deduplicate retried incoming events by account/chat/message identity.
- Customer chat should query confirmed catalogue/stock data. Keep stock-changing admin actions separate from ordinary customer-message processing.

### Verification performed

- All 42 existing offline extraction/group-store tests passed for the modular bridge.
- JavaScript syntax checks passed for its entry point and the earlier bridge's root `index.js` and `messageHandler.js`.
- The bridges were not started, paired, or tested against a live WhatsApp account. Package declarations were inspected; installed dependency resolution and live compatibility remain unverified.
- No session credentials, bridge configuration, or source code in those projects was changed.
- The modular bridge is a reasonable candidate to evaluate for reuse because it separates message extraction, filtering and retry handling and has offline tests. This is a code-structure assessment, not a claim that the Shop bot is ready.
- Do not mix the two implementations as a drop-in upgrade: upstream documents breaking changes in version 7. See the [official Baileys repository and migration reference](https://github.com/WhiskeySockets/Baileys).
