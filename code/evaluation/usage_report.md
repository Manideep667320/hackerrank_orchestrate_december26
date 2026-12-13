# Token Usage and Cost Analysis

- **Run timestamp (UTC):** 2026-12-13T02:53:59Z
- **Input file:** `marketing_requests.csv` (500 requests)
- **Execution duration:** 1121.685s
- **Validation pass rate:** 500/500
- **LLM fallback count:** 1

## Model Breakdown

| Provider / Stage | Model | Calls | Input Tokens | Output Tokens | Total Tokens | Estimated Cost (USD) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Google Gemini (`case_synthesis`) | `gemini-2.5-flash` | 351 | 580,698 | 87,248 | 667,946 | $0.1395 |
| Google Gemini (`media_inspection`) | `gemini-2.5-flash` | 2 | 2,324 | 199 | 2,523 | $0.0005 |

## Totals & Per-Request Averages

- **Total requests:** 500
- **Total model calls:** 353
- **Total input tokens:** 583,022
- **Total output tokens:** 87,447
- **Total tokens:** 670,469
- **Average tokens per request:** 1340.94
- **Estimated total cost:** $0.1399
- **Estimated cost per request:** $0.000280

> Note: All SQLite joins, `as_of` cutoff filtering, funnel/secondary metrics, and constrained budget allocations are executed deterministically in Python. Gemini 2.5 Flash is used with disk caching (`media_cache.json`) for multimodal creative inspection, intent/test-feasibility extraction, and grounded rationale synthesis.
