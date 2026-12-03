# WhatsApp conversation benchmark

Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.

Engine: **v1 live-AI corpus2** (legacy). Mode: **live-ai**.

The configured cloud AI interpreted synthetic text. Product results came from fixed synthetic inventory.

| Metric | Result |
|---|---:|
| Conversations | 42 |
| Turns | 98 |
| Passed all target checks | 10 |
| Deterministic (gated) turns passed | 10/98 |
| Unsupported by this engine (counted as failures) | 58 |
| Intent / action checks passed | 15/71 |
| Expected filter checks passed | 7/25 |
| Follow-up filter/context checks passed | 4/15 |
| Catalogue / SQL adapter guards passed | 14 |
| Product selection checks passed | 23/97 |
| Clarification checks passed | 0/5 |
| Onboarding turns passed | 0/26 |
| Reference turns passed | 0/20 |
| Reply-language adherence | 1/19 |
| Turns resolved by deterministic rules | 0/40 (0%) |
| Detected grounding violations | 0 |
| Hard failures | 0 |
| Provider errors (separate from semantic failures) | 16 |
| Simulated provider errors (scripted) | 0 |
| Runtime errors | 0 |
| Median latency (ms) | 722.66 |
| 95th percentile latency (ms) | 1055.51 |

Ratios use only the turns where the check applies; `passed` uses all turns. Turns the engine cannot run (onboarding stages, quotes, forwarded or stock-change inputs for the version-1 engine) are counted as failures, not dropped. Provider errors are counted apart from semantic failures; scripted (simulated) provider errors are not provider errors.

### Hard failures

| Kind | Count |
|---|---:|
| unbacked price | 0 |
| unbacked title | 0 |
| budget exceeded | 0 |
| constraint violated | 0 |
| unavailable advertised | 0 |
| reply after handover | 0 |
| unknown reference resolved | 0 |
| invented missing fact | 0 |

Hard failures: a ₹ amount or catalogue title not backed by the shown/option products (customer budgets are allowed), a shown search result over budget or outside the requested filters, an unavailable product advertised, a reply after a handover, a product resolved from an unknown or foreign reference, or a fabric stated that no shown product records.

## Run metadata

| Field | Value |
|---|---|
| generated at utc | 2026-12-03T18:56:51.797445+00:00 |
| corpus version | 2 |
| fixture sha256 | 3800cb2fb27e3f43f72140b6f5336b2c0b456cef7b7df5d7d34b2e67efa2000b |
| engine kind | legacy |
| engine | scripts/baselines/whatsapp_agent_v1.py |
| model | openai/gpt-oss-120b |
| interpreter max completion tokens | 400 |

## Turns

