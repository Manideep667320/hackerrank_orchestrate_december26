# Campaign Decision Agent — HackerRank Orchestrate December 2026

An evidence-grounded, hybrid marketing budget allocation and creative intelligence agent built for **"Are the Campaigns Working?"** across 30 client campaigns and 500 scored requests.

---

## Approach Overview

The system separates **deterministic financial/evidence engineering** from **LLM/multimodal interpretation** so AI never overrides hard business constraints or fabricates metrics:

1. **Request & Evidence Reconstruction (`models.py`, `retrieval.py`):**
   - Indexes all 8 read-only SQLite databases (`case_scopes.sqlite`, `ad_limits.sqlite`, `ads.sqlite`, `delivery_report.sqlite`, `outcome_reports.sqlite`, `secondary_reports.sqlite`, `ab_tests.sqlite`, `video_segment_metrics.sqlite`) and `dataset/campaign_briefs/` by documented IDs (`case_id`, `scope_id`, `campaign_id`, `ad_id`, `delivery_id`).
   - Enforces strict `as_of` cutoff filtering across `delivery_date`, `reported_on`, `settles_on`, and `effective_on`, isolating future deliveries and unsettled reports into `pending` / excluded buckets so post-cutoff data never leaks into decisions.

2. **Funnel, Objective & Secondary-Limit Engine (`metrics.py`):**
   - Computes full-funnel metrics (`impressions`, `clicks`, `interactions`, `video_starts`, `spend_usd`, `qualifying_outcomes`) and all three client objectives (`cost_per_outcome`, `max_confirmed_outcomes`, `net_value`).
   - Evaluates protected secondary metrics against both `<=` and `>=` limits, distinguishes `confirmed` vs. `pending` vs. `unavailable` reports, and assigns practical evidence-quality labels (`Stronger evidence`, `Limited evidence`, `Insufficient evidence`).

3. **Constrained Budget Decision Engine (`decision.py`):**
   - **Eligibility-first gating:** Rejects ineligible scopes (`eligible != 1`), zero/exhausted ad or scope caps, pending/unavailable/failed secondary limits, and non-positive `net_value`.
   - **Efficiency ranking & cap enforcement:** Ranks valid `(ad_id, scope_id)` placements by primary efficiency (`cost_per_outcome` ascending; `net_value / spend_usd` and `max_confirmed_outcomes` descending) while enforcing per-ad caps, per-scope caps, and total request budget.
   - **Conservative unallocated budget:** Leaves unsupported or cap-constrained funds in `unallocated_budget_usd` rather than forcing spend on weak evidence.

4. **Cached Multimodal Creative & Test Intelligence (`llm_client.py`, `llm_synthesizer.py`, `creative_ab.py`, `prompts/case_synthesis.txt`):**
   - Uses **Gemini 2.5 Flash** (`google-genai`) with disk caching (`media_cache.json` keyed by `media_path`, `case_cache.json` keyed by `case_id`) to inspect relevant `.jpg`/`.mp4` creatives once per asset, interpret nuanced test-cost/deadline requests, and generate grounded `creative_recommendations_json`, `proposed` tests, and client-ready `rationale`.
   - Financial allocations, `decision_metrics_json`, and analyzed A/B metrics remain locked by Python; if no API key is configured or rate/daily quota is reached, the agent falls back cleanly to `creative_ab.py`.

---

## How Comparison Results Are Used

- **Completed A/B Tests (`status: "analyzed"`):** `metrics.py` joins `ab_tests.sqlite` to `delivery_report`, `outcome_reports`, and `secondary_reports` by `as_of`, computing arm-level spend, qualifying outcomes, CPA, secondary rates, and limit pass/fail status. These verified findings are preserved deterministically in `comparisons_json` without LLM alteration.
- **Proposed Future Tests (`status: "proposed"`):** Generated only when the request asks for a test or when creative/video-segment evidence warrants an isolated experiment (holding audience, placement, offer, and CTA fixed). When test arm prices or one-time fees appear in the request, `estimated_cost_usd`, `available_for_test_usd` (reconciled deterministically to `unallocated_budget_usd`), `fits_budget`, and `fits_deadline` (when a result deadline is specified) are included in the proposed comparison—never deducted from rollout `allocations_json`.

---

## How the Evaluator Reviews Decisions

`evaluation/main.py` runs a two-tier evaluation over all 500 scored requests and outputs one verdict per `case_id` (`Pass`, `Partial pass`, or `Fail`) to `evaluation/evaluation.md`:

- **Tier 1 — Deterministic Hard Constraints (`validator.py`):** Verifies JSON schema compliance, non-negative allocations, exact budget conservation (`allocations + unallocated == budget_usd`), scope eligibility, per-ad and per-scope spend caps, secondary limit compliance (`meets_limit is True` for all funded placements), and non-empty `evidence_refs_json` / `rationale`.
- **Tier 2 — Reasoning & Question Coverage (`evaluation/main.py`):** Verifies that cited creative `source_id` values exist in the retrieved `video_segments`, `ads`, `peer_ads`, or `scopes` records, that all `ab_tests` visible by `as_of` are included as `status: "analyzed"`, and that requests specifying per-arm test pricing include `estimated_cost_usd` and `fits_budget` in `comparisons_json`.
- **Final 500-Request Result:** `497 Pass`, `3 Partial pass`, `0 Fail`.

---

## Setup Instructions

Requires **Python 3.12+**. From the repository root (where `dataset/` is located):

```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r code/requirements.txt
```

Optional LLM configuration (copy `code/.env.example` to `.env` at the repository root and add your key):

```bash
GEMINI_API_KEY=your_gemini_api_key_here
```

---

## Reproduce `output.csv` and Evaluation Reports

Run this single command from the repository root to regenerate `output.csv`, `code/evaluation/traces/`, `code/evaluation/usage_report.md`, and `code/evaluation/evaluation.md`:

```bash
python code/main.py --dataset-dir dataset --input dataset/marketing_requests.csv --output output.csv --traces-dir code/evaluation/traces --usage-report code/evaluation/usage_report.md --workers 2 && python code/evaluation/main.py --dataset-dir dataset --requests dataset/marketing_requests.csv --output output.csv --report code/evaluation/evaluation.md
```

For Windows PowerShell 5.1, replace `&&` with `; if ($LASTEXITCODE -eq 0) { ... }`. To run purely deterministically without Gemini API calls, append `--no-llm` to `code/main.py`.

---

## Model Costs & Reproducibility

- **Deterministic Core:** All data retrieval, `as_of` cutoff filtering, metric arithmetic, analyzed A/B summaries, and budget allocations are **100% deterministic** (`37/37` exact allocation match on `dataset/sample_output.csv`).
- **LLM Layer & Nondeterminism:** `gemini-2.5-flash` is invoked at `temperature=0.1` for multimodal creative inspection, creative recommendations, proposed test designs, and narrative `rationale`. Minor phrasing variance in text fields can occur across fresh uncached runs, while numeric allocations and constraint checks remain invariant.
- **Reported Run Cost (`evaluation/usage_report.md`):** The final 500-request run logged `353` live Gemini 2.5 Flash calls (`583,022` input tokens, `87,447` output tokens, `670,469` total tokens, `$0.1399` estimated cost, `$0.000280`/request) alongside `146` disk-cached cases and `56` cached media inspections (`1` deterministic fallback).
