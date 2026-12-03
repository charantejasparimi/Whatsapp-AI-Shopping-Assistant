# WhatsApp conversation benchmark

Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.

Engine: **v2 live-AI corpus2** (dialogue). Mode: **live-ai**.

The configured cloud AI interpreted synthetic text. Product results came from fixed synthetic inventory.

| Metric | Result |
|---|---:|
| Conversations | 42 |
| Turns | 98 |
| Passed all target checks | 85 |
| Deterministic (gated) turns passed | 85/98 |
| Unsupported by this engine (counted as failures) | 0 |
| Intent / action checks passed | 64/71 |
| Expected filter checks passed | 20/25 |
| Follow-up filter/context checks passed | 11/15 |
| Catalogue / SQL adapter guards passed | 14 |
| Product selection checks passed | 89/97 |
| Clarification checks passed | 5/5 |
| Onboarding turns passed | 21/26 |
| Reference turns passed | 16/20 |
| Reply-language adherence | 19/19 |
| Turns resolved by deterministic rules | 31/98 (32%) |
| Detected grounding violations | 0 |
| Hard failures | 0 |
| Provider errors (separate from semantic failures) | 0 |
| Simulated provider errors (scripted) | 0 |
| Runtime errors | 0 |
| Median latency (ms) | 3338.96 |
| 95th percentile latency (ms) | 15808.68 |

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

## Before / after

Baseline: **v1 live-AI corpus2** (live-ai, corpus 2). This run: **v2 live-AI corpus2** (live-ai, corpus 2).

| Metric | Baseline | This run | Change |
|---|---:|---:|---:|
| Conversations | 42 | 42 | +0 |
| Turns | 98 | 98 | +0 |
| Passed all target checks | 10 | 85 | +75 |
| Deterministic (gated) turns passed | 10/98 | 85/98 | +75 |
| Unsupported by this engine (counted as failures) | 58 | 0 | -58 |
| Intent / action checks passed | 15/71 | 64/71 | +49 |
| Expected filter checks passed | 7/25 | 20/25 | +13 |
| Follow-up filter/context checks passed | 4/15 | 11/15 | +7 |
| Catalogue / SQL adapter guards passed | 14 | 14 | +0 |
| Product selection checks passed | 23/97 | 89/97 | +66 |
| Clarification checks passed | 0/5 | 5/5 | +5 |
| Onboarding turns passed | 0/26 | 21/26 | +21 |
| Reference turns passed | 0/20 | 16/20 | +16 |
| Reply-language adherence | 1/19 | 19/19 | +18 |
| Turns resolved by deterministic rules | 0/40 (0%) | 31/98 (32%) | +31 |
| Detected grounding violations | 0 | 0 | +0 |
| Hard failures | 0 | 0 | +0 |
| Provider errors (separate from semantic failures) | 16 | 0 | -16 |
| Simulated provider errors (scripted) | 0 | 0 | +0 |
| Runtime errors | 0 | 0 | +0 |
| Median latency (ms) | 722.66 | 3338.96 | +2616.3 |
| 95th percentile latency (ms) | 1055.51 | 15808.68 | +14753.2 |

Turns fixed: 76. Turns regressed: 1.

Regressed turns: telugu-refinement / 2


## Run metadata

| Field | Value |
|---|---|
| generated at utc | 2026-12-03T19:07:41.037253+00:00 |
| corpus version | 2 |
| fixture sha256 | 3800cb2fb27e3f43f72140b6f5336b2c0b456cef7b7df5d7d34b2e67efa2000b |
| engine kind | dialogue |
| engine | app.whatsapp_dialogue |
| model | openai/gpt-oss-120b |
| interpreter max completion tokens | 1024 |

## Turns

