# Campaign Decision Agent — HackerRank Orchestrate December 2026

## Setup

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r code/requirements.txt
```

## Reproduce `output.csv` and Evaluation Reports

Run from the repository root (where `dataset/` is located):

```bash
python code/main.py --dataset-dir dataset --input dataset/marketing_requests.csv --output output.csv --traces-dir code/evaluation/traces --usage-report code/evaluation/usage_report.md && python code/evaluation/main.py --dataset-dir dataset --requests dataset/marketing_requests.csv --output output.csv --report code/evaluation/evaluation.md
```

## Architecture

1. **Evidence Retrieval (`code/retrieval.py`):** Loads all 8 SQLite databases in read-only mode (`case_scopes.sqlite`, `ad_limits.sqlite`, `ads.sqlite`, `delivery_report.sqlite`, `outcome_reports.sqlite`, `secondary_reports.sqlite`, `ab_tests.sqlite`, `video_segment_metrics.sqlite`) and `dataset/campaign_briefs/`, enforcing strict `as_of` cutoff filtering on delivery dates, report dates, and settlement dates.
2. **Metrics & A/B Aggregation (`code/metrics.py`):** Computes funnel counts, primary objectives (`cost_per_outcome`, `max_confirmed_outcomes`, `net_value`), and secondary limit checks (`<=` and `>=`), flagging pending or unavailable reports.
3. **Creative & A/B Analysis (`code/creative_ab.py`):** Summarizes completed A/B comparisons (`status: "analyzed"`) and constructs grounded creative/test proposals (`status: "proposed"`) with video segment timestamps and test cost/budget feasibility checks.
4. **Constrained Budget Engine (`code/decision.py`):** Filters out ineligible scopes, zero/exhausted caps, pending/failed secondary limits, and non-positive net value; ranks passing placements by efficiency; allocates within per-ad, per-scope, and total budgets; and preserves unsupported funds in `unallocated_budget_usd`.
5. **Validator & Evaluator (`code/validator.py`, `code/evaluation/main.py`):** Verifies all hard constraints, JSON schema compliance, `as_of` cutoffs, and provenance, writing one verdict per scored `case_id` to `evaluation/evaluation.md` and token/cost telemetry to `evaluation/usage_report.md`.

## Reproducibility & Model Costs

The core pipeline executes deterministically in Python against the supplied SQLite databases (`$0.0000` model cost, zero nondeterminism), ensuring exact reproducibility of `output.csv`.
