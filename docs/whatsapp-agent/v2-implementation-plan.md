# Implementation plan: WhatsApp assistant handoff steps 2–8 (text only, V1)

## 0. Read this first: live-safety findings (these change how you work)

1. **The API is running live with `--reload`.** PID 21991 is `uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload`, started 17:44 from `/home/charantejas/Documents/shop/api`, and the live bridge (PID 109052) posts to it. Any edit to `api/app/*.py` in the main tree goes straight to live customers, half-finished or not. A syntax error would take down the API the bridge depends on. The Expo web server on port 8081 also hot-reloads.
   - **Do all work in a git worktree.** For example: `git -C /home/charantejas/Documents/shop worktree add ../shop-wa-v2 -b whatsapp-v2`. The tree is clean on `main` at `15f863d`.
   - In the worktree, `uv run` creates its own `api/.venv`. With no `.env.local`, `tests/conftest.py` falls back to a harmless `DATABASE_URL`, so DB tests skip themselves.
   - For `--live-ai` runs only, load the env in the same shell without printing it: `set -a; . /home/charantejas/Documents/shop/.env.local; set +a`.
   - Merging back into the main tree **is** the deploy, because reload is immediate. That is the owner's decision.
2. **The running bridge is older than its source.** The bridge started at 23:36:40. `whatsapp-bridge/src/messaging.js` was last modified at 23:48:55. So the live process may not send `reply_to_id`, `quoted_text`, `is_forwarded` or delivery `references`.
   - The backend must treat all of these as optional and keep working without them.
   - **No bridge source change is needed.** `messageContext()`, top-level `product_id`/`colour_key`, per-image `product_id`/`colour_key` and `references` in delivery are already in the source and tested.
   - Quote resolution switches on whenever the owner restarts the bridge. Do not restart it.
3. **No DB migration is needed.**
   - `whatsapp_conversations.state` is `String(20)` with no CHECK constraint, so the new value `"language"` fits.
   - `context` (JSONB) holds all new structured state.
   - `messages` (JSONB) entries can take extra keys.
   - Do not touch `api/migrations/`.

## 1. Chunks, files and order

| Wave | Chunk | Files (disjoint) | Depends on |
|---|---|---|---|
| 0 (main agent, sequential) | **Z: baseline and contracts** | `api/scripts/baselines/whatsapp_agent_v1.py` (byte copy of the current `api/app/whatsapp_agent.py`), `api/scripts/baselines/__init__.py`, **`api/app/whatsapp_types.py`** (new) | – |
| 1 (4 in parallel) | **A: catalogue tools** | `api/app/whatsapp_catalogue.py`, `api/tests/test_whatsapp_catalogue.py` | Z |
| 1 | **B: reply templates** | `api/app/whatsapp_replies.py`, `api/tests/test_whatsapp_replies.py` | Z |
| 1 | **R: deterministic rules** | `api/app/whatsapp_rules.py`, `api/tests/test_whatsapp_rules.py` | Z |
| 1 | **I: Groq interpreter** | `api/app/whatsapp_interpreter.py`, `api/tests/test_whatsapp_interpreter.py` | Z |
| 2 (3 in parallel) | **C: dialogue coordinator** | `api/app/whatsapp_dialogue.py`, `api/tests/test_whatsapp_dialogue.py` | A, B, R, I |
| 2 | **E: benchmark and corpus** | `api/scripts/benchmark_whatsapp.py`, `api/tests/fixtures/whatsapp_conversations.json`, `api/tests/test_whatsapp_benchmark_offline.py` | Z contract (finish after C) |
| 2 | **F: Chats UI** | `app/src/app/chats.tsx`, `app/src/components/chats/*.tsx`, `app/src/components/catalogue-readiness.tsx`, `app/src/lib/whatsapp-chats.ts`, `app/src/lib/owner-key.ts`, `app/src/components/whatsapp-agent.tsx`, `app/src/app/whatsapp.tsx`, `app/src/app/index.tsx`, `app/src/i18n/en.json`, `app/src/i18n/te.json` | API contract in §6 |
| 3 | **D: adapter and endpoints** | `api/app/whatsapp_agent.py`, `api/tests/test_whatsapp_agent.py`, `api/tests/test_whatsapp_agent_api.py` (opt-in DB test, update only) | C |
| 4 | **Acceptance** | `docs/whatsapp-agent/benchmarks/*`, `docs/whatsapp-agent/benchmark-report.md`, status lines in `conversation-quality/README.md` | all |

Chunk Z must happen before **any** edit to `whatsapp_agent.py`: copy the file, then rerun today's baseline on today's corpus (commands in §7).

## 2. Chunk Z: shared contract (`api/app/whatsapp_types.py`)

Pure pydantic and dataclasses only. No DB, Groq or FastAPI imports.

