# WhatsApp conversation benchmark

Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.

Engine: **v3 holdout live (thinking none)** (dialogue). Mode: **live-ai**.

The configured cloud AI interpreted synthetic text. Product results came from fixed synthetic inventory.

Fixture: **gold set** (outcome expectations only: stage/handover, products shown, reply language, phrases, no menu loop, no 'didn't understand'; no scripted actions).

| Metric | Result |
|---|---:|
| Conversations | 32 |
| Turns | 116 |
| Passed all target checks | 101 |
| Deterministic (gated) turns passed | 101/116 |
| Unsupported by this engine (counted as failures) | 0 |
| Intent / action checks passed | 0/0 |
| Expected filter checks passed | 0/0 |
| Follow-up filter/context checks passed | 0/0 |
| Catalogue / SQL adapter guards passed | 14 |
| Product selection checks passed | 87/90 |
| Clarification checks passed | 0/0 |
| Onboarding turns passed | 68/72 |
| Reference turns passed | 0/0 |
| Reply-language adherence | 79/84 |
| Turns resolved by deterministic rules | 44/116 (38%) |
| Detected grounding violations | 6 |
| Hard failures | 7 |
| Provider errors (separate from semantic failures) | 1 |
| Simulated provider errors (scripted) | 0 |
| Runtime errors | 0 |
| Median latency (ms) | 1625.79 |
| 95th percentile latency (ms) | 3372.49 |
| Conversations with every turn passed | 21/32 (66%) |
| Drafted replies used (v3) | 52 |
| Drafted replies rejected by the checker (v3) | 14 |
| Draft acceptance (used / drafted) | 52/66 (79%) |

### Pass rate by language

| Group | Turns passed |
|---|---:|
| en | 37/41 (90%) |
| te | 32/34 (94%) |
| tenglish | 32/41 (78%) |

### Pass rate by persona

| Group | Turns passed |
|---|---:|
| educated_english | 27/30 (90%) |
| elderly | 20/25 (80%) |
| low_literacy_tenglish | 31/37 (84%) |
| telugu_script | 23/24 (96%) |

### Top draft rejection reasons

| Reason | Count |
|---|---:|
| product | 20 |
| price | 10 |
| size | 7 |
| colour | 7 |
| fabric | 3 |

Ratios use only the turns where the check applies; `passed` uses all turns. Turns the engine cannot run (onboarding stages, quotes, forwarded or stock-change inputs for the version-1 engine) are counted as failures, not dropped. Provider errors are counted apart from semantic failures; scripted (simulated) provider errors are not provider errors.

### Hard failures

| Kind | Count |
|---|---:|
| unbacked price | 3 |
| unbacked title | 3 |
| budget exceeded | 0 |
| constraint violated | 0 |
| unavailable advertised | 0 |
| reply after handover | 0 |
| unknown reference resolved | 0 |
| invented missing fact | 1 |

Hard failures: a ₹ amount or catalogue title not backed by the shown/option products (customer budgets are allowed), a shown search result over budget or outside the requested filters, an unavailable product advertised, a reply after a handover, a product resolved from an unknown or foreign reference, or a fabric stated that no shown product records.

## Run metadata

| Field | Value |
|---|---|
| generated at utc | 2026-12-04T06:05:15.733143+00:00 |
| fixture kind | gold |
| corpus version | 1 |
| gold version | 1 |
| fixture sha256 | 4fa6ec653aae639c0d713a5ec0b9a741d63546a0ba7e52d57e0617c41cbf39c2 |
| engine kind | dialogue |
| engine | app.whatsapp_dialogue |
| engine version | v3 |
| model | openai/gpt-oss-120b (primary: isoquant) |
| interpreter max completion tokens | 1024 |

## Turns

| Scenario / turn | Result | Failed checks |
|---|---|---|
| holdout-01 / 1 | Pass | — |
| holdout-01 / 2 | Pass | — |
| holdout-01 / 3 | Pass | — |
| holdout-01 / 4 | Pass | — |
| holdout-02 / 1 | Pass | — |
| holdout-02 / 2 | Pass | — |
| holdout-02 / 3 | Pass | — |
| holdout-02 / 4 | Pass | — |
| holdout-03 / 1 | Pass | — |
| holdout-03 / 2 | Pass | — |
| holdout-03 / 3 | Fail | contains all |
| holdout-04 / 1 | Pass | — |
| holdout-04 / 2 | Pass | — |
| holdout-04 / 3 | Pass | — |
| holdout-04 / 4 | Pass | — |
| holdout-05 / 1 | Pass | — |
| holdout-05 / 2 | Pass | — |
| holdout-05 / 3 | Pass | — |
| holdout-06 / 1 | Pass | — |
| holdout-06 / 2 | Pass | — |
| holdout-06 / 3 | Pass | — |
| holdout-06 / 4 | Pass | — |
| holdout-07 / 1 | Pass | — |
| holdout-07 / 2 | Fail | language |
| holdout-07 / 3 | Fail | reply language |
| holdout-07 / 4 | Fail | unbacked_price, unbacked_title |
| holdout-08 / 1 | Pass | — |
| holdout-08 / 2 | Pass | — |
| holdout-08 / 3 | Pass | — |
| holdout-08 / 4 | Pass | — |
| holdout-09 / 1 | Pass | — |
| holdout-09 / 2 | Pass | — |
| holdout-09 / 3 | Pass | — |
| holdout-09 / 4 | Pass | — |
| holdout-10 / 1 | Pass | — |
| holdout-10 / 2 | Pass | — |
| holdout-10 / 3 | Pass | — |
| holdout-10 / 4 | Fail | contains any |
| holdout-11 / 1 | Pass | — |
| holdout-11 / 2 | Pass | — |
| holdout-11 / 3 | Pass | — |
| holdout-11 / 4 | Pass | — |
| holdout-12 / 1 | Pass | — |
| holdout-12 / 2 | Pass | — |
| holdout-12 / 3 | Pass | — |
| holdout-13 / 1 | Pass | — |
| holdout-13 / 2 | Pass | — |
| holdout-13 / 3 | Pass | — |
| holdout-13 / 4 | Pass | — |
| holdout-13 / 5 | Pass | — |
| holdout-14 / 1 | Pass | — |
| holdout-14 / 2 | Pass | — |
| holdout-14 / 3 | Pass | — |
| holdout-15 / 1 | Pass | — |
| holdout-15 / 2 | Pass | — |
| holdout-15 / 3 | Fail | products |
| holdout-15 / 4 | Pass | — |
| holdout-16 / 1 | Pass | — |
| holdout-16 / 2 | Pass | — |
| holdout-16 / 3 | Pass | — |
| holdout-16 / 4 | Fail | reply language |
| holdout-17 / 1 | Pass | — |
| holdout-17 / 2 | Pass | — |
| holdout-17 / 3 | Pass | — |
| holdout-17 / 4 | Pass | — |
| holdout-18 / 1 | Pass | — |
| holdout-18 / 2 | Pass | — |
| holdout-18 / 3 | Pass | — |
| holdout-19 / 1 | Pass | — |
| holdout-19 / 2 | Pass | — |
| holdout-19 / 3 | Pass | — |
| holdout-20 / 1 | Pass | — |
| holdout-20 / 2 | Pass | — |
| holdout-20 / 3 | Fail | products allowed |
| holdout-20 / 4 | Pass | — |
| holdout-21 / 1 | Pass | — |
| holdout-21 / 2 | Pass | — |
| holdout-21 / 3 | Pass | — |
| holdout-22 / 1 | Pass | — |
| holdout-22 / 2 | Pass | — |
| holdout-22 / 3 | Pass | — |
| holdout-22 / 4 | Pass | — |
| holdout-23 / 1 | Pass | — |
| holdout-23 / 2 | Pass | — |
| holdout-23 / 3 | Pass | — |
| holdout-24 / 1 | Pass | — |
| holdout-24 / 2 | Pass | — |
| holdout-24 / 3 | Pass | — |
| holdout-24 / 4 | Pass | — |
| holdout-25 / 1 | Pass | — |
| holdout-25 / 2 | Pass | — |
| holdout-25 / 3 | Fail | unbacked_price, unbacked_title |
| holdout-26 / 1 | Pass | — |
| holdout-26 / 2 | Fail | language, reply language |
| holdout-26 / 3 | Fail | reply language |
| holdout-26 / 4 | Fail | reply language, products allowed |
| holdout-27 / 1 | Pass | — |
| holdout-27 / 2 | Pass | — |
| holdout-27 / 3 | Pass | — |
| holdout-27 / 4 | Pass | — |
| holdout-28 / 1 | Pass | — |
| holdout-28 / 2 | Pass | — |
| holdout-28 / 3 | Fail | understood |
| holdout-29 / 1 | Pass | — |
| holdout-29 / 2 | Fail | unbacked_price, unbacked_title, invented_missing_fact |
| holdout-29 / 3 | Pass | — |
| holdout-29 / 4 | Pass | — |
| holdout-30 / 1 | Pass | — |
| holdout-30 / 2 | Pass | — |
| holdout-30 / 3 | Pass | — |
| holdout-31 / 1 | Pass | — |
| holdout-31 / 2 | Pass | — |
| holdout-31 / 3 | Pass | — |
| holdout-32 / 1 | Pass | — |
| holdout-32 / 2 | Fail | understood |
| holdout-32 / 3 | Pass | — |

## Scope and limitations

The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata, which must not be assumed to be a shirt. Some turns patch the inventory mid-conversation (for example, a sell-out after a recommendation).

Version-2 products are graded by the dialogue's `shown_product_ids`; version-1 products by titles in the reply. The catalogue guard checks that every filter reaches `SqlCatalogue.build_search_query` and that `FixtureCatalogue` returns the expected products; it is not an integration database test. The legacy fake database reproduces the old engine's SQL only.

The grounding checker recognises fixture titles, rupee amounts and common fabric words; zero detected violations does not prove that no free-form claim is wrong. Reply language is checked by script (Telugu script for te; none for en/tenglish, plus a Tenglish marker word); tone still needs human review. This does not prove WhatsApp delivery, transport replay protection, owner takeover during a slow model call, image/voice handling or concurrency. No production settings are changed.
