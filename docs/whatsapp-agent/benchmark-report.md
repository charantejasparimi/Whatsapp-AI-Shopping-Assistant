# WhatsApp conversation benchmark

Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.

Engine: **current engine live AI baseline**. Mode: **live-ai**.

The configured cloud AI extractor processed synthetic text. Product results came from fixed synthetic inventory.

| Metric | Result |
|---|---:|
| Conversations | 16 |
| Turns | 32 |
| Passed all target checks | 3 |
| Intent classification / offline schema support | 7 |
| Expected filter checks passed | 3/15 |
| Follow-up filter/context checks passed | 1/7 |
| Synthetic SQL adapter guards passed | 6 |
| Product selection checks passed | 21 |
| Clarification checks passed | 0/2 |
| Detected grounding violations | 0 |
| Runtime errors | 0 |
| Median latency (ms) | 152.55 |
| 95th percentile latency (ms) | 1043.41 |

## Target checks and known gaps

These fixtures describe desired behaviour, including detail references, greetings, clarification and brand reset. Failures are known gaps in the current implementation, not a claim that these features have been completed.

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
| brand-reset / 2 | Fail | intent, filters, products |
| clarification / 1 | Fail | intent, clarification |
| clarification / 2 | Fail | intent, filters, products |
| greeting-thanks / 1 | Fail | intent |
| greeting-thanks / 2 | Fail | intent |
| no-invented-stock / 1 | Fail | intent, filters |
| no-invented-stock / 2 | Fail | intent, filters |
| printing-wedding / 1 | Fail | intent |
| printing-wedding / 2 | Fail | intent |
| handover / 1 | Fail | intent, handover |
| handover / 2 | Fail | intent, handover |
| quoted-reference / 1 | Fail | intent, products |
| quoted-reference / 2 | Fail | intent, products, facts |
| quoted-reference / 3 | Fail | intent, clarification |
| explicit-quote / 1 | Fail | intent, products, facts |
| unknown-facts / 1 | Fail | intent, products |
| unknown-facts / 2 | Fail | intent, products |
| unrelated-and-return / 1 | Fail | intent |
| unrelated-and-return / 2 | Fail | intent, filters, products |
| archived-exclusion / 1 | Fail | intent, filters, products |
| archived-exclusion / 2 | Fail | intent, filters |
| missing-metadata / 1 | Fail | intent, filters |

## Scope and limitations

The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata. It must not be assumed to be a shirt. Exact titles identify displayed products. Numeric rupee prices must match displayed products. Zero quantity and archived products must not be advertised as available.

The fake database reproduces the current SQL filters and result ordering; it is not an integration database test. Future engine SQL changes must update the adapter or use injected catalogue functions before results are trusted. Intent accuracy in offline mode is not AI accuracy. Live-AI results depend on the configured model and can vary.

The grounding checker recognizes known fixture titles and rupee prices; zero detected violations does not prove the absence of every possible free-form hallucinated claim. Language-choice onboarding and Telugu/Tenglish output tone need manual evaluation and are not graded here. This does not prove WhatsApp delivery, history sync, transport replay protection, menu/session transitions, owner takeover cancellation, image/voice handling or concurrency. Test those separately. No production settings are changed.

## Additional measured run

Mode: **offline-fixture-intent**; engine: **current engine baseline**. This compares benchmark modes, not an implemented before/after improvement.

| Metric | Additional run |
|---|---:|
| conversations | 16 |
| turns | 32 |
| passed | 18 |
| intent passed | 22 |
| filter passed | 11/15 |
| context passed | 6/7 |
| adapter guards passed | 6 |
| products passed | 25 |
| clarify passed | 0/2 |
| detected grounding violations | 0 |
| errors | 0 |
| latency p50 ms | 21.24 |
| latency p95 ms | 31.9 |