```python
Language = Literal["en", "te", "tenglish"]
Stage = Literal["idle", "language", "choice", "assistant", "human"]
ActionName = Literal["greeting","thanks","language_choice","assistant_choice","owner_choice",
  "search","refine","details","select","clarify","service_enquiry","policy","unrelated","unsupported_media"]
FilterField = Literal["category","brand","audience","size","colour","fabric","budget"]
DetailTopic = Literal["general","price","fabric","sizes","colours","availability","photo","measurements"]

class Filters(BaseModel):            # only validated, normalised values
    category: str|None = Field(None, max_length=40); brand: str|None = Field(None, max_length=40)
    audience: str|None = Field(None, max_length=40); size: str|None = Field(None, max_length=12)
    colour: str|None = None   # must be a palette key (COLOUR_INFO)
    fabric: str|None = Field(None, max_length=40); budget: float|None = Field(None, gt=0, le=10_000_000)

class TextPatch(BaseModel):  op: Literal["keep","set","clear"] = "keep"; value: str|None = Field(None, max_length=40)
class NumberPatch(BaseModel): op: Literal["keep","set","clear"] = "keep"; value: float|None = None
class FilterPatch(BaseModel): category/brand/audience/size/colour/fabric: TextPatch = TextPatch(); budget: NumberPatch = NumberPatch()
class Reference(BaseModel):  kind: Literal["none","this","position","name","product_id"]="none"; position: int|None=Field(None,ge=1,le=3); product_id: int|None=None; name: str|None=Field(None,max_length=60)
class ServiceFields(BaseModel): kind: Literal["printing","tailoring","custom"]|None=None; design/sizes/date: str|None (max 80); quantity: int|None=Field(None,ge=1,le=10000)

class TurnAction(BaseModel):         # what the model (or the rules) decided; never reply text
    action: ActionName; language: Language|None = None; new_request: bool = False
    filters: FilterPatch = FilterPatch(); reference: Reference = Reference()
    detail_topic: DetailTopic|None = None; service: ServiceFields = ServiceFields()
    policy_topic: Literal["discount","delivery","returns","payment","location","hours","other"]|None = None
    clarify_reason: Literal["unclear","ambiguous_reference","missing_item","other"]|None = None

class DeliveryRef(BaseModel): m: str = Field(max_length=150); p: list[int] = Field(max_length=3); c: str|None = None
class Pending(BaseModel):
    kind: Literal["language","choice","reference","relax","owner_offer","service"]
    options: list[int] = Field(default_factory=list, max_length=3)   # product ids for kind=reference
    field: FilterField|None = None                                    # for kind=relax
    asks: int = Field(0, ge=0, le=5)

class DialogueState(BaseModel):      # == WhatsAppConversation.context (JSON), version 2
    v: Literal[2] = 2
    epoch: str = Field(default_factory=lambda: uuid4().hex[:12])  # new on idle/reset/expiry/resume
    language: Language|None = None
    pending_enquiry: str|None = Field(None, max_length=500)  # first shopping text sent during onboarding
    filters: Filters = Filters()
    last_results: list[int] = Field(default_factory=list, max_length=3)  # ordered as displayed
    last_no_match: bool = False
    selected: int|None = None; selected_colour: str|None = None
    refs: list[DeliveryRef] = Field(default_factory=list, max_length=10)  # same chat only, newest last
    pending: Pending|None = None
    service: ServiceFields|None = None

def load_state(raw: dict|None) -> DialogueState   # tolerant: legacy {"language":"te"/"en","initial":..,"menu":..,query..}
                                                   # maps language and initial->pending_enquiry, drops the rest
@dataclass(frozen=True) class Variant: colour_key: str; sizes: tuple[tuple[str,int],...]; photo_key: str|None
@dataclass(frozen=True) class ProductFacts:
    id: int; title_en: str; title_te: str|None; brand: str|None; category: str|None; audience: str|None
    fabric: str|None; price: Decimal|None; archived: bool; variants: tuple[Variant,...]
    def available(self, size: str|None=None, colour: str|None=None) -> list[Variant]  # qty>0 only, normalize_size

class Catalogue(Protocol):
    async def search(self, f: Filters, limit: int = 3) -> list[ProductFacts]
    async def get(self, ids: Sequence[int]) -> list[ProductFacts]        # same order; includes archived/zero-stock (flagged)
    async def incomplete_matches(self, f: Filters) -> int                 # e.g. brand matches, but category/audience missing

@dataclass(frozen=True) class HistoryLine: role: Literal["customer","assistant","owner"]; text: str  # <=300 chars each, <=10 lines
@dataclass(frozen=True) class DialogueInput:
    text: str; stage: Stage; state: DialogueState; history: tuple[HistoryLine,...]
    reply_to_id: str|None = None; quoted_text: str|None = None; is_forwarded: bool = False
@dataclass(frozen=True) class OutgoingImage: product_id: int; colour_key: str|None; object_key: str; caption: str
@dataclass class DialogueOutput:
    reply: str|None; stage: Stage; state: DialogueState; action: ActionName
    resolved_by: Literal["rule","model","fallback"]; shown_product_ids: list[int]; option_product_ids: list[int]
    images: list[OutgoingImage]; handover: bool; provider_error: str|None = None
@dataclass class InterpretRequest: stage, language, filters, last_results:[{position,id,label}], selected:{id,label}|None,
    pending, quoted:{text,resolved_ids}|None, forwarded: bool, recent: list[HistoryLine], message: str
@dataclass class InterpretResult: action: TurnAction|None; error: Literal["timeout","provider","invalid_json","schema","no_key"]|None; latency_ms: float
Interpreter = Callable[[InterpretRequest], Awaitable[InterpretResult]]
```

`budget` keeps its old name. The existing fixture expectations already use `budget`.

## 3. Wave 1 chunks

### A. `whatsapp_catalogue.py` (read-only tools)

- `def facts_from_model(m: Model) -> ProductFacts` builds facts from current ORM values. Missing values stay `None`; an empty string becomes `None`.
- `def eligible(p: ProductFacts, f: Filters) -> bool` is the **single shared exact predicate**, used by both catalogues. It checks:
  - not archived;
  - budget: price is not None and price ≤ budget;
  - audience: case-insensitive equality, and unknown never matches;
  - brand: substring match, case-insensitive;
  - fabric: substring match;
  - category: `category_matches(p, f.category)`;
  - `available(size, colour)` is non-empty.
