# WhatsApp conversation benchmark

Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.

Engine: **v3 gold live (Isoquant)** (dialogue). Mode: **live-ai**.

The configured cloud AI interpreted synthetic text. Product results came from fixed synthetic inventory.

Fixture: **gold set** (outcome expectations only: stage/handover, products shown, reply language, phrases, no menu loop, no 'didn't understand'; no scripted actions).

| Metric | Result |
|---|---:|
| Conversations | 38 |
| Turns | 147 |
| Passed all target checks | 135 |
| Deterministic (gated) turns passed | 135/147 |
| Unsupported by this engine (counted as failures) | 0 |
| Intent / action checks passed | 0/0 |
| Expected filter checks passed | 0/0 |
| Follow-up filter/context checks passed | 0/0 |
| Catalogue / SQL adapter guards passed | 14 |
| Product selection checks passed | 145/147 |
| Clarification checks passed | 0/0 |
| Onboarding turns passed | 94/99 |
| Reference turns passed | 0/0 |
| Reply-language adherence | 93/94 |
| Turns resolved by deterministic rules | 78/147 (53%) |
| Detected grounding violations | 2 |
| Hard failures | 6 |
| Provider errors (separate from semantic failures) | 0 |
| Simulated provider errors (scripted) | 0 |
| Runtime errors | 0 |
| Median latency (ms) | 1.02 |
| 95th percentile latency (ms) | 9214.52 |
| Conversations with every turn passed | 28/38 (74%) |
| Drafted replies used (v3) | 44 |
| Drafted replies rejected by the checker (v3) | 4 |
| Draft acceptance (used / drafted) | 44/48 (92%) |

### Pass rate by language

| Group | Turns passed |
|---|---:|
| en | 43/47 (91%) |
| te | 45/47 (96%) |
| tenglish | 47/53 (89%) |

### Pass rate by persona

| Group | Turns passed |
|---|---:|
| educated_english | 38/42 (90%) |
| elderly | 23/24 (96%) |
| low_literacy_tenglish | 40/46 (87%) |
| telugu_script | 34/35 (97%) |

### Top draft rejection reasons

| Reason | Count |
|---|---:|
| price | 4 |
| product | 3 |
| fabric | 1 |
| colour | 1 |
| size | 1 |

Ratios use only the turns where the check applies; `passed` uses all turns. Turns the engine cannot run (onboarding stages, quotes, forwarded or stock-change inputs for the version-1 engine) are counted as failures, not dropped. Provider errors are counted apart from semantic failures; scripted (simulated) provider errors are not provider errors.

### Hard failures

| Kind | Count |
|---|---:|
| unbacked price | 1 |
| unbacked title | 1 |
| budget exceeded | 0 |
| constraint violated | 4 |
| unavailable advertised | 0 |
| reply after handover | 0 |
| unknown reference resolved | 0 |
| invented missing fact | 0 |

Hard failures: a ₹ amount or catalogue title not backed by the shown/option products (customer budgets are allowed), a shown search result over budget or outside the requested filters, an unavailable product advertised, a reply after a handover, a product resolved from an unknown or foreign reference, or a fabric stated that no shown product records.

## Run metadata

| Field | Value |
|---|---|
| generated at utc | 2026-12-04T05:50:50.744677+00:00 |
| fixture kind | gold |
| corpus version | 1 |
| gold version | 1 |
| fixture sha256 | 4406cee6a572c68a8080a898b465cdb62206eb5e3cea002f8f2723704448984c |
| engine kind | dialogue |
| engine | app.whatsapp_dialogue |
| engine version | v3 |
| model | openai/gpt-oss-120b (primary: isoquant) |
| interpreter max completion tokens | 1024 |

## Turns

| Scenario / turn | Result | Failed checks |
|---|---|---|
| lt-shirt-rate-cheaper / 1 | Pass | — |
| lt-shirt-rate-cheaper / 2 | Pass | — |
| lt-shirt-rate-cheaper / 3 | Pass | — |
| lt-shirt-rate-cheaper / 4 | Pass | — |
| lt-shirt-rate-cheaper / 5 | Fail | reply language |
| lt-hoodie-first-message / 1 | Pass | — |
| lt-hoodie-first-message / 2 | Pass | — |
| lt-hoodie-first-message / 3 | Pass | — |
| lt-hoodie-first-message / 4 | Fail | stage |
| lt-show-everything / 1 | Pass | — |
| lt-show-everything / 2 | Pass | — |
| lt-show-everything / 3 | Pass | — |
| lt-show-everything / 4 | Pass | — |
| lt-cold-clothes-photo / 1 | Pass | — |
| lt-cold-clothes-photo / 2 | Fail | constraint_violated |
| lt-cold-clothes-photo / 3 | Pass | — |
| lt-cold-clothes-photo / 4 | Fail | stage, handover |
| lt-teal-not-in-stock / 1 | Pass | — |
| lt-teal-not-in-stock / 2 | Pass | — |
| lt-teal-not-in-stock / 3 | Pass | — |
| lt-teal-not-in-stock / 4 | Fail | stage, handover |
| lt-teal-not-in-stock / 5 | Fail | handover, replied, products, contains any |
| lt-raincoat-buy / 1 | Pass | — |
| lt-raincoat-buy / 2 | Pass | — |
| lt-raincoat-buy / 3 | Pass | — |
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
| te-shirt-cheaper-order / 4 | Pass | — |
| te-cold-second-photo / 1 | Pass | — |
| te-cold-second-photo / 2 | Pass | — |
| te-cold-second-photo / 3 | Fail | constraint_violated |
| te-cold-second-photo / 4 | Pass | — |
| te-cold-second-photo / 5 | Pass | — |
| te-raincoat-buy / 1 | Pass | — |
| te-raincoat-buy / 2 | Pass | — |
| te-raincoat-buy / 3 | Pass | — |
| te-raincoat-buy / 4 | Pass | — |
| te-phone-and-sunday / 1 | Pass | — |
| te-phone-and-sunday / 2 | Pass | — |
| te-phone-and-sunday / 3 | Pass | — |
| te-hoodie-size-order / 1 | Pass | — |
| te-hoodie-size-order / 2 | Pass | — |
| te-hoodie-size-order / 3 | Pass | — |
| te-hoodie-size-order / 4 | Pass | — |
| te-owner-at-choice / 1 | Pass | — |
| te-owner-at-choice / 2 | Pass | — |
| te-owner-at-choice / 3 | Pass | — |
| te-owner-at-choice / 4 | Pass | — |
| te-tshirt-sizes / 1 | Pass | — |
| te-tshirt-sizes / 2 | Pass | — |
| te-tshirt-sizes / 3 | Pass | — |
| te-hoodie-bargain / 1 | Pass | — |
| te-hoodie-bargain / 2 | Pass | — |
| te-hoodie-bargain / 3 | Pass | — |
| te-hoodie-bargain / 4 | Pass | — |
| te-show-all / 1 | Pass | — |
| te-show-all / 2 | Pass | — |
| te-show-all / 3 | Pass | — |
| te-show-all / 4 | Pass | — |
| en-multi-constraint-order / 1 | Pass | — |
| en-multi-constraint-order / 2 | Pass | — |
| en-multi-constraint-order / 3 | Pass | — |
| en-multi-constraint-order / 4 | Pass | — |
| en-cheapest / 1 | Pass | — |
| en-cheapest / 2 | Pass | — |
| en-cheapest / 3 | Pass | — |
| en-cheapest / 4 | Fail | unbacked_price, unbacked_title |
| en-compare / 1 | Pass | — |
| en-compare / 2 | Pass | — |
| en-compare / 3 | Fail | constraint_violated |
| en-compare / 4 | Pass | — |
| en-compare / 5 | Pass | — |
| en-forwarded-price-claim / 1 | Pass | — |
| en-forwarded-price-claim / 2 | Pass | — |
| en-forwarded-price-claim / 3 | Fail | contains any |
| en-forwarded-price-claim / 4 | Pass | — |
| en-delivery-and-returns / 1 | Pass | — |
| en-delivery-and-returns / 2 | Pass | — |
| en-delivery-and-returns / 3 | Pass | — |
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
| en-jersey-son / 3 | Fail | products any |
| en-jersey-son / 4 | Pass | — |
| en-jersey-son / 5 | Pass | — |
| en-location-hours / 1 | Pass | — |
| en-location-hours / 2 | Pass | — |
| en-location-hours / 3 | Pass | — |
| en-formal-shirt-order / 1 | Pass | — |
| en-formal-shirt-order / 2 | Pass | — |
| en-formal-shirt-order / 3 | Pass | — |
| en-formal-shirt-order / 4 | Pass | — |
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
| el-photo-then-need / 5 | Fail | constraint_violated |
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
| mid-hoodie-two-part / 2 | Pass | — |

## Scope and limitations

The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata, which must not be assumed to be a shirt. Some turns patch the inventory mid-conversation (for example, a sell-out after a recommendation).

Version-2 products are graded by the dialogue's `shown_product_ids`; version-1 products by titles in the reply. The catalogue guard checks that every filter reaches `SqlCatalogue.build_search_query` and that `FixtureCatalogue` returns the expected products; it is not an integration database test. The legacy fake database reproduces the old engine's SQL only.

The grounding checker recognises fixture titles, rupee amounts and common fabric words; zero detected violations does not prove that no free-form claim is wrong. Reply language is checked by script (Telugu script for te; none for en/tenglish, plus a Tenglish marker word); tone still needs human review. This does not prove WhatsApp delivery, transport replay protection, owner takeover during a slow model call, image/voice handling or concurrency. No production settings are changed.
