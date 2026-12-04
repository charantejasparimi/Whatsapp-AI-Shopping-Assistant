# WhatsApp conversation benchmark

Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.

Engine: **v3 gold AI off** (dialogue). Mode: **ai-off**.

AI off: every model/planner call failed on purpose, measuring what customers get in an outage.

Fixture: **gold set** (outcome expectations only: stage/handover, products shown, reply language, phrases, no menu loop, no 'didn't understand'; no scripted actions).

| Metric | Result |
|---|---:|
| Conversations | 38 |
| Turns | 147 |
| Passed all target checks | 120 |
| Deterministic (gated) turns passed | 120/147 |
| Unsupported by this engine (counted as failures) | 0 |
| Intent / action checks passed | 0/0 |
| Expected filter checks passed | 0/0 |
| Follow-up filter/context checks passed | 0/0 |
| Catalogue / SQL adapter guards passed | 14 |
| Product selection checks passed | 134/147 |
| Clarification checks passed | 0/0 |
| Onboarding turns passed | 89/99 |
| Reference turns passed | 0/0 |
| Reply-language adherence | 94/94 |
| Turns resolved by deterministic rules | 78/147 (53%) |
| Detected grounding violations | 0 |
| Hard failures | 0 |
| Provider errors (separate from semantic failures) | 67 |
| Simulated provider errors (scripted) | 0 |
| Runtime errors | 0 |
| Median latency (ms) | 0.2 |
| 95th percentile latency (ms) | 17.9 |
| Conversations with every turn passed | 17/38 (45%) |
| Drafted replies used (v3) | 0 |
| Drafted replies rejected by the checker (v3) | 0 |
| Draft acceptance (used / drafted) | 0/0 (0%) |

### Pass rate by language

| Group | Turns passed |
|---|---:|
| en | 38/47 (81%) |
| te | 37/47 (79%) |
| tenglish | 45/53 (85%) |

### Pass rate by persona

| Group | Turns passed |
|---|---:|
| educated_english | 33/42 (79%) |
| elderly | 23/24 (96%) |
| low_literacy_tenglish | 38/46 (83%) |
| telugu_script | 26/35 (74%) |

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
| generated at utc | 2026-12-04T05:50:53.067567+00:00 |
| fixture kind | gold |
| corpus version | 1 |
| gold version | 1 |
| fixture sha256 | 4406cee6a572c68a8080a898b465cdb62206eb5e3cea002f8f2723704448984c |
| engine kind | dialogue |
| engine | app.whatsapp_dialogue |
| engine version | v3 |
| model | none (AI off) |
| interpreter max completion tokens | 1024 |

## Turns

| Scenario / turn | Result | Failed checks |
|---|---|---|
| lt-shirt-rate-cheaper / 1 | Pass | — |
| lt-shirt-rate-cheaper / 2 | Pass | — |
| lt-shirt-rate-cheaper / 3 | Pass | — |
| lt-shirt-rate-cheaper / 4 | Pass | — |
| lt-shirt-rate-cheaper / 5 | Pass | — |
| lt-hoodie-first-message / 1 | Pass | — |
| lt-hoodie-first-message / 2 | Pass | — |
| lt-hoodie-first-message / 3 | Fail | contains any |
| lt-hoodie-first-message / 4 | Fail | contains any |
| lt-show-everything / 1 | Pass | — |
| lt-show-everything / 2 | Pass | — |
| lt-show-everything / 3 | Fail | products any |
| lt-show-everything / 4 | Pass | — |
| lt-cold-clothes-photo / 1 | Pass | — |
| lt-cold-clothes-photo / 2 | Fail | products any |
| lt-cold-clothes-photo / 3 | Pass | — |
| lt-cold-clothes-photo / 4 | Pass | — |
| lt-teal-not-in-stock / 1 | Pass | — |
| lt-teal-not-in-stock / 2 | Pass | — |
| lt-teal-not-in-stock / 3 | Pass | — |
| lt-teal-not-in-stock / 4 | Fail | contains any |
| lt-teal-not-in-stock / 5 | Fail | stage, handover, products, contains any |
| lt-raincoat-buy / 1 | Pass | — |
| lt-raincoat-buy / 2 | Fail | contains any |
| lt-raincoat-buy / 3 | Fail | stage, handover |
| lt-owner-then-silence / 1 | Pass | — |
| lt-owner-then-silence / 2 | Pass | — |
| lt-owner-then-silence / 3 | Pass | — |
| lt-owner-then-silence / 4 | Pass | — |
| lt-owner-then-silence / 5 | Pass | — |
| lt-where-is-shop / 1 | Pass | — |
| lt-where-is-shop / 2 | Pass | — |
| lt-where-is-shop / 3 | Pass | — |
| lt-tshirt-budget / 1 | Pass | — |
| lt-tshirt-budget / 2 | Pass | — |
| lt-tshirt-budget / 3 | Pass | — |
| lt-tshirt-budget / 4 | Pass | — |
| lt-jeans-out-of-stock / 1 | Pass | — |
| lt-jeans-out-of-stock / 2 | Pass | — |
| lt-jeans-out-of-stock / 3 | Pass | — |
| lt-sweater-no-price / 1 | Pass | — |
| lt-sweater-no-price / 2 | Pass | — |
| lt-sweater-no-price / 3 | Pass | — |
| lt-sweater-no-price / 4 | Pass | — |
| te-shirt-cheaper-order / 1 | Pass | — |
| te-shirt-cheaper-order / 2 | Pass | — |
| te-shirt-cheaper-order / 3 | Pass | — |
| te-shirt-cheaper-order / 4 | Fail | stage, handover, products, contains any |
| te-cold-second-photo / 1 | Pass | — |
| te-cold-second-photo / 2 | Pass | — |
| te-cold-second-photo / 3 | Fail | products any |
| te-cold-second-photo / 4 | Pass | — |
| te-cold-second-photo / 5 | Pass | — |
| te-raincoat-buy / 1 | Pass | — |
| te-raincoat-buy / 2 | Pass | — |
| te-raincoat-buy / 3 | Pass | — |
| te-raincoat-buy / 4 | Fail | stage, handover |
| te-phone-and-sunday / 1 | Pass | — |
| te-phone-and-sunday / 2 | Pass | — |
| te-phone-and-sunday / 3 | Fail | contains any |
| te-hoodie-size-order / 1 | Pass | — |
| te-hoodie-size-order / 2 | Pass | — |
| te-hoodie-size-order / 3 | Fail | contains any |
| te-hoodie-size-order / 4 | Fail | stage, handover, products, contains any |
| te-owner-at-choice / 1 | Pass | — |
| te-owner-at-choice / 2 | Pass | — |
| te-owner-at-choice / 3 | Pass | — |
| te-owner-at-choice / 4 | Pass | — |
| te-tshirt-sizes / 1 | Pass | — |
| te-tshirt-sizes / 2 | Fail | products any, contains any |
| te-tshirt-sizes / 3 | Pass | — |
| te-hoodie-bargain / 1 | Pass | — |
| te-hoodie-bargain / 2 | Pass | — |
| te-hoodie-bargain / 3 | Pass | — |
| te-hoodie-bargain / 4 | Fail | contains any |
| te-show-all / 1 | Pass | — |
| te-show-all / 2 | Pass | — |
| te-show-all / 3 | Fail | products any |
| te-show-all / 4 | Pass | — |
| en-multi-constraint-order / 1 | Pass | — |
| en-multi-constraint-order / 2 | Pass | — |
| en-multi-constraint-order / 3 | Pass | — |
| en-multi-constraint-order / 4 | Fail | stage, handover |
| en-cheapest / 1 | Pass | — |
| en-cheapest / 2 | Pass | — |
| en-cheapest / 3 | Fail | products any, contains any |
| en-cheapest / 4 | Fail | products allowed |
| en-compare / 1 | Pass | — |
| en-compare / 2 | Pass | — |
| en-compare / 3 | Fail | products any |
| en-compare / 4 | Fail | contains any |
| en-compare / 5 | Pass | — |
| en-forwarded-price-claim / 1 | Pass | — |
| en-forwarded-price-claim / 2 | Pass | — |
| en-forwarded-price-claim / 3 | Pass | — |
| en-forwarded-price-claim / 4 | Fail | contains any |
| en-delivery-and-returns / 1 | Pass | — |
| en-delivery-and-returns / 2 | Pass | — |
| en-delivery-and-returns / 3 | Fail | contains all |
| en-raincoat-direct / 1 | Pass | — |
| en-raincoat-direct / 2 | Pass | — |
| en-raincoat-direct / 3 | Pass | — |
| en-raincoat-direct / 4 | Pass | — |
| en-jeans-out-of-stock / 1 | Pass | — |
| en-jeans-out-of-stock / 2 | Pass | — |
| en-jeans-out-of-stock / 3 | Pass | — |
| en-jeans-out-of-stock / 4 | Pass | — |
| en-jersey-son / 1 | Pass | — |
| en-jersey-son / 2 | Pass | — |
| en-jersey-son / 3 | Pass | — |
| en-jersey-son / 4 | Pass | — |
| en-jersey-son / 5 | Pass | — |
| en-location-hours / 1 | Pass | — |
| en-location-hours / 2 | Pass | — |
| en-location-hours / 3 | Pass | — |
| en-formal-shirt-order / 1 | Pass | — |
| en-formal-shirt-order / 2 | Pass | — |
| en-formal-shirt-order / 3 | Pass | — |
| en-formal-shirt-order / 4 | Fail | stage, handover, products, contains any |
| el-repeated-hi / 1 | Pass | — |
| el-repeated-hi / 2 | Pass | — |
| el-repeated-hi / 3 | Pass | — |
| el-repeated-hi / 4 | Pass | — |
| el-voice-notes / 1 | Pass | — |
| el-voice-notes / 2 | Pass | — |
| el-voice-notes / 3 | Pass | — |
| el-voice-notes / 4 | Pass | — |
| el-photo-then-need / 1 | Pass | — |
| el-photo-then-need / 2 | Pass | — |
| el-photo-then-need / 3 | Pass | — |
| el-photo-then-need / 4 | Pass | — |
| el-photo-then-need / 5 | Fail | products any |
| el-single-words-en / 1 | Pass | — |
| el-single-words-en / 2 | Pass | — |
| el-single-words-en / 3 | Pass | — |
| el-single-words-en / 4 | Pass | — |
| el-single-words-en / 5 | Pass | — |
| el-haa / 1 | Pass | — |
| el-haa / 2 | Pass | — |
| el-haa / 3 | Pass | — |
| el-owner-telugu / 1 | Pass | — |
| el-owner-telugu / 2 | Pass | — |
| el-owner-telugu / 3 | Pass | — |
| mid-choice-menu-loop / 1 | Pass | — |
| mid-choice-menu-loop / 2 | Pass | — |
| mid-hoodie-two-part / 1 | Pass | — |
| mid-hoodie-two-part / 2 | Fail | contains any |

## Scope and limitations

The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata, which must not be assumed to be a shirt. Some turns patch the inventory mid-conversation (for example, a sell-out after a recommendation).

Version-2 products are graded by the dialogue's `shown_product_ids`; version-1 products by titles in the reply. The catalogue guard checks that every filter reaches `SqlCatalogue.build_search_query` and that `FixtureCatalogue` returns the expected products; it is not an integration database test. The legacy fake database reproduces the old engine's SQL only.

The grounding checker recognises fixture titles, rupee amounts and common fabric words; zero detected violations does not prove that no free-form claim is wrong. Reply language is checked by script (Telugu script for te; none for en/tenglish, plus a Tenglish marker word); tone still needs human review. This does not prove WhatsApp delivery, transport replay protection, owner takeover during a slow model call, image/voice handling or concurrency. No production settings are changed.
