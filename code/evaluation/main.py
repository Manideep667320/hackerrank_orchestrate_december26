"""Two-tier evaluator generating evaluation/evaluation.md with one verdict per case_id."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pandas as pd

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from metrics import compute_pair_performances
from models import CaseOutput, MarketingRequest
from retrieval import DatasetStore
from validator import validate_case_output


def evaluate_output(
    dataset_dir: Path,
    requests_csv: Path,
    output_csv: Path,
    report_path: Path,
) -> dict[str, int]:
    store = DatasetStore(dataset_dir)
    req_df = pd.read_csv(requests_csv)
    out_df = pd.read_csv(output_csv).set_index("case_id")

    counts = {"Pass": 0, "Partial pass": 0, "Fail": 0}
    verdict_lines: list[str] = []

    for _, raw in req_df.iterrows():
        req_dict = {k: (None if pd.isna(v) else v) for k, v in raw.to_dict().items()}
        req = MarketingRequest(**req_dict)

        if req.case_id not in out_df.index:
            counts["Fail"] += 1
            verdict_lines.append(f"- **{req.case_id}**: **Fail** — Missing from `output.csv`.")
            continue

        row = out_df.loc[req.case_id]
        try:
            case_out = CaseOutput(
                case_id=req.case_id,
                allocations_json=json.loads(row["allocations_json"]),
                unallocated_budget_usd=float(row["unallocated_budget_usd"]),
                decision_metrics_json=json.loads(row["decision_metrics_json"]),
                creative_recommendations_json=json.loads(row["creative_recommendations_json"]),
                comparisons_json=json.loads(row["comparisons_json"]),
                evidence_refs_json=json.loads(row["evidence_refs_json"]),
                rationale=str(row["rationale"]),
            )
        except Exception as exc:
            counts["Fail"] += 1
            verdict_lines.append(f"- **{req.case_id}**: **Fail** — Invalid JSON/schema: {exc}")
            continue

        ev = store.retrieve_case_evidence(req)
        perfs = compute_pair_performances(ev)
        val = validate_case_output(ev, perfs, case_out)

        # Tier 2: Reasoning & question-coverage checks
        reasoning_warnings: list[str] = list(val.warnings)
        seg_ids = {s.segment_report_id for s in ev.video_segments}
        valid_sources = seg_ids | set(ev.ads.keys()) | set(ev.peer_ads.keys()) | {s.scope_id for s in ev.scopes}
        for rec in case_out.creative_recommendations_json:
            src = rec.get("source_id")
            if src and src not in valid_sources:
                reasoning_warnings.append(f"Unverified creative source_id {src}")

        # Check completed A/B tests are reflected in comparisons_json
        expected_ab_ids = {r.comparison_id for r in ev.ab_test_rows}
        got_ab_ids = {c.get("comparison_id") for c in case_out.comparisons_json if c.get("status") == "analyzed"}
        missing_ab = expected_ab_ids - got_ab_ids
        if missing_ab:
            reasoning_warnings.append(f"Missing analyzed A/B comparison(s): {sorted(missing_ab)}")

        # Check test-cost coverage when question explicitly specifies per-arm test pricing
        q_lower = req.question.lower()
        asks_arm_cost = bool(re.search(r"\$\d+(?:\.\d+)?\s*(?:per|each|of media for each)[- ]arm", q_lower))
        if asks_arm_cost:
            has_cost = any("estimated_cost_usd" in c and "fits_budget" in c for c in case_out.comparisons_json)
            if not has_cost:
                reasoning_warnings.append("Question specifies test arm cost, but comparisons_json lacks estimated_cost_usd/fits_budget.")

        if not val.passed:
            counts["Fail"] += 1
            verdict_lines.append(
                f"- **{req.case_id}**: **Fail** — {'; '.join(val.critical_failures)}"
            )
        elif reasoning_warnings:
            counts["Partial pass"] += 1
            verdict_lines.append(
                f"- **{req.case_id}**: **Partial pass** — Hard constraints passed; gaps: {'; '.join(reasoning_warnings)}"
            )
        else:
            counts["Pass"] += 1
            funded = len(case_out.allocations_json)
            unalloc = case_out.unallocated_budget_usd
            verdict_lines.append(
                f"- **{req.case_id}**: **Pass** — Evidence cutoff `{req.as_of}` respected; "
                f"{funded} placement(s) funded, `${unalloc}` unallocated; secondary limit `{req.secondary_metric} {req.secondary_operator} {req.secondary_limit_pct}%` satisfied."
            )

    total = sum(counts.values())
    md_lines = [
        "# Campaign Decision Agent Evaluation Report",
        "",
        f"- **Scored Requests:** {total}",
        f"- **Pass:** {counts['Pass']}",
        f"- **Partial pass:** {counts['Partial pass']}",
        f"- **Fail:** {counts['Fail']}",
        "",
        "## Per-Case Verdicts",
        "",
        *verdict_lines,
        "",
    ]
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(md_lines), encoding="utf-8")
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate output.csv against dataset constraints.")
    parser.add_argument("--dataset-dir", type=Path, default=Path("dataset"))
    parser.add_argument("--requests", type=Path, default=Path("dataset/marketing_requests.csv"))
    parser.add_argument("--output", type=Path, default=Path("output.csv"))
    parser.add_argument("--report", type=Path, default=Path("code/evaluation/evaluation.md"))
    args = parser.parse_args()

    counts = evaluate_output(args.dataset_dir, args.requests, args.output, args.report)
    print(json.dumps(counts, indent=2))
    if counts["Fail"] > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