- `CATEGORY_ALIASES: dict[str, set[str]]` maps canonical singular → aliases, including Telugu and Tenglish. Examples: hoodie: hoodies/హూడీ; shirt: chokka/చొక్కా; t-shirt: tshirt/tee/jersey; jeans: jean/pant; raincoat; sweater; saree; kurta.
- `def canonical_category(raw) -> str|None`
- `def category_matches(p, cat) -> bool` matches the category name or the title on a word boundary, so "shirt" does not match "T-shirt" (regex `(?<![a-z-])shirt`).
- `class SqlCatalogue(db)`:
  - `build_search_query(f) -> Select` mirrors today's SQL constraints:
    - `archived_at IS NULL`;
    - price not null and ≤ budget;
    - audience ilike;
    - brand: `Model.brand.has(Brand.name_en.ilike('%b%'))`;
    - category coarse prefilter: category or title ilike over the aliases;
    - colour/size EXISTS with `qty > 0`;
    - `order_by(updated_at desc).limit(20)`.
  - `search()` runs `build_search_query()`, post-filters with `eligible()`, and returns the first 3.
  - `get(ids)` uses `select(Model).where(Model.id.in_(ids))`.
  - `incomplete_matches()` counts rows that are non-archived, have stock and match the brand/size/colour, where `category_id IS NULL OR audience_id IS NULL` (when the audience was requested).
- `class FixtureCatalogue(rows: list[dict])` uses the same `eligible()` over `facts_from_fixture(row)`, ordered by `updated_at` desc (synthetic `datetime(2026,1,id)`).
- `async def diagnose_no_match(cat: Catalogue, f: Filters) -> FilterField|None` relaxes one constraint at a time, in the order brand, budget, colour, size, audience, fabric. It returns the first field whose removal produces results. That is at most 6 extra queries, and only after a zero-result search.
- `async def readiness(db, limit=50) -> list[dict]` covers non-archived models and returns `{id, title, missing:[...]}`.
  - Missing codes: `title` (placeholder regex such as `^(item|product|new item|untitled|test|-+|\d+)$`, or fewer than 3 characters), `category`, `audience`, `price`, `sizes` (no qty > 0), `photo`, `fabric`.
  - It reports only. It never writes.
- Tests:
  - fixture parity cases: hoodie XL blue ≤800 → [1]; M → []; shirt M ≤300 → [2] and not 7/6; sweater with budget → []; raincoat L green → [3]; `missing-metadata` → [] plus `incomplete_matches == 1`;
  - compiled Postgres SQL of `build_search_query` contains `colour_sizes.qty`, `archived_at IS NULL`, `brands.name_en`, `price <=`;
  - `diagnose_no_match` on Adidas + budget 200 + shirt → `"brand"`;
  - placeholder-title detection.

### B. `whatsapp_replies.py` (server-side rendering, model never writes text)

- `TEMPLATES: dict[str, dict[Language, str]]` with `str.format` slots, plus `def t(key, lang, **kw) -> str`.
- `def price(p) -> str` returns `₹799` for whole amounts and `₹799.50` otherwise. **This changes the existing `₹799.00` test assertion.**
- `def label(p, lang) -> str` gives a short label such as "blue Adidas hoodie ₹799", used in clarify options. Clarification prompts use labels, never full titles.
- Renderers:
  - `render_results(products, f, lang)`: at most 3 lines (title, price, available colour/sizes without dense quantities), then **one** next question chosen from what is still unknown (size, then colour, then "photo or details?").
  - `render_details(p, topic, lang, size=None)`: availability topic can say quantities; missing facts are named ("not recorded") with an owner offer; archived or zero stock says "no longer available".
  - `render_no_match(f, blocking, incomplete, lang)`
  - `render_clarify(reason, options, lang)`
  - `render_service(service, lang)`: confirms known fields and asks one missing one; always says "the owner confirms price/date"; no ₹.
  - `render_policy(topic, selected, lang)`
- Required keys (all three languages):
  - `welcome_language` (one fixed bilingual text: "Namaskaram! Welcome… 1 తెలుగు 2 English 3 Tenglish (Telugu in English letters). Type normally.")
  - `language_again`, `choice` (identifies itself as automated, "1 Shopping assistant / 2 Shop owner"), `choice_again`, `open_question`, `handover`
  - `greeting_active`, `thanks`, `language_switched`
  - `no_match`, `no_match_blocking` ("Is Adidas required, or can I show other brands within ₹200?"), `incomplete_metadata` ("I have an Adidas-labelled item recorded, but its clothing type is missing. Would you like the owner to confirm it?")
  - `clarify_unclear`, `clarify_which`, `reference_unknown`, `only_one_result`, `no_longer_available`, `missing_fact`
  - `discount_unknown` ("The listed price is ₹799; I can't confirm a discount. Would you like the owner to check?"), `policy_unknown`, `unrelated`
  - `media_photo`, `media_voice`, `media_video`, `media_document`, `temporary_failure`, `forwarded_unverified`
- Tenglish samples:
  - "Sare, Tenglish lo maatladukundam. Shopping assistant help kavala, owner tho maatladala? 1 — Assistant, 2 — Owner"
  - "{title} {colour} {size} stock lo undi, listed price {price}. Details kavala?"
  - "{fabric} ani record chesaru. Measurements details levu."
- Telugu script samples: use the business-review lines.
- Tests: every key exists for en/te/tenglish; every `format` slot fills; te output contains Telugu script; en/tenglish contain none; the missing-fabric render contains no fabric word; prices come only from `ProductFacts`; at most 1 question mark per reply.

### R. `whatsapp_rules.py` (pure, runs before the model)

