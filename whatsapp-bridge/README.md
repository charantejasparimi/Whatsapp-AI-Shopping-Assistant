# Shop WhatsApp pairing service

This is the implemented **QR pairing slice**, separate from the future shopping assistant. It uses the official WhiskeySockets `baileys` package, pinned to `7.0.1`, with locally rendered QR images.

The bridge now has a gated message listener for approved test chats, including optional self-chat testing. Automatic replies require the explicit owner switch. There is no arbitrary-recipient send endpoint. See the messaging test section below.

## Run locally

Use the project's Node version (`nvm use`, currently Node 22). Install the isolated bridge dependencies:

```bash
npm --prefix whatsapp-bridge ci --omit=optional
```

Set the server-only variables in the root ignored `.env.local`:

```dotenv
WHATSAPP_BRIDGE_URL=http://127.0.0.1:3002
WHATSAPP_BRIDGE_SECRET=<a-long-random-private-value>
```

The development laptop was configured with a generated bridge secret during implementation. It is not committed or included in browser JavaScript. Keep its existing value; do not copy a session from the reference projects.

Run the API and app as usual, and keep this third process running:

```bash
npm run dev:whatsapp
```

The launcher reads server settings and passes the bridge secret through the process environment, not command-line arguments. It starts the local service in **Not connected** state; merely opening the page or checking status does not start WhatsApp pairing.

Open **Home → WhatsApp → Connect WhatsApp**. On your phone, open **WhatsApp → Linked devices → Link a device** and scan the QR displayed in the app. A QR is generated only after that explicit connect action. Its validity is limited, and expired codes are removed from the UI. Request a fresh one when needed.

After connection the page shows Connected and the linked number when available. Temporary connection loss uses bounded saved-session reconnection without asking for a new scan. To unlink the account, remove Shop Admin from WhatsApp's Linked devices on the phone; this first slice has no app-side logout/reset action.

## Approved test contacts

Open **Home → WhatsApp → Approved test contacts**. Add an optional name and phone number; Indian mobiles accept ten digits, while other numbers need a country code. Numbers are normalized and duplicates rejected. Edit, enable, disable or remove contacts here. At most three contacts can be enabled; disabled entries do not use a slot.

Run `npm run migrate` to apply `0008_whatsapp_contacts`. The list is stored in PostgreSQL and uses the same owner access guard as pairing. No contacts are prefilled. Adding or enabling a number does not send any message or activate replies. The future agent must enforce this list before processing incoming customer messages; the current bridge still has no incoming-message handler.

Owner API routes: `GET/POST /whatsapp/contacts`, `PATCH/DELETE /whatsapp/contacts/{id}`. Contact responses are private and not cached. The server serializes changes to enforce the three-enabled-contact limit across simultaneous requests.

## Access boundary

- The bridge listens on loopback by default and requires its bearer secret for both status and connect.
- The frontend talks to FastAPI, not directly to the bridge. QR responses use `Cache-Control: no-store, private`; raw QR strings and session credentials are not logged.
- FastAPI allows local loopback access in development when no owner key is configured, with an origin check against `CORS_ORIGINS`.
- For phone/LAN access, remote access, or production, configure a separate `WHATSAPP_ADMIN_KEY` in the API environment. The pairing screen accepts it in memory and sends it as a header. It is not stored in a URL, browser local storage or global persisted query cache. If an owner key is configured, local access requires it too.
- Production access fails closed without a valid owner key. The rest of the app's development authentication model still needs its separate deployment hardening.

## Session lifecycle

Own session files are kept in the ignored `whatsapp-bridge/.runtime/session` directory. A marker prevents reusing another project's unmarked credentials directory. An invalid Shop session is archived inside the runtime area only when the owner explicitly connects again after logout.

The filesystem auth helper is appropriate for this local prototype. A production deployment needs durable protected storage and a review of the pinned library's auth-state requirements. Keep exactly one running bridge for the configured local account. Restarting the service leaves it disconnected until Connect is pressed, even if a saved session exists.

## API

FastAPI owner routes:

- `GET /whatsapp/status`: read connection state, with no connect side effect.
- `POST /whatsapp/connect`: begin pairing or reuse a valid existing connection.

Private bridge routes are `GET /status` and `POST /connect`. There is deliberately no message sending route.

States: disconnected, connecting, qr, connected, reconnecting, logged_out, error. The API adds unavailable when the service is stopped or unconfigured. The browser polls while the screen is focused and foregrounded, hides expired codes locally, and stops polling after leaving.

## Checks

```bash
npm --prefix whatsapp-bridge test
cd api
uv run pytest -q tests/test_whatsapp_pairing.py
```

The automated tests use fake sockets and a fake clock; they do not pair or send messages. Mobile-size browser checks covered QR visibility, expiry/refresh, connected state, reconnecting state, Telugu, owner-key entry and stopping polls on navigation. A real WhatsApp handshake returned a QR during implementation. A successful paired-account connection and real-phone scanning still require the owner's scan.

See [the full assistant plan](../docs/whatsapp-agent/README.md) for allowlisted customer chats, menus, product recommendations and human handover. Those features are not enabled by this service.

## Messaging and self-chat testing

Apply migrations through `0009_whatsapp_agent`, then run the API and updated bridge. In Home → WhatsApp, enable Self-chat test mode to collect your approved self-chat messages. Automatic replies are a separate switch, off by default. To test responses, enable replies, send a fresh Hi in WhatsApp Message yourself, then choose 1 for the shopping assistant or 2 for the owner. Owner-handled chats stay silent until Resume assistant is pressed. Ten minutes without customer activity expires assistant sessions.

The history panel shows at most ten actual messages per approved chat. Existing pre-link history is not guaranteed; no full-history import is requested. New messages and supplied append/history records are captured, but history never triggers replies. Text product enquiries are supported; incoming photos and voice notes receive a truthful text-only fallback. Existing product photos can accompany catalogue replies.

The bridge uses bearer-authenticated private config/event/permit/delivery API calls and pre-generated persisted send IDs to prevent self-chat loops. Unknown recipients, groups, status and unresolved identities are ignored. Stop automation with the app switch; an already submitted WhatsApp send cannot be recalled. A sent label means the local send succeeded, not that a customer has read it.

Tests: `npm --prefix whatsapp-bridge test`; backend session tests require an isolated migrated branch and `RUN_WHATSAPP_AGENT_DB_TESTS=1`. No test calls the real WhatsApp send function.