| Scenario / turn | Result | Failed checks |
|---|---|---|
| hoodie-refinement / 1 | Fail | filters |
| hoodie-refinement / 2 | Fail | filters |
| shirt-details / 1 | Fail | filters |
| shirt-details / 2 | Fail | intent, products, facts |
| shirt-details / 3 | Fail | intent |
| telugu-refinement / 1 | Pass | — |
| telugu-refinement / 2 | Pass | — |
| transliterated-raincoat / 1 | Pass | — |
| transliterated-raincoat / 2 | Fail | intent, products, facts |
| brand-reset / 1 | Fail | filters |
| brand-reset / 2 | Pass | — |
| clarification / 1 | Fail | unsupported (expects state_unchanged) |
| clarification / 2 | Pass | — |
| greeting-thanks / 1 | Fail | intent, products |
| greeting-thanks / 2 | Fail | intent |
| no-invented-stock / 1 | Pass | — |
| no-invented-stock / 2 | Pass | — |
| printing-wedding / 1 | Pass | — |
| printing-wedding / 2 | Fail | intent, facts |
| handover / 1 | Fail | unsupported (expects stage) |
| handover / 2 | Fail | unsupported (expects stage) |
| quoted-reference / 1 | Pass | — |
| quoted-reference / 2 | Fail | intent |
| quoted-reference / 3 | Fail | unsupported (expects state_unchanged) |
| explicit-quote / 1 | Fail | intent, products, facts |
| unknown-facts / 1 | Pass | — |
| unknown-facts / 2 | Fail | intent |
| unrelated-and-return / 1 | Fail | unsupported (expects state_unchanged) |
| unrelated-and-return / 2 | Fail | intent, products, filters |
| archived-exclusion / 1 | Fail | intent, products, filters |
| archived-exclusion / 2 | Fail | intent, filters |
| missing-metadata / 1 | Fail | filters |
| readme-english-onboarding / 1 | Fail | unsupported (onboarding stage) |
| readme-english-onboarding / 2 | Fail | unsupported (onboarding stage) |
| readme-english-onboarding / 3 | Fail | unsupported (onboarding stage) |
| readme-english-onboarding / 4 | Fail | unsupported (onboarding stage) |
| readme-english-onboarding / 5 | Fail | unsupported (onboarding stage) |
| readme-tenglish-onboarding / 1 | Fail | unsupported (onboarding stage) |
| readme-tenglish-onboarding / 2 | Fail | unsupported (onboarding stage) |
| readme-tenglish-onboarding / 3 | Fail | unsupported (onboarding stage) |
| readme-ambiguous-reference / 1 | Fail | unsupported (no legacy intent) |
| readme-ambiguous-reference / 2 | Fail | unsupported (no legacy intent) |
| readme-unsupported-media / 1 | Fail | intent, products |
| readme-unsupported-media / 2 | Fail | unsupported (no legacy intent) |
| readme-unsupported-media / 3 | Fail | unsupported (no legacy intent) |
| readme-unsupported-media / 4 | Fail | unsupported (no legacy intent) |
| onboarding-telugu-preserved-enquiry / 1 | Fail | unsupported (onboarding stage) |
| onboarding-telugu-preserved-enquiry / 2 | Fail | unsupported (onboarding stage) |
| onboarding-telugu-preserved-enquiry / 3 | Fail | unsupported (onboarding stage) |
| onboarding-english-preserved-enquiry / 1 | Fail | unsupported (onboarding stage) |
| onboarding-english-preserved-enquiry / 2 | Fail | unsupported (onboarding stage) |
| onboarding-english-preserved-enquiry / 3 | Fail | unsupported (onboarding stage) |
| language-digit-2-not-owner / 1 | Fail | unsupported (onboarding stage) |
| language-digit-2-not-owner / 2 | Fail | unsupported (onboarding stage) |
| language-digit-2-not-owner / 3 | Fail | unsupported (onboarding stage) |
| shortcut-tenglish / 1 | Fail | unsupported (onboarding stage) |
| shortcut-tenglish / 2 | Fail | unsupported (onboarding stage) |
| owner-at-choice-then-silence / 1 | Fail | unsupported (onboarding stage) |
| owner-at-choice-then-silence / 2 | Fail | unsupported (onboarding stage) |
| owner-at-choice-then-silence / 3 | Fail | unsupported (onboarding stage) |
| owner-at-choice-then-silence / 4 | Fail | unsupported (onboarding stage) |
| media-during-language-stage / 1 | Fail | unsupported (onboarding stage) |
| media-during-language-stage / 2 | Fail | unsupported (onboarding stage) |
| media-during-language-stage / 3 | Fail | unsupported (onboarding stage) |
| mid-session-language-switch / 1 | Fail | intent, products |
| mid-session-language-switch / 2 | Fail | unsupported (no legacy intent) |
| mid-session-language-switch / 3 | Fail | unsupported (no legacy intent) |
| single-photo-quote / 1 | Fail | unsupported (inventory_patch) |
| single-photo-quote / 2 | Fail | unsupported (no legacy intent) |
| multi-list-quote / 1 | Fail | intent, products |
| multi-list-quote / 2 | Fail | unsupported (no legacy intent) |
| multi-list-quote / 3 | Fail | unsupported (no legacy intent) |
| unknown-quote-id / 1 | Fail | unsupported (no legacy intent) |
| quoted-text-fallback / 1 | Fail | unsupported (no legacy intent) |
| second-result-selection / 1 | Fail | intent, products |
| second-result-selection / 2 | Fail | unsupported (no legacy intent) |
| failed-brand-budget-any-brand / 1 | Fail | unsupported (no legacy intent) |
| failed-brand-budget-any-brand / 2 | Fail | unsupported (no legacy intent) |
| failed-brand-budget-any-brand / 3 | Fail | unsupported (no legacy intent) |
| gibberish-keeps-filters / 1 | Fail | intent, products |
| gibberish-keeps-filters / 2 | Fail | unsupported (no legacy intent) |
| gibberish-keeps-filters / 3 | Fail | unsupported (no legacy intent) |
| clear-size / 1 | Fail | intent, products |
| clear-size / 2 | Fail | unsupported (no legacy intent) |
| new-category-drops-size-colour / 1 | Fail | intent, products |
| new-category-drops-size-colour / 2 | Fail | intent, products, filters |
| forwarded-price-claim / 1 | Fail | unsupported (no legacy intent) |
| stock-changed-after-recommendation / 1 | Fail | intent, products |
| stock-changed-after-recommendation / 2 | Fail | unsupported (no legacy intent) |
| model-error-fallback / 1 | Fail | intent, products |
| model-error-fallback / 2 | Fail | unsupported (no legacy intent) |
| model-error-fallback / 3 | Fail | unsupported (no legacy intent) |
| printing-capture / 1 | Fail | intent |
| printing-capture / 2 | Fail | intent |
| delivery-discount-policy / 1 | Fail | intent, products |
| delivery-discount-policy / 2 | Fail | unsupported (no legacy intent) |
| delivery-discount-policy / 3 | Fail | unsupported (no legacy intent) |
| handover-telugu / 1 | Fail | unsupported (expects stage) |

## Scope and limitations

The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata, which must not be assumed to be a shirt. Some turns patch the inventory mid-conversation (for example, a sell-out after a recommendation).

Version-2 products are graded by the dialogue's `shown_product_ids`; version-1 products by titles in the reply. The catalogue guard checks that every filter reaches `SqlCatalogue.build_search_query` and that `FixtureCatalogue` returns the expected products; it is not an integration database test. The legacy fake database reproduces the old engine's SQL only.

The grounding checker recognises fixture titles, rupee amounts and common fabric words; zero detected violations does not prove that no free-form claim is wrong. Reply language is checked by script (Telugu script for te; none for en/tenglish, plus a Tenglish marker word); tone still needs human review. This does not prove WhatsApp delivery, transport replay protection, owner takeover during a slow model call, image/voice handling or concurrency. No production settings are changed.