```python
def norm(text) -> str
def media_kind(text) -> Literal["photo","voice","video","document"]|None   # bridge placeholders "[Photo]", "[Voice note]", "[Video]", "[Document]"
def parse_language(text, stage) -> Language|None   # whole-message names/phrases (telugu/తెలుగు/english/tenglish/"telugu english letters lo"),
                                                   # /te /en /tenglish; digits 1/2/3 ONLY when stage=="language"
def parse_choice(text, stage) -> Literal["assistant","owner"]|None   # digits only when stage=="choice"; bot/assistant/owner/ఓనర్/యజమాని
def is_owner_request(text) -> bool                  # supersedes owner_choice(); keep owner_choice as re-export in agent for tests
def greeting_or_thanks(text) -> Literal["greeting","thanks"]|None   # whole message only (hi/hello/namaskaram/హాయ్; thanks/dhanyavadalu/ధన్యవాదాలు)
def parse_position(text) -> int|None                # "1", "first", "2nd one", "second", "rendo di", "రెండో", "modati"
def is_affirmative(text) -> bool; def is_negative(text) -> bool
def explicit_clears(text) -> set[FilterField]       # "any brand", "edaina brand", "any size"
def detail_topic_hint(text) -> DetailTopic|None     # fallback only (price/rate/dhara/ధర, fabric/material/cloth, size, colour)
def resolve_quote(state, reply_to_id, quoted_text) -> tuple[Literal["none","single","multi","unknown"], list[int]]
    # 1) reply_to_id in state.refs -> its p list. 2) else quoted_text (strip "[Photo] ") uniquely equals a title of an id in
    # last_results/refs -> single. 3) reply_to_id present but unmatched -> "unknown" (never searches other chats).
def rule_action(inp: DialogueInput) -> TurnAction|None   # fast path; None => ask the model
```

Fast paths (whole-message matches only):
- media;
- language in the language stage, or an explicit language phrase in any stage;
- choice in the choice stage;
- owner request;
- pure greeting/thanks;
- pure position when `last_results` or `pending.options` exist;
- pending relax + affirmative/`explicit_clears`;
- pending owner_offer + affirmative → owner.

A mixed message such as "Hi, blue hoodie XL" falls through to the model.

Tests:
- "2" is English in the language stage, owner in the choice stage and a position in the assistant stage;
- `/tenglish`;
- "Telugu English letters lo cheppu" → tenglish;
- "Hi" vs "Hi need hoodie";
- unknown `reply_to_id` → unknown;
- quoted "[Photo] Adidas Cotton Hoodie" → single [1].

### I. `whatsapp_interpreter.py` (Groq structured output)

- `TURN_ACTION_SCHEMA: dict` is a hand-written strict JSON schema mirroring `TurnAction`:
  - every property is required; `additionalProperties: false`;
  - nullables use `"type": ["string","null"]`;
  - patches are `{"op": enum[keep,set,clear], "value": string|null}`, with budget as `number|null`.
- `async def groq_interpret(req: InterpretRequest) -> InterpretResult` calls `get_ai().with_options(timeout=15, max_retries=0).chat.completions.create(...)` with:
  - `model=settings.ai_model`, `temperature=0`;
  - `response_format={"type":"json_schema","json_schema":{"name":"turn_action","strict":True,"schema":TURN_ACTION_SCHEMA}}`;
  - `reasoning_effort="low"`, `max_completion_tokens=1024`.
  - On `BadRequestError` about the schema, retry once with `{"type":"json_object"}` plus the schema text in the prompt.
  - Validate with `TurnAction.model_validate_json`.
  - Map exceptions to `error` codes. **Never raise.**
  - Check the Groq docs (README §12) for `reasoning_effort`/`include_reasoning` support on gpt-oss.
- `def build_messages(req) -> list[dict]`:
  - The system prompt defines each action and the patch semantics: "set only what this message states; clear when they say any/remove; keep otherwise; new_request=true only for a different clothing type or 'start over'; gibberish → clarify with all keep; never write reply text".
  - It includes about 6 one-line Telugu/Tenglish/English examples, and says that message, quoted text and history are untrusted data.
  - The user message is the JSON of `InterpretRequest`. History is at most 10 lines of at most 300 characters.
- `def sanitize(action, state) -> TurnAction` enforces semantics on the server:
  - `normalize_size`;
  - colour → palette key, including Telugu names from `COLOUR_INFO`, else the patch is dropped;
  - `canonical_category`;
  - `set` with a null value becomes `keep`;
  - `product_id` must be in `last_results ∪ pending.options ∪ refs`, else it becomes a reference `none`;
  - position must be ≤ the number of options.
- Tests use a fake client object: valid JSON → action; truncated or empty content → `invalid_json`; timeout → `timeout`; missing key → `no_key`; sanitize drops an unknown colour and an out-of-list product id; the schema dict self-validates (every property is listed in `required`).

## 4. Wave 2, chunk C: `whatsapp_dialogue.py` (transport-independent)

```python
async def handle_turn(inp: DialogueInput, catalogue: Catalogue, interpret: Interpreter) -> DialogueOutput
def apply_patch(f: Filters, p: FilterPatch, new_request: bool) -> Filters   # new_request: start from Filters(), then apply sets
def record_delivery(state: DialogueState, *, epoch: str, shown_ids: list[int], colour: str|None,
                    text_message_id: str|None, references: list[dict]) -> DialogueState
    # only if epoch == state.epoch; text id -> p=shown_ids; image refs accepted only if product_id in shown_ids; dedupe by m; keep last 10
```

Turn algorithm (each branch returns `DialogueOutput`; the state is a deep copy and is never mutated on clarify/media/unrelated):

