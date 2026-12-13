# Token Usage and Cost Analysis

- **Run timestamp (UTC):** 2026-12-12T17:11:55Z
- **Input file:** `sample_marketing_requests.csv` (37 requests)
- **Execution duration:** 15.169s
- **Validation pass rate:** 37/37
- **LLM fallback count:** 0

## Model Breakdown

| Provider / Stage | Model | Calls | Input Tokens | Output Tokens | Total Tokens | Estimated Cost (USD) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Google Gemini (`media_inspection`) | `gemini-2.5-flash` | 3 | 3,712 | 315 | 4,027 | $0.0007 |
| Google Gemini (`case_synthesis`) | `gemini-2.5-flash` | 10 | 28,727 | 3,190 | 31,917 | $0.0062 |

## Totals & Per-Request Averages

- **Total requests:** 37
- **Total model calls:** 13
- **Total input tokens:** 32,439
- **Total output tokens:** 3,505
- **Total tokens:** 35,944
- **Average tokens per request:** 971.46
- **Estimated total cost:** $0.0070
- **Estimated cost per request:** $0.000188

> Note: All SQLite joins, `as_of` cutoff filtering, funnel/secondary metrics, and constrained budget allocations are executed deterministically in Python. Gemini 2.5 Flash is used with disk caching (`media_cache.json`) for multimodal creative inspection, intent/test-feasibility extraction, and grounded rationale synthesis.
