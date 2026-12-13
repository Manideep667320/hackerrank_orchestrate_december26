"""Main CLI entrypoint for generating output.csv, scored traces, and usage_report.md."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import pandas as pd
from dotenv import load_dotenv

CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from decision import decide_and_build_output
from llm_client import GeminiClient
from llm_synthesizer import enrich_with_llm
from metrics import compute_pair_performances, summarize_ab_tests
from models import MarketingRequest
from retrieval import DatasetStore
from validator import validate_case_output

CSV_COLUMNS = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


def _compact_json(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def run_pipeline(
    dataset_dir: Path,
    input_csv: Path,
    output_csv: Path,
    traces_dir: Path,
    usage_report_path: Path,
    use_llm: bool = True,
    max_workers: int = 8,
) -> dict[str, Any]:
    load_dotenv()
    t0 = time.perf_counter()
    store = DatasetStore(dataset_dir)
    df = pd.read_csv(input_csv)

    llm: GeminiClient | None = None
    if use_llm and (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        llm = GeminiClient(dataset_dir=dataset_dir, cache_dir=CODE_DIR / ".cache")

    traces_dir.mkdir(parents=True, exist_ok=True)
    output_csv.parent.mkdir(parents=True, exist_ok=True)

    # Stage 1-4: Deterministic retrieval, metrics, and constrained budget allocation
    prepared: list[tuple[int, MarketingRequest, Any, list[Any], list[dict[str, Any]], Any]] = []
    for idx, raw in enumerate(df.to_dict(orient="records")):
        req_dict = {k: (None if pd.isna(v) else v) for k, v in raw.items()}
        req = MarketingRequest(**req_dict)
        ev = store.retrieve_case_evidence(req)
        perfs = compute_pair_performances(ev)
        ab = summarize_ab_tests(ev, perfs)
        base_out = decide_and_build_output(ev, perfs, ab)
        prepared.append((idx, req, ev, perfs, ab, base_out))

    # Stage 3.3 & 6: Optional concurrent Gemini multimodal + structured synthesis
    final_outputs: dict[int, Any] = {idx: base_out for idx, _, _, _, _, base_out in prepared}
    llm_errors: list[str] = []

    if llm is not None:
        total_cases = len(prepared)
        done_count = 0
        print(f"Starting Gemini synthesis for {total_cases} cases (workers={max_workers})...", flush=True)
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            fut_map = {
                pool.submit(enrich_with_llm, llm, ev, perfs, ab, base_out, True): (idx, req.case_id)
                for idx, req, ev, perfs, ab, base_out in prepared
            }
            for fut in as_completed(fut_map):
                idx, cid = fut_map[fut]
                done_count += 1
                try:
                    final_outputs[idx] = fut.result()
                except Exception as exc:
                    llm_errors.append(f"{cid}: {exc}")
                if done_count % 10 == 0 or done_count == total_cases:
                    elapsed_now = round(time.perf_counter() - t0, 1)
                    tot_now = llm.usage.totals()
                    print(
                        f"[{done_count}/{total_cases}] elapsed={elapsed_now}s "
                        f"calls={tot_now['calls']} tokens={tot_now['total_tokens']} "
                        f"errors={len(llm_errors)}",
                        flush=True,
                    )
                if done_count % 20 == 0:
                    llm.flush_caches()
        llm.flush_caches()

    rows_out: list[dict[str, Any]] = []
    passed_count = 0
    failed_cases: list[str] = []

    for idx, req, ev, perfs, ab, _ in prepared:
        case_out = final_outputs[idx]
        val = validate_case_output(ev, perfs, case_out)

        if val.passed:
            passed_count += 1
        else:
            failed_cases.append(f"{req.case_id}: {val.critical_failures}")

        rows_out.append(
            {
                "case_id": case_out.case_id,
                "allocations_json": _compact_json(case_out.allocations_json),
                "unallocated_budget_usd": case_out.unallocated_budget_usd,
                "decision_metrics_json": _compact_json(case_out.decision_metrics_json),
                "creative_recommendations_json": _compact_json(case_out.creative_recommendations_json),
                "comparisons_json": _compact_json(case_out.comparisons_json),
                "evidence_refs_json": _compact_json(case_out.evidence_refs_json),
                "rationale": case_out.rationale,
            }
        )

        trace_payload = {
            "case_id": req.case_id,
            "campaign_id": req.campaign_id,
            "as_of": req.as_of,
            "objective": req.objective,
            "budget_usd": req.budget_usd,
            "llm_enabled": llm is not None,
            "retrieved": {
                "scopes": len(ev.scopes),
                "deliveries": len(ev.deliveries),
                "excluded_future_deliveries": len(ev.excluded_future_deliveries),
                "outcome_reports": len(ev.outcome_reports),
                "pending_outcome_reports": len(ev.pending_outcome_reports),
                "secondary_reports": len(ev.secondary_reports),
                "pending_secondary_reports": len(ev.pending_secondary_reports),
                "ab_test_rows": len(ev.ab_test_rows),
                "video_segments": len(ev.video_segments),
            },
            "validation": {
                "passed": val.passed,
                "critical_failures": val.critical_failures,
                "warnings": val.warnings,
            },
            "output": case_out.model_dump(),
        }
        (traces_dir / f"{req.case_id}.json").write_text(
            json.dumps(trace_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    with output_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows_out)

    elapsed = round(time.perf_counter() - t0, 3)
    num_requests = len(rows_out)

    bucket_rows: list[str] = []
    if llm is not None and llm.usage.buckets:
        for b in llm.usage.buckets.values():
            bucket_rows.append(
                f"| Google Gemini (`{b.purpose}`) | `{b.model}` | {b.calls} | "
                f"{b.input_tokens:,} | {b.output_tokens:,} | {b.total_tokens:,} | ${b.estimated_cost_usd:.4f} |"
            )
        tot = llm.usage.totals()
    else:
        bucket_rows.append(
            "| Deterministic Python Engine | `python-sqlite-decision-engine` | 0 | 0 | 0 | 0 | $0.0000 |"
        )
        tot = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "estimated_cost_usd": 0.0}

    avg_tokens = (tot["total_tokens"] / num_requests) if num_requests else 0.0
    avg_cost = (tot["estimated_cost_usd"] / num_requests) if num_requests else 0.0

    usage_md = "\n".join(
        [
            "# Token Usage and Cost Analysis",
            "",
            f"- **Run timestamp (UTC):** {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}",
            f"- **Input file:** `{input_csv.name}` ({num_requests} requests)",
            f"- **Execution duration:** {elapsed}s",
            f"- **Validation pass rate:** {passed_count}/{num_requests}",
            f"- **LLM fallback count:** {len(llm_errors)}",
            "",
            "## Model Breakdown",
            "",
            "| Provider / Stage | Model | Calls | Input Tokens | Output Tokens | Total Tokens | Estimated Cost (USD) |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
            *bucket_rows,
            "",
            "## Totals & Per-Request Averages",
            "",
            f"- **Total requests:** {num_requests}",
            f"- **Total model calls:** {tot['calls']}",
            f"- **Total input tokens:** {tot['input_tokens']:,}",
            f"- **Total output tokens:** {tot['output_tokens']:,}",
            f"- **Total tokens:** {tot['total_tokens']:,}",
            f"- **Average tokens per request:** {avg_tokens:.2f}",
            f"- **Estimated total cost:** ${tot['estimated_cost_usd']:.4f}",
            f"- **Estimated cost per request:** ${avg_cost:.6f}",
            "",
            "> Note: All SQLite joins, `as_of` cutoff filtering, funnel/secondary metrics, and constrained budget allocations are executed deterministically in Python. Gemini 2.5 Flash is used with disk caching (`media_cache.json`) for multimodal creative inspection, intent/test-feasibility extraction, and grounded rationale synthesis.",
            "",
        ]
    )
    usage_report_path.parent.mkdir(parents=True, exist_ok=True)
    usage_report_path.write_text(usage_md, encoding="utf-8")

    return {
        "total": num_requests,
        "passed": passed_count,
        "failed_cases": failed_cases,
        "llm_errors": len(llm_errors),
        "usage": tot,
        "elapsed_sec": elapsed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run marketing campaign decision agent.")
    parser.add_argument("--dataset-dir", type=Path, default=Path("dataset"))
    parser.add_argument("--input", type=Path, default=Path("dataset/marketing_requests.csv"))
    parser.add_argument("--output", type=Path, default=Path("output.csv"))
    parser.add_argument("--traces-dir", type=Path, default=Path("code/evaluation/traces"))
    parser.add_argument("--usage-report", type=Path, default=Path("code/evaluation/usage_report.md"))
    parser.add_argument("--no-llm", action="store_true", help="Disable Gemini API calls and run deterministic only.")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()

    summary = run_pipeline(
        dataset_dir=args.dataset_dir,
        input_csv=args.input,
        output_csv=args.output,
        traces_dir=args.traces_dir,
        usage_report_path=args.usage_report,
        use_llm=not args.no_llm,
        max_workers=args.workers,
    )
    print(json.dumps(summary, indent=2))
    if summary["failed_cases"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