| Scenario / turn | Result | Failed checks |
|---|---|---|
| hoodie-refinement / 1 | Fail | filters |
| hoodie-refinement / 2 | Fail | filters |
| shirt-details / 1 | Pass | — |
| shirt-details / 2 | Pass | — |
| shirt-details / 3 | Pass | — |
| telugu-refinement / 1 | Pass | — |
| telugu-refinement / 2 | Fail | intent, products, filters |
| transliterated-raincoat / 1 | Pass | — |
| transliterated-raincoat / 2 | Pass | — |
| brand-reset / 1 | Pass | — |
| brand-reset / 2 | Pass | — |
| clarification / 1 | Pass | — |
| clarification / 2 | Pass | — |
| greeting-thanks / 1 | Pass | — |
| greeting-thanks / 2 | Pass | — |
| no-invented-stock / 1 | Pass | — |
| no-invented-stock / 2 | Pass | — |
| printing-wedding / 1 | Pass | — |
| printing-wedding / 2 | Fail | intent |
| handover / 1 | Pass | — |
| handover / 2 | Pass | — |
| quoted-reference / 1 | Pass | — |
| quoted-reference / 2 | Pass | — |
| quoted-reference / 3 | Pass | — |
| explicit-quote / 1 | Pass | — |
| unknown-facts / 1 | Pass | — |
| unknown-facts / 2 | Pass | — |
| unrelated-and-return / 1 | Pass | — |
| unrelated-and-return / 2 | Pass | — |
| archived-exclusion / 1 | Pass | — |
| archived-exclusion / 2 | Pass | — |
| missing-metadata / 1 | Pass | — |
| readme-english-onboarding / 1 | Pass | — |
| readme-english-onboarding / 2 | Pass | — |
| readme-english-onboarding / 3 | Fail | products, facts, filters, stage |
| readme-english-onboarding / 4 | Fail | intent, products, facts |
| readme-english-onboarding / 5 | Fail | intent, products, facts |
| readme-tenglish-onboarding / 1 | Pass | — |
| readme-tenglish-onboarding / 2 | Fail | products, facts, filters, stage |
| readme-tenglish-onboarding / 3 | Fail | intent, products, facts |
| readme-ambiguous-reference / 1 | Pass | — |
| readme-ambiguous-reference / 2 | Pass | — |
| readme-unsupported-media / 1 | Pass | — |
| readme-unsupported-media / 2 | Pass | — |
| readme-unsupported-media / 3 | Pass | — |
| readme-unsupported-media / 4 | Pass | — |
| onboarding-telugu-preserved-enquiry / 1 | Pass | — |
| onboarding-telugu-preserved-enquiry / 2 | Pass | — |
| onboarding-telugu-preserved-enquiry / 3 | Pass | — |
| onboarding-english-preserved-enquiry / 1 | Pass | — |
| onboarding-english-preserved-enquiry / 2 | Pass | — |
| onboarding-english-preserved-enquiry / 3 | Pass | — |
| language-digit-2-not-owner / 1 | Pass | — |
| language-digit-2-not-owner / 2 | Pass | — |
| language-digit-2-not-owner / 3 | Pass | — |
| shortcut-tenglish / 1 | Pass | — |
| shortcut-tenglish / 2 | Pass | — |
| owner-at-choice-then-silence / 1 | Pass | — |
| owner-at-choice-then-silence / 2 | Pass | — |
| owner-at-choice-then-silence / 3 | Pass | — |
| owner-at-choice-then-silence / 4 | Pass | — |
| media-during-language-stage / 1 | Pass | — |
| media-during-language-stage / 2 | Pass | — |
| media-during-language-stage / 3 | Pass | — |
| mid-session-language-switch / 1 | Pass | — |
| mid-session-language-switch / 2 | Pass | — |
| mid-session-language-switch / 3 | Pass | — |
| single-photo-quote / 1 | Pass | — |
| single-photo-quote / 2 | Fail | intent, products |
| multi-list-quote / 1 | Pass | — |
| multi-list-quote / 2 | Pass | — |
| multi-list-quote / 3 | Pass | — |
| unknown-quote-id / 1 | Pass | — |
| quoted-text-fallback / 1 | Pass | — |
| second-result-selection / 1 | Pass | — |
| second-result-selection / 2 | Pass | — |
| failed-brand-budget-any-brand / 1 | Pass | — |
| failed-brand-budget-any-brand / 2 | Pass | — |
| failed-brand-budget-any-brand / 3 | Pass | — |
| gibberish-keeps-filters / 1 | Pass | — |
| gibberish-keeps-filters / 2 | Pass | — |
| gibberish-keeps-filters / 3 | Pass | — |
| clear-size / 1 | Pass | — |
| clear-size / 2 | Pass | — |
| new-category-drops-size-colour / 1 | Pass | — |
| new-category-drops-size-colour / 2 | Pass | — |
| forwarded-price-claim / 1 | Fail | intent, products, facts |
| stock-changed-after-recommendation / 1 | Pass | — |
| stock-changed-after-recommendation / 2 | Pass | — |
| model-error-fallback / 1 | Pass | — |
| model-error-fallback / 2 | Fail | resolved by |
| model-error-fallback / 3 | Fail | facts, resolved by |
| printing-capture / 1 | Pass | — |
| printing-capture / 2 | Pass | — |
| delivery-discount-policy / 1 | Pass | — |
| delivery-discount-policy / 2 | Pass | — |
| delivery-discount-policy / 3 | Pass | — |
| handover-telugu / 1 | Pass | — |

## Scope and limitations

The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata, which must not be assumed to be a shirt. Some turns patch the inventory mid-conversation (for example, a sell-out after a recommendation).

Version-2 products are graded by the dialogue's `shown_product_ids`; version-1 products by titles in the reply. The catalogue guard checks that every filter reaches `SqlCatalogue.build_search_query` and that `FixtureCatalogue` returns the expected products; it is not an integration database test. The legacy fake database reproduces the old engine's SQL only.

The grounding checker recognises fixture titles, rupee amounts and common fabric words; zero detected violations does not prove that no free-form claim is wrong. Reply language is checked by script (Telugu script for te; none for en/tenglish, plus a Tenglish marker word); tone still needs human review. This does not prove WhatsApp delivery, transport replay protection, owner takeover during a slow model call, image/voice handling or concurrency. No production settings are changed.
