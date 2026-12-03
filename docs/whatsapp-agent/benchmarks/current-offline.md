# WhatsApp conversation benchmark

Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.

Engine: **current offline baseline**. Mode: **offline-fixture-intent**.

Fixture intents are injected. Offline mode measures schema support, search, context and rendering; it does not measure actual AI intent quality.

| Metric | Result |
|---|---:|
| Conversations | 16 |
| Turns | 32 |
| Passed all target checks | 18 |
| Intent classification / offline schema support | 22 |
| Expected filter checks passed | 11/15 |
| Follow-up filter/context checks passed | 6/7 |
| Synthetic SQL adapter guards passed | 6 |
| Product selection checks passed | 25 |
| Clarification checks passed | 0/2 |
| Detected grounding violations | 0 |
| Runtime errors | 0 |
| Median latency (ms) | 4.2 |
| 95th percentile latency (ms) | 6.67 |

Intent, product-selection and all-target counts use all turns as the denominator. Filter and follow-up context ratios include only applicable turns; clarification uses only the two clarification targets. Latency measures the complete shopping-reply call, including extraction in live-AI mode.

## Run metadata

| Field | Value |
|---|---|
| generated at utc | 2026-12-03T18:28:58.296850+00:00 |
| fixture sha256 | 937997dd517d0f30473b70056cac5ed18f51b6111f4794e42b9e21f53da6aa27 |
| model | None |
| extractor max completion tokens | None |

## Target checks and known gaps

These fixtures describe desired behaviour, including detail references, greetings, clarification and brand reset. Failures are known gaps in the current implementation, not a claim that these features have been completed.

| Scenario / turn | Result | Failed checks |
|---|---|---|
| hoodie-refinement / 1 | Fail | filters |
| hoodie-refinement / 2 | Fail | filters |
| shirt-details / 1 | Pass | — |
| shirt-details / 2 | Fail | intent, products, facts |
| shirt-details / 3 | Fail | intent, products, facts |
| telugu-refinement / 1 | Pass | — |
| telugu-refinement / 2 | Pass | — |
| transliterated-raincoat / 1 | Pass | — |
| transliterated-raincoat / 2 | Fail | intent, products, facts |
| brand-reset / 1 | Fail | filters |
| brand-reset / 2 | Pass | — |
| clarification / 1 | Fail | intent, clarification |
| clarification / 2 | Pass | — |
| greeting-thanks / 1 | Fail | intent |
| greeting-thanks / 2 | Fail | intent |
| no-invented-stock / 1 | Pass | — |
| no-invented-stock / 2 | Pass | — |
| printing-wedding / 1 | Pass | — |
| printing-wedding / 2 | Pass | — |
| handover / 1 | Pass | — |
| handover / 2 | Pass | — |
| quoted-reference / 1 | Pass | — |
| quoted-reference / 2 | Fail | intent, products, facts |
| quoted-reference / 3 | Fail | intent, clarification |
| explicit-quote / 1 | Fail | intent, products, facts |
| unknown-facts / 1 | Pass | — |
| unknown-facts / 2 | Fail | intent, products |
| unrelated-and-return / 1 | Pass | — |
| unrelated-and-return / 2 | Pass | — |
| archived-exclusion / 1 | Pass | — |
| archived-exclusion / 2 | Pass | — |
| missing-metadata / 1 | Fail | filters, products |

## Scope and limitations

The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata. It must not be assumed to be a shirt. Exact titles identify displayed products. Numeric rupee prices must match displayed products. Zero quantity and archived products must not be advertised as available.

The fake database reproduces the current SQL filters and result ordering; it is not an integration database test. Future engine SQL changes must update the adapter or use injected catalogue functions before results are trusted. Intent accuracy in offline mode is not AI accuracy. Live-AI results depend on the configured model and can vary.

The grounding checker recognizes known fixture titles and rupee prices; zero detected violations does not prove the absence of every possible free-form hallucinated claim. Language-choice onboarding and Telugu/Tenglish output tone need manual evaluation and are not graded here. This does not prove WhatsApp delivery, history sync, transport replay protection, menu/session transitions, owner takeover cancellation, image/voice handling or concurrency. Test those separately. No production settings are changed.
