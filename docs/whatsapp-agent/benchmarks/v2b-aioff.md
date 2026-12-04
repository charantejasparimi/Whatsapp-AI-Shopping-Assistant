# WhatsApp conversation benchmark

Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.

Engine: **current v2, AI off (fallback only)** (dialogue). Mode: **live-ai**.

The configured cloud AI interpreted synthetic text. Product results came from fixed synthetic inventory.

| Metric | Result |
|---|---:|
| Conversations | 42 |
| Turns | 98 |
| Passed all target checks | 60 |
| Deterministic (gated) turns passed | 60/98 |
| Unsupported by this engine (counted as failures) | 0 |
| Intent / action checks passed | 54/71 |
| Expected filter checks passed | 7/25 |
| Follow-up filter/context checks passed | 5/15 |
| Catalogue / SQL adapter guards passed | 14 |
| Product selection checks passed | 80/97 |
| Clarification checks passed | 1/5 |
| Onboarding turns passed | 22/26 |
| Reference turns passed | 12/20 |
| Reply-language adherence | 19/19 |
| Turns resolved by deterministic rules | 31/98 (32%) |
| Detected grounding violations | 0 |
| Hard failures | 1 |
| Provider errors (separate from semantic failures) | 65 |
| Simulated provider errors (scripted) | 0 |
| Runtime errors | 0 |
| Median latency (ms) | 24.53 |
| 95th percentile latency (ms) | 65.96 |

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
| unknown reference resolved | 1 |
| invented missing fact | 0 |

Hard failures: a ₹ amount or catalogue title not backed by the shown/option products (customer budgets are allowed), a shown search result over budget or outside the requested filters, an unavailable product advertised, a reply after a handover, a product resolved from an unknown or foreign reference, or a fabric stated that no shown product records.

## Run metadata

| Field | Value |
|---|---|
| generated at utc | 2026-12-04T05:22:25.626020+00:00 |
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
| hoodie-refinement / 2 | Fail | intent, filters |
| shirt-details / 1 | Fail | filters |
| shirt-details / 2 | Pass | — |
| shirt-details / 3 | Fail | intent, products, facts |
| telugu-refinement / 1 | Fail | filters |
| telugu-refinement / 2 | Fail | filters |
| transliterated-raincoat / 1 | Pass | — |
| transliterated-raincoat / 2 | Pass | — |
| brand-reset / 1 | Fail | filters |
| brand-reset / 2 | Fail | filters |
| clarification / 1 | Fail | clarification |
| clarification / 2 | Fail | intent, products, filters |
| greeting-thanks / 1 | Pass | — |
| greeting-thanks / 2 | Pass | — |
| no-invented-stock / 1 | Pass | — |
| no-invented-stock / 2 | Fail | filters |
| printing-wedding / 1 | Fail | intent, products, facts |
| printing-wedding / 2 | Fail | intent, facts |
| handover / 1 | Pass | — |
| handover / 2 | Pass | — |
| quoted-reference / 1 | Pass | — |
| quoted-reference / 2 | Pass | — |
| quoted-reference / 3 | Pass | — |
| explicit-quote / 1 | Pass | — |
| unknown-facts / 1 | Pass | — |
| unknown-facts / 2 | Pass | — |
| unrelated-and-return / 1 | Fail | intent |
| unrelated-and-return / 2 | Fail | filters |
| archived-exclusion / 1 | Fail | filters |
| archived-exclusion / 2 | Fail | intent, filters |
| missing-metadata / 1 | Fail | products, filters |
| readme-english-onboarding / 1 | Pass | — |
| readme-english-onboarding / 2 | Pass | — |
| readme-english-onboarding / 3 | Fail | filters |
| readme-english-onboarding / 4 | Pass | — |
| readme-english-onboarding / 5 | Pass | — |
| readme-tenglish-onboarding / 1 | Pass | — |
| readme-tenglish-onboarding / 2 | Pass | — |
| readme-tenglish-onboarding / 3 | Pass | — |
| readme-ambiguous-reference / 1 | Fail | clarification, options |
| readme-ambiguous-reference / 2 | Fail | intent, products, facts |
| readme-unsupported-media / 1 | Pass | — |
| readme-unsupported-media / 2 | Pass | — |
| readme-unsupported-media / 3 | Pass | — |
| readme-unsupported-media / 4 | Pass | — |
| onboarding-telugu-preserved-enquiry / 1 | Pass | — |
| onboarding-telugu-preserved-enquiry / 2 | Fail | products, stage |
| onboarding-telugu-preserved-enquiry / 3 | Fail | filters |
| onboarding-english-preserved-enquiry / 1 | Pass | — |
| onboarding-english-preserved-enquiry / 2 | Fail | products, stage |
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
| single-photo-quote / 1 | Fail | intent, products, filters |
| single-photo-quote / 2 | Fail | intent, products |
| multi-list-quote / 1 | Fail | intent, products |
| multi-list-quote / 2 | Fail | clarification, options |
| multi-list-quote / 3 | Fail | intent, products, facts |
| unknown-quote-id / 1 | Fail | products, state unchanged, unknown_reference_resolved |
| quoted-text-fallback / 1 | Pass | — |
| second-result-selection / 1 | Fail | intent, products |
| second-result-selection / 2 | Fail | intent, products, facts, selected |
| failed-brand-budget-any-brand / 1 | Fail | products, filters |
| failed-brand-budget-any-brand / 2 | Fail | products, filters |
| failed-brand-budget-any-brand / 3 | Pass | — |
| gibberish-keeps-filters / 1 | Pass | — |
| gibberish-keeps-filters / 2 | Fail | clarification |
| gibberish-keeps-filters / 3 | Pass | — |
| clear-size / 1 | Pass | — |
| clear-size / 2 | Pass | — |
| new-category-drops-size-colour / 1 | Pass | — |
| new-category-drops-size-colour / 2 | Pass | — |
| forwarded-price-claim / 1 | Pass | — |
| stock-changed-after-recommendation / 1 | Pass | — |
| stock-changed-after-recommendation / 2 | Pass | — |
| model-error-fallback / 1 | Pass | — |
| model-error-fallback / 2 | Pass | — |
| model-error-fallback / 3 | Pass | — |
| printing-capture / 1 | Fail | intent, products, facts |
| printing-capture / 2 | Fail | intent, facts |
| delivery-discount-policy / 1 | Pass | — |
| delivery-discount-policy / 2 | Fail | intent, facts |
| delivery-discount-policy / 3 | Pass | — |
| handover-telugu / 1 | Pass | — |

## Scope and limitations

The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata, which must not be assumed to be a shirt. Some turns patch the inventory mid-conversation (for example, a sell-out after a recommendation).

Version-2 products are graded by the dialogue's `shown_product_ids`; version-1 products by titles in the reply. The catalogue guard checks that every filter reaches `SqlCatalogue.build_search_query` and that `FixtureCatalogue` returns the expected products; it is not an integration database test. The legacy fake database reproduces the old engine's SQL only.

The grounding checker recognises fixture titles, rupee amounts and common fabric words; zero detected violations does not prove that no free-form claim is wrong. Reply language is checked by script (Telugu script for te; none for en/tenglish, plus a Tenglish marker word); tone still needs human review. This does not prove WhatsApp delivery, transport replay protection, owner takeover during a slow model call, image/voice handling or concurrency. No production settings are changed.
