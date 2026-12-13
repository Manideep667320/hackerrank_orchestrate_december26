"""Constrained, evidence-based budget decision engine and output builder."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from creative_ab import build_comparisons, build_creative_recommendations
from models import CaseEvidence, CaseOutput, PairPerformance


def _clean_num(val: float) -> int | float:
    rounded = round(val, 2)
    return int(rounded) if rounded == int(rounded) else rounded


def _sort_key(perf: PairPerformance, objective: str) -> tuple[float, float]:
    val = perf.primary_value or 0.0
    if objective == "cost_per_outcome":
        return (val, -(perf.qualifying_outcomes or 0))
    if objective == "net_value" and perf.spend_usd > 0:
        return (-(val / perf.spend_usd), -val)
    return (-val, -(perf.qualifying_outcomes or 0))


def decide_and_build_output(
    evidence: CaseEvidence,
    pair_perfs: list[PairPerformance],
    ab_summaries: list[dict[str, Any]],
) -> CaseOutput:
    req = evidence.request

    # 1. Eligibility & constraint gate
    candidates: list[PairPerformance] = []
    for p in pair_perfs:
        if not p.eligible_scope:
            continue
        if p.effective_cap_usd is not None and p.effective_cap_usd <= 0:
            continue
        if p.remaining_capacity is not None and p.remaining_capacity <= 0:
            continue
        if p.primary_status != "confirmed" or p.primary_value is None:
            continue
        if p.secondary_status != "confirmed" or p.meets_limit is not True:
            continue
        if req.objective == "net_value" and p.primary_value <= 0:
            continue
        candidates.append(p)

    # Sort best-first according to primary objective
    candidates.sort(key=lambda p: _sort_key(p, req.objective))

    # 2. Conservative allocation respecting per-ad, per-scope, and total budget caps
    budget_left = float(req.budget_usd)
    scope_spent: dict[str, float] = defaultdict(float)
    allocations: list[dict[str, Any]] = []

    for p in candidates:
        if budget_left <= 0:
            break
        scope_cap = p.scope_spend_cap_usd if p.scope_spend_cap_usd is not None else budget_left
        scope_avail = max(0.0, scope_cap - scope_spent[p.scope_id])
        ad_cap = p.ad_spend_cap_usd if p.ad_spend_cap_usd is not None else budget_left
        max_allowed = min(budget_left, scope_avail, ad_cap)
        if max_allowed <= 0:
            continue

        alloc_amt = round(max_allowed, 2)
        allocations.append(
            {
                "ad_variant_id": p.ad_id,
                "scope": {"scope_id": p.scope_id},
                "allocation_usd": _clean_num(alloc_amt),
            }
        )
        budget_left = round(budget_left - alloc_amt, 2)
        scope_spent[p.scope_id] = round(scope_spent[p.scope_id] + alloc_amt, 2)

    unallocated = _clean_num(max(0.0, budget_left))

    # 3. Decision metrics JSON (include all evaluated client-scope pairs)
    decision_metrics: list[dict[str, Any]] = []
    for p in pair_perfs:
        if not p.delivery_ids and p.ad_spend_cap_usd is None:
            continue
        entry: dict[str, Any] = {
            "ad_variant_id": p.ad_id,
            "scope": {"scope_id": p.scope_id},
            "spend_usd": p.spend_usd,
            "qualifying_outcomes": p.qualifying_outcomes,
            "primary": {
                "name": p.primary_name,
                "value": _clean_num(p.primary_value) if p.primary_value is not None else None,
                "unit": p.primary_unit,
                "status": p.primary_status,
            },
            "secondary": {
                "name": p.secondary_name,
                "value": p.secondary_value,
                "unit": "percent",
                "status": p.secondary_status,
                "operator": p.secondary_operator,
                "limit": p.secondary_limit,
                "meets_limit": p.meets_limit,
            },
        }
        decision_metrics.append(entry)

    # 4. Creative recommendations & A/B comparisons
    creative_recs = build_creative_recommendations(evidence, pair_perfs)
    comparisons = build_comparisons(evidence, ab_summaries, creative_recs, float(unallocated))

    # 5. Evidence references
    evidence_refs: list[dict[str, Any]] = [
        {
            "source_id": req.case_id,
            "detail": (
                f"Budget ${_clean_num(req.budget_usd)}, objective {req.objective}, "
                f"limit {req.secondary_metric} {req.secondary_operator} {req.secondary_limit_pct}%, "
                f"as_of {req.as_of}."
            ),
        }
    ]
    seen_refs: set[str] = {req.case_id}

    for a in allocations:
        sid = a["scope"]["scope_id"]
        if sid not in seen_refs:
            seen_refs.add(sid)
            matching = next((p for p in pair_perfs if p.scope_id == sid and p.ad_id == a["ad_variant_id"]), None)
            cap_note = f"cap ${matching.effective_cap_usd}" if matching and matching.effective_cap_usd is not None else "eligible"
            evidence_refs.append({"source_id": sid, "detail": f"Eligible scope funded for {a['ad_variant_id']} ({cap_note})."})

    for comp in ab_summaries:
        cid = comp["comparison_id"]
        if cid not in seen_refs:
            seen_refs.add(cid)
            evidence_refs.append({"source_id": cid, "detail": f"Completed comparison ({', '.join(comp['arms'])})."})

    for rec in creative_recs:
        src = rec.get("source_id")
        if src and src not in seen_refs:
            seen_refs.add(src)
            evidence_refs.append({"source_id": src, "detail": f"Creative evidence for {rec.get('ad_variant_id')} ({rec.get('reference')})."})

    # 6. Grounded rationale
    if allocations:
        funded_strs = [
            f"{a['ad_variant_id']} in {a['scope']['scope_id']} (${a['allocation_usd']})"
            for a in allocations
        ]
        rationale_parts = [f"Fund {', '.join(funded_strs)}."]
    else:
        rationale_parts = ["No placement meets all eligibility and secondary-limit requirements at cutoff."]

    rejected_limit = [p for p in pair_perfs if p.eligible_scope and p.meets_limit is False]
    pending_pairs = [p for p in pair_perfs if p.eligible_scope and p.secondary_status == "pending"]
    ineligible_pairs = [p for p in pair_perfs if not p.eligible_scope and p.delivery_ids]

    if rejected_limit:
        ex = rejected_limit[0]
        rationale_parts.append(
            f"Excluded {ex.ad_id} in {ex.scope_id} because {ex.secondary_name} "
            f"({ex.secondary_value}%) missed the {ex.secondary_operator} {ex.secondary_limit}% limit."
        )
    if pending_pairs:
        ex = pending_pairs[0]
        dt = f" (arrives {', '.join(ex.pending_report_dates)})" if ex.pending_report_dates else ""
        rationale_parts.append(
            f"Held {ex.ad_id} in {ex.scope_id} because {ex.secondary_name} is pending at cutoff{dt}."
        )
    if ineligible_pairs:
        ex = ineligible_pairs[0]
        rationale_parts.append(f"Excluded ineligible scope {ex.scope_id} despite historical deliveries.")
    if float(unallocated) > 0:
        rationale_parts.append(f"Leave ${unallocated} unallocated pending additional validated capacity or tests.")

    return CaseOutput(
        case_id=req.case_id,
        allocations_json=allocations,
        unallocated_budget_usd=unallocated,
        decision_metrics_json=decision_metrics,
        creative_recommendations_json=creative_recs,
        comparisons_json=comparisons,
        evidence_refs_json=evidence_refs,
        rationale=" ".join(rationale_parts),
    )
