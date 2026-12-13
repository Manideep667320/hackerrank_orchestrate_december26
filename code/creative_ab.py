"""Creative intelligence, A/B comparison builder, and test feasibility calculator."""

from __future__ import annotations

import re
from typing import Any

from models import CaseEvidence, PairPerformance


def _ms_to_timestamp(ms: int) -> str:
    total_sec = ms // 1000
    mins = total_sec // 60
    secs = total_sec % 60
    return f"{mins:02d}:{secs:02d}"


def _extract_test_cost_and_deadline(question: str, unallocated_budget: float) -> dict[str, Any]:
    """Parse explicit test arm costs/fees from the request question when supplied."""
    q_lower = question.lower()
    result: dict[str, Any] = {}

    # Look for explicit test budget / arm cost mentions (e.g. "$40 per arm", "two arms at $30", "fee of $15")
    per_arm = re.search(r"\$(\d+(?:\.\d+)?)\s*(?:per|each)\s*arm", q_lower)
    two_arms = re.search(r"(?:two|2)\s*arms?\s*(?:at|of)\s*\$(\d+(?:\.\d+)?)", q_lower)
    fee_match = re.search(r"(?:one-time|setup|fixed)\s*fee\s*(?:of\s*)?\$(\d+(?:\.\d+)?)", q_lower)

    est_cost: float | None = None
    if per_arm:
        est_cost = 2.0 * float(per_arm.group(1))
    elif two_arms:
        est_cost = 2.0 * float(two_arms.group(1))
    if est_cost is not None and fee_match:
        est_cost += float(fee_match.group(1))

    if est_cost is not None:
        est_cost = round(est_cost, 2)
        avail = round(unallocated_budget, 2)
        result["estimated_cost_usd"] = est_cost
        result["available_for_test_usd"] = avail
        result["fits_budget"] = est_cost <= avail

    return result


def build_creative_recommendations(
    evidence: CaseEvidence,
    pair_perfs: list[PairPerformance],
) -> list[dict[str, Any]]:
    """Generate grounded creative recommendations from video segments, ad copy, and limits."""
    recs: list[dict[str, Any]] = []
    q_lower = evidence.request.question.lower()
    asks_creative = any(
        kw in q_lower
        for kw in ("opening", "timestamp", "creative", "video", "copy", "headline", "cta", "brief", "test", "edit")
    )

    if not asks_creative and not evidence.video_segments:
        return recs

    del_to_ad = {d.delivery_id: d.ad_id for d in evidence.deliveries}
    # Check video segments for strong later-segment CTA clicks or high early drop-off
    best_seg = None
    best_score = -1
    for seg in evidence.video_segments:
        if seg.segment_start_ms > 0 and (seg.cta_clicks or 0) > best_score:
            best_score = seg.cta_clicks or 0
            best_seg = seg

    if best_seg is not None and (asks_creative or best_score >= 10):
        ad_id = del_to_ad.get(best_seg.delivery_id)
        ts_range = f"{_ms_to_timestamp(best_seg.segment_start_ms)}–{_ms_to_timestamp(best_seg.segment_end_ms)}"
        recs.append(
            {
                "ad_variant_id": ad_id,
                "element": "video opening",
                "reference": ts_range,
                "proposed_change": (
                    f"Open with the high-engagement segment from {ts_range} "
                    f"({best_seg.cta_clicks or 0} CTA clicks) to surface the core demonstration earlier."
                ),
                "reason": (
                    f"Segment {best_seg.segment_report_id} ({ts_range}) drove {best_seg.cta_clicks or 0} CTA clicks "
                    f"after initial viewer drop-off; test it as the opener and evaluate confirmed outcomes."
                ),
                "source_id": best_seg.segment_report_id,
            }
        )

    return recs


def build_comparisons(
    evidence: CaseEvidence,
    ab_summaries: list[dict[str, Any]],
    creative_recs: list[dict[str, Any]],
    unallocated_budget: float,
) -> list[dict[str, Any]]:
    """Build analyzed (completed) and proposed A/B comparison entries."""
    req = evidence.request
    comparisons: list[dict[str, Any]] = []

    for comp in ab_summaries:
        arm_parts: list[str] = []
        for arm_id, m in comp["arm_metrics"].items():
            cpa_str = f"${m['cpa_usd']:.2f}" if m["cpa_usd"] is not None else "N/A"
            sec_str = f"{m['secondary_pct']:.2f}%" if m["secondary_pct"] is not None else "pending"
            limit_str = (
                "passed"
                if m["meets_limit"] is True
                else ("missed limit" if m["meets_limit"] is False else "pending")
            )
            arm_parts.append(
                f"{arm_id} ({', '.join(m['ad_ids'])}; spend ${m['spend_usd']:.0f}, "
                f"{m['qualifying_outcomes']} outcomes, CPA {cpa_str}, "
                f"{req.secondary_metric} {sec_str} [{limit_str}])"
            )

        varied_text = comp["changed_element"] or "creative variant"
        fixed_text = comp["held_fixed"] or "audience, placement, offer"
        comparisons.append(
            {
                "status": "analyzed",
                "comparison_id": comp["comparison_id"],
                "arms": comp["arms"],
                "varied": [varied_text],
                "held_fixed": [fixed_text],
                "finding": "; ".join(arm_parts) + ".",
            }
        )

    q_lower = req.question.lower()
    asks_test = any(kw in q_lower for kw in ("propose", "test", "a/b", "experiment", "opening-shot"))
    if asks_test or creative_recs:
        cost_info = _extract_test_cost_and_deadline(req.question, unallocated_budget)
        if creative_recs:
            rec = creative_recs[0]
            varied_list = [rec["element"]]
            arms_list = ["current creative", f"variant: {rec['element']} ({rec['reference']})"]
        else:
            varied_list = ["creative variant"]
            arms_list = ["control", "treatment"]

        prop: dict[str, Any] = {
            "status": "proposed",
            "comparison_id": None,
            "arms": arms_list,
            "varied": varied_list,
            "held_fixed": ["audience", "placement", "offer", "CTA", "copy"],
            "decision_rule": (
                f"Switch if the variant improves {req.objective} and keeps "
                f"{req.secondary_metric} {req.secondary_operator} {req.secondary_limit_pct}% after both arms settle."
            ),
        }
        prop.update(cost_info)
        comparisons.append(prop)

    return comparisons
