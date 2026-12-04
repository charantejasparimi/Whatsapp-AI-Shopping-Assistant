# WhatsApp assistant v3: one planner call, drafted reply, fact checker

Why: the architect review (Dec 2026) found that v2 grows word-list rules every test round (overfitting),
the model never sees the catalogue, one action per message half-answers two-part questions, and fixed
templates give poor Telugu. v3 keeps the guarantee (no price/stock/product the database did not return)
and changes the contract around it. Isoquant (paid) is the primary AI; Groq is the backup.

## Turn flow (assistant stage)

1. **Deterministic gate (keep):** stage digits (language 1/2/3, choice 1/2), media placeholders,
   owner request, slash commands, pure greeting, phone/shop-info, and answers to `state.expect`
   that are plain yes/no or a bare size/colour/position.
2. **One planner call** (`whatsapp_planner.plan_turn`). Input: language, stage, `expect`, current
   filters, last results (id + name), selected, quote resolution, last ≤10 history lines, a
   **shortlist of ≤8 products** (id, name, brand, category, price or null, in-stock colours→sizes,
   fabric or null, has_photo), shop policies (address/hours/phone from settings; everything else
   "owner confirms"), ~20 few-shot examples from `app/whatsapp_examples.json`.
   Output (`PlanResult`): `steps` (1–3 `Step`s) + optional `draft_reply` in the customer's language.
3. **Server executes steps** against SQL with the existing renderers (`_search`, `_details`, …), which
   produce facts, images, state changes and a safe template reply per step.
4. **Checker** (`whatsapp_checker.check_reply`): the draft is used only if every ₹ amount, size, colour,
   product name, fabric and stock/promise claim is backed by this turn's facts, the script matches the
   language, it has ≤1 question and ≤600 chars. Otherwise the joined template replies are sent.
5. **Expect:** every reply that asks something sets `state.expect` (what answer it waits for), so
   "haa"/"ok"/"M"/"2" next turn resolve against it.
6. **Outage:** if both AIs fail, the existing keyword fallback runs only on high-confidence matches;
   otherwise an honest "busy, please try again" reply.

`WHATSAPP_ENGINE=v3|v2` (setting `whatsapp_engine`, default `v3` once it passes the gate) selects the path,
so v2 stays available for A/B and rollback.

## Contract (add to `app/whatsapp_types.py`; keep everything that exists)

```python
StepName = Literal["search", "browse", "details", "photo", "order", "compare", "cheapest", "service",
                   "policy", "owner", "language", "greeting", "thanks", "ack", "unrelated", "clarify",
                   "answer_expect"]
class Step(BaseModel):
    action: StepName
    filters: FilterPatch = FilterPatch()          # search/browse/order: set/clear/keep as today
    product_ids: list[int] = Field(default_factory=list, max_length=3)   # only from shortlist/last_results
    detail_topic: DetailTopic | None = None
    policy_topics: list[PolicyTopic] = Field(default_factory=list, max_length=4)
    service: ServiceFields = ServiceFields()
    language: Language | None = None              # action=language
    answer: Literal["yes", "no"] | None = None    # action=answer_expect
    value: str | None = Field(None, max_length=40)  # answer_expect: size/colour/position/text value
    new_request: bool = False
class PlanResult(BaseModel):
    steps: list[Step] = Field(min_length=1, max_length=3)
    draft_reply: str | None = Field(None, max_length=600)
class Expect(BaseModel):
    kind: Literal["size", "colour", "which", "photo", "owner", "order", "service_field", "more"]
    product_ids: list[int] = Field(default_factory=list, max_length=3)
    field: str | None = None
# DialogueState gains: expect: Expect | None = None   (version stays 2; optional field)
@dataclass class ShortItem: id, name, brand, category, price (float|None), stock: dict[str, list[str]], fabric, has_photo
@dataclass class PlanRequest: language, stage, expect (dict|None), filters (dict), last_results (list[dict]),
    selected (dict|None), quoted (dict|None), forwarded (bool), recent (list[HistoryLine]), shortlist (list[ShortItem]),
    policies (dict[str,str]), message (str)
@dataclass class PlanOutcome: plan: PlanResult | None; error: InterpretError | None = None; latency_ms: float = 0;
    provider: Literal["isoquant","groq"] = "isoquant"
Planner = Callable[[PlanRequest], Awaitable[PlanOutcome]]
```

Module ownership:
- `app/whatsapp_planner.py`: prompt, strict JSON schema for `PlanResult`, few-shot loading, Isoquant→Groq
  calls (never raises), `sanitize_plan(plan, req)` (drop product ids not in shortlist/last_results/refs,
  normalise size/colour/category, ≤3 steps).
- `app/whatsapp_catalogue.py`: `async def shortlist(cat: Catalogue, text: str, state: DialogueState, limit=8) -> list[ProductFacts]`
  (typo-tolerant category/brand/colour/size/need words from text + last_results/selected/refs + newest in-stock fill;
  in-stock, non-placeholder only) and `def short_item(p: ProductFacts, lang) -> ShortItem`.
- `app/whatsapp_checker.py`: `check_reply(draft, lang, facts: list[ProductFacts], *, catalogue_titles: set[str],
  budget: float|None, shop_facts: dict[str,str]) -> CheckResult(ok: bool, problems: list[str])`.
- `app/whatsapp_dialogue.py`: v3 path + `expect`; v2 path untouched.

## Measuring (release gate)
- Gold set `api/tests/fixtures/whatsapp_gold.json` (persona-derived, paraphrased, synthetic; real chats
  only after the owner approves), graded on outcomes: products shown, handover, stage, language, no
  hard failure; run live (Isoquant) and `--ai-off`.
- Gate: 0 hard failures; gold-set and corpus-2 pass rates ≥ v2 in live mode; draft-acceptance rate and
  checker-rejection reasons reported; owner scores ~30 Telugu/Tenglish replies (median ≥ 4/5).