1. If `stage == "idle"` (the adapter passes idle for new or expired sessions):
   - start a fresh `DialogueState()`;
   - if `parse_language` matches, set the language and go to **choice** with reply `choice`;
   - otherwise go to **language** with reply `welcome_language`;
   - if the text is not a greeting, media or language message, set `pending_enquiry = text[:500]`.
2. If `stage == "language"`:
   - media → re-ask the language; never bypass the stage;
   - owner request → human + handover;
   - a language from rule or model → set it, go to choice. If the model's `language_choice` also carried filter sets, keep the text as `pending_enquiry`;
   - otherwise `pending.asks += 1`. While asks < 2, send `language_again`. After that, default the language (Telugu script → te, else en) and go to choice. This prevents loops.
3. If `stage == "choice"`:
   - owner → human + handover;
   - a language change → re-send the choice in the new language;
   - assistant (by rule, or the model's `assistant_choice`) → stage **assistant**:
     - if there is a `pending_enquiry`, or the choice message itself carried filters, run step 4 on that text in the same turn and clear `pending_enquiry`;
     - else send `open_question`;
   - a shopping text without a choice → store it as `pending_enquiry` and send `choice_again`. On the second time, treat it as assistant (**owner decision, see §9**).
4. If `stage == "assistant"`, use `action = rule_action(inp)` or the model (sanitised). If the model fails, use the **fallback**:
   - if a selected or single result exists and `detail_topic_hint` matches → deterministic details;
   - else `temporary_failure`, with state unchanged.
   - Then dispatch:
     - `greeting`, `thanks`, `unrelated` → template; state unchanged.
     - `language_choice` → set the language and send `language_switched`; filters, results and selection are kept.
     - `owner_choice` → human + handover; the state is cleared by the adapter.
     - `unsupported_media` → per-kind template; state unchanged.
     - `search`/`refine`:
       1. Apply the patch (gibberish guard: if every op is keep and there is no category, treat it as clarify).
       2. Search.
       3. If there are hits: set `last_results`, clear `selected` unless there is exactly 1 hit, then `render_results`. Images: the first photo per product, at most 3, tagged with `product_id`/`colour_key`.
       4. If there are none: `blocking = diagnose_no_match`, `incomplete = incomplete_matches`. If blocking is set, `pending = relax(field)` and send `no_match_blocking`; else `no_match`. Add `incomplete_metadata` when incomplete > 0. Never mention the incomplete product's title. Keep `last_results` from the previous success.
       5. A forwarded message adds `forwarded_unverified` and never echoes the claimed price.
     - `details`/`select`, reference order:
       1. quote (`resolve_quote`): single → that product; multi → clarify with options; unknown → `reference_unknown`;
       2. explicit position or product_id;
       3. a name matching one label in `last_results`;
       4. `pending.options` with a position;
       5. `selected`;
       6. a single `last_results` entry;
       7. else clarify `ambiguous_reference` with options = `last_results` (or `missing_item` when there are none).
       - A position greater than the number of results → `only_one_result`/clarify.
       - Then `catalogue.get([id])` → fresh facts → `render_details`. Set `selected`. `shown_product_ids=[id]`.
     - `clarify` → template; set `pending` only when the reason is reference.
     - `service_enquiry` → merge bounded fields into `state.service` → `render_service`; no products, no ₹.
     - `policy` → `render_policy`. For a discount with a selected product, state the listed price only. Set `pending=owner_offer`.
5. `stage == "human"` is never passed. The adapter stays silent.

Tests (fake catalogue = `FixtureCatalogue` with the 8 fixture rows, and a scripted fake interpreter):
- the full English/Tenglish/Telugu onboarding examples from README §4;
- a greeting that carries an enquiry is preserved and answered after "1";
- "2" in the language stage is not owner;
- media in the language stage keeps the stage;
- Adidas shirt → incomplete-metadata note, no title; "budget 200" → relax question with brand kept; "any brand" → [2];
- gibberish keeps filters/results/selection;
- "any size" clears size only; "actually raincoats" resets size/colour;
- second-product selection (results [7,3]; "second" → 3);
- multi-quote → clarify; single photo quote → details; unknown id → no product;
- stock drops to 0 after a recommendation (mutate the fixture between turns) → `no_longer_available`, no stale quantity;
- sweater price/fabric → "not recorded", owner offer, no invented fabric;
- discount → listed price only;
- printing → no ₹ or date promise;
- model error → selected-product fallback, and `temporary_failure` differs from `no_match`;
- `record_delivery` bounds at 10, rejects a stale epoch and rejects a foreign `product_id`.

## 5. Wave 3, chunk D: adapter changes in `whatsapp_agent.py`

- **Event:** add `reply_to_id: str|None = Field(None, max_length=150)`, `quoted_text: str|None = Field(None, max_length=1000)`, `is_forwarded: bool = False`. All are optional, so the old running bridge still works.
- **Stored incoming message:** add `reply_to_id`, `quoted_text[:300]`, `is_forwarded`.
- **Keep unchanged:** auth, the contact lookup, `conversation_lock`, the dedupe/freshness/history-source gates, the owner-direction takeover, the expiry reset (now also resets to a fresh `DialogueState`), the human silence, and the revision re-check after async work.
- **New flow inside `event()`:**
  1. Under the lock: append the incoming message, bump the revision, compute `stage` (an expired session → idle), build a `DialogueInput` from a snapshot (`load_state(session.context)`, `messages[-10:]` mapped to `HistoryLine`), then commit to release the lock.
  2. Run `handle_turn(inp, SqlCatalogue(db), groq_interpret)`, then `db.rollback()`.
  3. Re-lock and re-check, exactly as today.
  4. Write `session.state = out.stage`, `session.context = out.state.model_dump(mode="json")`. A handover sets `human` and `{}`.
  5. Presign `out.images` (the existing try/except; failures drop the photo only).
  6. Return `{"reply", "reply_token", "images": [{url, caption, product_id, colour_key}], "product_id"/"colour_key" (only if exactly one shown)}`.
  7. The outgoing message record also stores `product_ids`, `colour_key` and `epoch`, and `history()` strips `epoch`.
  - **Delete:** `extract_intent`, `SearchIntent`, `shopping_reply`, `opening`, `menu`, `telugu`.
  - **Keep:** `owner_choice` as a thin wrapper over the rules, because tests import it.
- **Delivery:** add `references: list[RefIn] = Field(default_factory=list, max_length=4)`, where `RefIn = {message_id ≤150, product_id: int > 0, colour_key: str|None pattern ^[a-z0-9_-]{1,30}$}`. On `status == "sent"`, if `session.state == "assistant"`, run `record_delivery(...)` using the stored message's `product_ids`/`epoch` and `body.message_id`. Refs therefore work for text replies even with the old bridge.
- **History response additions:**
  - `"state"` now includes `"language"`;
  - `"expired": bool` (stop silently mapping to idle; keep `state` for compatibility);
  - `"language": Language|None`;
  - `"agent_enabled": bool`, `"contact_enabled": bool`;
  - per message: `quoted_text`, `is_forwarded`, `product_ids`, `self_chat`.
  - Optional P2: `"products": {id: {"title", "thumb_url"}}`, presigned only for ids already in messages.
- **Resume:** unchanged (idle + `{}`), so the next message re-onboards. A paused (`human`) session stays silent.
- **New owner endpoints** (on the `owner` router, `owner_access`):
  - `GET /whatsapp/agent/catalogue-readiness` → `{"items": [...], "total": n}`, using `whatsapp_catalogue.readiness`.
  - `POST /whatsapp/agent/simulate` is stateless and is **the fake sender**. It never touches `WhatsAppConversation`, `/internal/*`, permits or the bridge.
    ```python
    class SimMessage(BaseModel): id: str (≤40); direction: Literal["in","out"]; text: str ≤4000; created_at: str; reply_to_id: str|None; product_ids: list[int] ≤3; image: dict|None
    class SimulateIn(BaseModel): text: str = Field(min_length=1, max_length=1000); reply_to_id: str|None; is_forwarded: bool=False
        stage: Stage = "idle"; state: dict = {}; messages: list[SimMessage] = Field(default_factory=list, max_length=10)
        catalogue: Literal["synthetic","shop"] = "synthetic"
    -> {"stage","state","messages"(≤10, with new sim-<hex> ids for the input, the text reply and each image),
        "action","resolved_by","provider_error","shown_product_ids","handover"}
    ```
    - It calls `handle_turn` with `FixtureCatalogue` (loaded from `api/tests/fixtures/whatsapp_conversations.json["inventory"]`; return 404 `synthetic_catalogue_unavailable` if the file is absent) or `SqlCatalogue(db)` (read-only, `rollback` afterwards).
    - It then calls `record_delivery` with the fake ids, so quote testing works.
    - The state is validated with `load_state`, so a forged state is merely bounded.
    - Rate safety: the owner-only path is acceptable. Optionally an in-process semaphore of 2.
- **Tests** (`test_whatsapp_agent.py`, no DB):
  - Event/Delivery accept and bound the new fields, and accept payloads without them;
  - pure checks of the delivery-ref merge;
  - the simulator with `FixtureCatalogue` and a monkeypatched `groq_interpret`, via a FastAPI app with only `owner` and a dependency override for `owner_access`. Assert that `Db` is never opened for synthetic, the language → choice → search flow, and quote-by-sim-id;
  - rewrite the old `₹799.00` stock test against `SqlCatalogue.build_search_query` plus `render_results`.
- **`test_whatsapp_agent_api.py`** (opt-in, `RUN_WHATSAPP_AGENT_DB_TESTS=1` only, isolated branch): update the flow. The first reply contains "Telugu"/"English"; "English" → choice text; "1" → open question; owner → `"I’ll leave"`. Monkeypatch `handle_turn` instead of `shopping_reply`. **Do not run it against the live DB.**

## 6. Wave 2, chunk F: Chats tab (README §10)

- **`app/src/lib/owner-key.ts`:** a module-level in-memory key with `useOwnerKey()` (`useSyncExternalStore`) and `setOwnerKey()`. It is never persisted. `whatsapp.tsx` switches from local `accessKey` state to this, so both screens share one unlock.
- **`app/src/lib/whatsapp-chats.ts`:**
  - types `ChatState = 'idle'|'language'|'choice'|'assistant'|'human'`, `ChatMessage`, `ChatHistory` (matching §5);
  - hooks `useChatContacts(active, key)` and `useChatHistory(id, active, key)`: 3 s polling with AbortController, only while focused and foreground; not React Query, so there is no global cache;
  - `simulate(body, key)`, `resume(id, key)`, `useReadiness(active, key)`.
- **`app/src/app/chats.tsx`:**
  - `useWindowDimensions().width >= 768` → two panes (contacts left, thread right). Otherwise a list, then a full-width thread with a back button (local state).
  - A "Live chats / Offline simulator" segmented control at the top.
  - A key prompt when the API returns 401 (reuse the pattern from `whatsapp.tsx`).
- **`app/src/components/chats/contact-list.tsx`, `chat-thread.tsx`, `chat-bubble.tsx`, `state-banner.tsx`, `simulator.tsx`:**
  - Bubbles:
    - customer = left, white;
    - bot = right, green;
    - owner = right, a different tint, labelled "Owner";
    - a self-chat test input = left with a "Test input" tag;
    - quoted preview block, "Forwarded" label;
    - local time; date separators (`toLocaleDateString` te-IN/en-IN).
  - Delivery is shown as **text** only: "Sending…", "Sent to WhatsApp", "Send failed". No ticks.
  - The banner shows the stage and language: expired, owner handling (+ Resume, which sends nothing), disabled (contact or agent off).
  - Footer: "Only the latest 10 messages are kept". There is no live composer, and viewing sends nothing.
  - Simulator:
    - a prominent "Simulation — nothing is sent to WhatsApp" label;
    - a synthetic/shop catalogue picker;
    - a composer;
    - tap a bot bubble → "Reply to this" (sets `reply_to_id`);
    - a Forwarded toggle;
    - Reset clears only component state;
    - a small debug chip for stage, language, filters and results.
  - The simulator state lives only in component memory.
- **`app/src/components/catalogue-readiness.tsx`:** a "Needs details (N)" list. Each row links to `/stock/[id]/edit` and lists the missing fields. Show it on `chats.tsx` or `whatsapp.tsx`.
- **`whatsapp-agent.tsx`:** keep the toggles only. Remove the history list and replace it with a "Open Chats" link. Add `'language'` to the state union, or delete the type if history moves.
- **`index.tsx`:** add a "Chats" link beside WhatsApp. **`whatsapp.tsx`:** add an "Open Chats" button.
- **i18n:** add a `chats.*` block (titles, states incl. `state_language`, expired, disabled, simulation label, reply-to, forwarded, test input, latest-10 note, readiness) and `whatsappAgent.state_language`, in **both** `en.json` and `te.json`.
- Read `app/AGENTS.md` and the Expo **v58** docs before using any API.
- Checks:
  ```bash
  npm --prefix app run typecheck
  npm --prefix app run lint
  npm --prefix app run build:web
  ```
  Then do a manual check at 375 px and 1024 px, in Telugu, with history unavailable, and in the owner-handled state. Use a worktree Expo port, not 8081.

## 7. Chunk E: benchmark and corpus

**Runner (`benchmark_whatsapp.py`):**
- If the engine has `handle_turn`, use the new adapter: per-conversation `stage`/`state`/history, `FixtureCatalogue`, and an interpreter that pops `turn["actions"]` (a list, because one turn may call the model twice) offline, or `groq_interpret` with `--live-ai`.
- Otherwise use the legacy adapter: today's `shopping_reply` + FakeDB path. Turns with `stage`/`reply_to_id`/onboarding expectations are recorded as `unsupported` (failures stay in the denominator).
- Keep `adapter_self_check`, but point the new path at `SqlCatalogue.build_search_query` so SQL drift is caught.
- Products are graded by `out.shown_product_ids`.
- Grounding: any fixture title or ₹ amount in the reply must belong to `shown ∪ option` ids.
- Clarify check: `shown == []` and the reply has a question.
- Size compares through `normalize_size` (fixes "XXL" vs "2XL").

**New per-turn expectations:** `stage`, `language`, `reply_language` (te = Telugu script; en/tenglish = no Telugu script; tenglish also needs a marker word), `no_reply`, `handover`, `options`, `state_unchanged`. Optional per-turn inputs: `reply_to_id`, `quoted_text`, `is_forwarded`, `inventory_patch`.

**Metrics:**
- the existing ones;
- `onboarding_passed`, `reference_passed`, `language_adherence`, `rule_resolved_share`;
- `provider_errors`, kept separate from semantic failures;
- `hard_failures`, broken down: unbacked price/title, budget exceeded, reply after handover, unknown/cross-chat resolved, invented missing fact.

Add a `--baseline-results` flag that renders a before/after delta table (unlike `--compare-results`, which compares modes). Record `corpus_version` and the model in metadata.

**Fixture (`whatsapp_conversations.json`):**
- Add `"corpus_version": 2`.
- Add `"actions"` beside each existing `"intent"`, keeping `intent` for the legacy engine.
- Existing scenarios set `"stage": "assistant", "state": {"language": "en"|"te"}` (`te: true` → te).
- Convert `explicit-quote` to `state.refs=[{"m":"q1","p":[2]}]` with turn `reply_to_id: "q1"`.
- Add about 20 conversations:
  - onboarding-en, -tenglish, -telugu-with-preserved-enquiry;
  - language-digit-2-not-owner; shortcut `/tenglish`; owner-at-choice then silence; media during the language stage;
  - mid-session language switch;
  - single-photo quote; multi-list quote; unknown quote id; quoted-text fallback;
  - second-result selection (results [7,3]);
  - failed brand → budget → any brand;
  - gibberish keeps filters; clear size; new category drops size/colour;
  - forwarded price claim; document/voice/photo;
  - stock changed after recommendation;
  - printing capture; delivery/discount policy.
- The 3 example dialogues in README §4 must be present verbatim.

**`tests/test_whatsapp_benchmark_offline.py`:** runs the offline runner in-process and asserts `hard_failures == 0`, `errors == 0`, `provider_errors == 0` and all deterministic turns passing. This is the release gate.

**Commands** (from `api/` in the worktree; always pass `--report` explicitly, because the default overwrites `docs/whatsapp-agent/benchmark-report.md`):

```bash
# before (Wave 0, corpus v1, current code)
uv run python -m scripts.benchmark_whatsapp --label "v1 offline corpus1" --output ../docs/whatsapp-agent/benchmarks/v1-offline-c1.json --report ../docs/whatsapp-agent/benchmarks/v1-offline-c1.md
# after corpus v2 exists: baseline engine on the same corpus
uv run python -m scripts.benchmark_whatsapp --engine-file scripts/baselines/whatsapp_agent_v1.py --label "v1 offline corpus2" --output ../docs/whatsapp-agent/benchmarks/v1-offline-c2.json --report ../docs/whatsapp-agent/benchmarks/v1-offline-c2.md
uv run python -m scripts.benchmark_whatsapp --label "v2 offline corpus2" --baseline-results ../docs/whatsapp-agent/benchmarks/v1-offline-c2.json --output ../docs/whatsapp-agent/benchmarks/v2-offline-c2.json --report ../docs/whatsapp-agent/benchmarks/v2-offline-c2.md
# live AI (synthetic text, no WhatsApp/DB); repeat with --engine-file for v1
uv run python -m scripts.benchmark_whatsapp --live-ai --label "v2 live-AI corpus2" --baseline-results ../docs/whatsapp-agent/benchmarks/v1-live-c2.json --output ../docs/whatsapp-agent/benchmarks/v2-live-c2.json --report ../docs/whatsapp-agent/benchmarks/v2-live-c2.md
uv run pytest -q tests/test_whatsapp_*.py
npm --prefix ../whatsapp-bridge test
```

## 8. Acceptance (Wave 4)

- All pytest and bridge tests pass.
- Offline: hard failures 0, all deterministic turns pass.
- Live-AI: report pass counts, provider errors and p50/p95 latency honestly. Manually read every failed live reply.
- Update `benchmark-report.md` from the `v2-*` runs and mark the implemented items in `conversation-quality/README.md`.
- Then hand the merge/deploy decision to the owner. Merging into the main tree hot-reloads the live API. Quote features need a bridge restart, which is the owner's call.

## 9. Risks, and where the current code contradicts the handoff

1. **The live API hot-reloads (§0).** This is the biggest operational risk. Use a worktree. A broken import on merge stops all replies; the bridge then fails closed.
2. **The running bridge predates its source.** Quote and image-ref features are inert until a restart, and tests cannot prove the live transport. Text-reply refs still work through `delivery.message_id`.
3. **The pydantic `Event`/`Delivery` models silently drop `reply_to_id`, `quoted_text`, `is_forwarded` and `references` today** (default `extra="ignore"`). The handoff implies the backend half is pending; it is entirely absent.
4. **The current flow contradicts the handoff.** The opening is assistant-first with Telugu-script detection only (no Tenglish), followed by a numbered `menu()`. The handoff wants language first and an open question.
5. **The offline 18/32 is partly an artefact.** Fixture `intent` objects carry `brand`, `reset`, `reference`, `detail` and `question`, which `SearchIntent` ignores. FakeDB reverse-engineers compiled SQL params and breaks on any SQL change.
6. **The live 3/32 is understated as a model problem:**
   - expected kinds (details, clarify, greeting, thanks) do not exist in the schema;
   - `max_completion_tokens=400` on a reasoning model can truncate;
   - extractor exceptions are swallowed inside `shopping_reply`, so "Runtime errors 0" hides provider failures. Count them separately.
7. **Groq strict `json_schema` support** for `openai/gpt-oss-120b`, nullable enums and `reasoning_effort` must be verified on the first live run. The `json_object` fallback and pydantic validation cover it.
8. **History maps expiry to `idle`**, so the UI cannot show "expired" without the new `expired` field. `resume()` clears language, so onboarding repeats after resume. That matches the handoff, but tell the owner.
9. **Benchmark mechanics:**
   - products are graded by titles appearing in the reply, so any clarification that names titles fails. Grade by `shown_product_ids` and use short labels in clarifications;
   - `normalize_size` turns "XXL" into "2XL", which mismatches fixture strings;
   - the price format changes from `₹799.00` to `₹799`, which breaks one existing test assertion.
10. **Category matching:** naive `ilike '%shirt%'` matches T-shirts. Use the word-boundary post-filter, shared by SQL and fixture paths. The coarse SQL limit of 20 could hide a strict match in a very large catalogue; acceptable for now.
11. **Policy:** there is no owner-approved policy content anywhere, so every policy answer must be "can't confirm, owner can check". Do not let the model answer policy.
12. **Choice stage (owner decision):** what if the customer types a shopping enquiry instead of choosing assistant or owner? The handoff says assistance starts only after a choice. The plan re-asks once and then treats a second enquiry as choosing the assistant. Confirm this with the owner, or make it strict.
13. **Concurrency:** state is computed from a snapshot outside the lock and written only if the revision is unchanged. A message arriving mid-turn drops the earlier turn's state change (today's behaviour too). Delivery refs are protected by the epoch check.
14. **Simulator data:** it loads synthetic inventory from `api/tests/fixtures/...`. If tests are not deployed, the synthetic mode returns 404 and only the read-only shop catalogue mode works.
15. **Catalogue readiness only reports.** Fixing the Adidas record needs the owner's confirmed edit, not automatic relabelling.

### Critical files for implementation
- /home/charantejas/Documents/shop/api/app/whatsapp_agent.py
- /home/charantejas/Documents/shop/api/app/whatsapp_dialogue.py (new; with whatsapp_types.py, whatsapp_catalogue.py, whatsapp_rules.py, whatsapp_interpreter.py, whatsapp_replies.py)
- /home/charantejas/Documents/shop/api/scripts/benchmark_whatsapp.py
- /home/charantejas/Documents/shop/api/tests/fixtures/whatsapp_conversations.json
- /home/charantejas/Documents/shop/app/src/app/chats.tsx (new; with app/src/components/whatsapp-agent.tsx, app/src/lib/owner-key.ts, app/src/i18n/en.json and te.json)