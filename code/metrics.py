"""Deterministic funnel, primary/secondary metrics, and A/B test aggregation."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from models import (
    ABTestRow,
    AdLimitRecord,
    CaseEvidence,
    DeliveryRecord,
    PairPerformance,
)


def _check_limit(value: float, operator: str, limit: float) -> bool:
    if operator == "<=":
        return value <= limit
    if operator == ">=":
        return value >= limit
    raise ValueError(f"Unsupported secondary_operator: {operator}")


def _classify_evidence_quality(
    impressions: int,
    outcomes: int | None,
    primary_status: str,
    secondary_status: str,
    secondary_denominator: int | None,
) -> tuple[str, list[str]]:
    notes: list[str] = []
    if primary_status in ("unavailable", "pending") or outcomes is None or outcomes == 0:
        notes.append("Qualifying outcomes are missing, pending, or zero at cutoff.")
        return "Insufficient evidence", notes
    if secondary_status in ("pending", "unavailable"):
        notes.append(f"Secondary metric is {secondary_status} at cutoff.")
        return "Limited evidence", notes
    if outcomes < 5 or (secondary_denominator is not None and secondary_denominator < 10) or impressions < 1000:
        notes.append("Small sample size; treat performance estimate cautiously.")
        return "Limited evidence", notes
    return "Stronger evidence", notes


def compute_pair_performances(evidence: CaseEvidence) -> list[PairPerformance]:
    req = evidence.request
    scope_map = {s.scope_id: s for s in evidence.scopes}

    limits_by_pair: dict[tuple[str, str], list[AdLimitRecord]] = defaultdict(list)
    for lim in evidence.ad_limits:
        limits_by_pair[(lim.ad_id, lim.scope_id)].append(lim)

    deliveries_by_pair: dict[tuple[str, str], list[DeliveryRecord]] = defaultdict(list)
    for d in evidence.deliveries:
        deliveries_by_pair[(d.ad_id, d.scope_id)].append(d)

    outcomes_by_del = defaultdict(list)
    for o in evidence.outcome_reports:
        outcomes_by_del[o.delivery_id].append(o)

    pending_outcomes_by_del = defaultdict(list)
    for o in evidence.pending_outcome_reports:
        pending_outcomes_by_del[o.delivery_id].append(o)

    sec_by_del = defaultdict(list)
    for s in evidence.secondary_reports:
        sec_by_del[s.delivery_id].append(s)

    pending_sec_by_del = defaultdict(list)
    for s in evidence.pending_secondary_reports:
        pending_sec_by_del[s.delivery_id].append(s)

    pairs: set[tuple[str, str]] = set(deliveries_by_pair.keys()) | set(limits_by_pair.keys())
    results: list[PairPerformance] = []

    for ad_id, scope_id in sorted(pairs):
        scope = scope_map.get(scope_id)
        if not scope:
            continue
        ad = evidence.ads.get(ad_id) or evidence.peer_ads.get(ad_id)
        # Skip peer ads from client allocation evaluation unless delivered in a client scope
        dels = deliveries_by_pair.get((ad_id, scope_id), [])
        if ad and ad.ad_source == "peer" and not dels:
            continue

        lims = limits_by_pair.get((ad_id, scope_id), [])
        ad_caps = [l.max_spend_usd for l in lims if l.max_spend_usd is not None]
        ad_cap = min(ad_caps) if ad_caps else None
        rem_caps = [l.remaining_capacity for l in lims if l.remaining_capacity is not None]
        rem_cap = min(rem_caps) if rem_caps else None
        limit_reasons = [l.reason for l in lims if l.reason]

        scope_cap = scope.max_spend_usd
        cap_candidates = [c for c in (ad_cap, scope_cap) if c is not None]
        effective_cap = min(cap_candidates) if cap_candidates else None

        impressions = sum(d.impressions or 0 for d in dels)
        clicks = sum(d.clicks or 0 for d in dels)
        interactions = sum(d.interactions or 0 for d in dels)
        video_starts = sum(d.video_starts or 0 for d in dels)
        spend_usd = round(sum(d.spend_usd or 0.0 for d in dels), 4)
        delivery_ids = [d.delivery_id for d in dels]

        source_ids: list[str] = [scope_id] + delivery_ids + [l.limit_id for l in lims]

        # Outcomes
        matched_outcomes = []
        pending_out = []
        for did in delivery_ids:
            for o in outcomes_by_del.get(did, []):
                if o.event == req.success_event:
                    matched_outcomes.append(o)
            for o in pending_outcomes_by_del.get(did, []):
                if o.event == req.success_event:
                    pending_out.append(o)

        if not matched_outcomes:
            for did in delivery_ids:
                for o in outcomes_by_del.get(did, []):
                    if o.stage == "outcome":
                        matched_outcomes.append(o)

        qualifying_outcomes: int | None = None
        if matched_outcomes:
            valid_counts = [o.count for o in matched_outcomes if o.count is not None]
            if valid_counts:
                qualifying_outcomes = sum(valid_counts)
            source_ids.extend(o.report_id for o in matched_outcomes)

        # Primary metric
        if req.objective == "cost_per_outcome":
            primary_name = "cost_per_outcome"
            primary_unit = "USD"
            if qualifying_outcomes is not None and qualifying_outcomes > 0:
                primary_value = round(spend_usd / qualifying_outcomes, 2)
                primary_status = "confirmed"
            elif pending_out:
                primary_value = None
                primary_status = "pending"
            else:
                primary_value = None
                primary_status = "unavailable"
        elif req.objective == "max_confirmed_outcomes":
            primary_name = "max_confirmed_outcomes"
            primary_unit = "count"
            if qualifying_outcomes is not None:
                primary_value = float(qualifying_outcomes)
                primary_status = "confirmed"
            elif pending_out:
                primary_value = None
                primary_status = "pending"
            else:
                primary_value = None
                primary_status = "unavailable"
        else:  # net_value
            primary_name = "net_value"
            primary_unit = "USD"
            if qualifying_outcomes is not None:
                unit_val = (req.outcome_value_usd or 0.0) - (req.incentive_cost_usd or 0.0)
                primary_value = round(qualifying_outcomes * unit_val - spend_usd, 2)
                primary_status = "confirmed"
            elif pending_out:
                primary_value = None
                primary_status = "pending"
            else:
                primary_value = None
                primary_status = "unavailable"

        # Secondary metric
        matched_sec = []
        pending_sec = []
        for did in delivery_ids:
            for s in sec_by_del.get(did, []):
                if s.metric == req.secondary_metric:
                    matched_sec.append(s)
            for s in pending_sec_by_del.get(did, []):
                if s.metric == req.secondary_metric:
                    pending_sec.append(s)

        sec_num: int | None = None
        sec_den: int | None = None
        sec_val: float | None = None
        meets_limit: bool | None = None
        pending_dates: list[str] = []

        valid_sec = [s for s in matched_sec if s.numerator is not None and s.denominator is not None and s.denominator > 0]
        if valid_sec:
            sec_num = sum(s.numerator for s in valid_sec if s.numerator is not None)
            sec_den = sum(s.denominator for s in valid_sec if s.denominator is not None)
            sec_val = round(100.0 * sec_num / sec_den, 2)
            sec_status = "confirmed"
            meets_limit = _check_limit(sec_val, req.secondary_operator, req.secondary_limit_pct)
            source_ids.extend(s.report_id for s in valid_sec)
        elif pending_sec or any(s.numerator is None or s.denominator is None for s in matched_sec):
            sec_status = "pending"
            for s in pending_sec:
                if s.settles_on:
                    pending_dates.append(s.settles_on)
                elif s.reported_on:
                    pending_dates.append(s.reported_on)
        else:
            sec_status = "unavailable"

        ev_quality, ev_notes = _classify_evidence_quality(
            impressions, qualifying_outcomes, primary_status, sec_status, sec_den
        )
        if pending_dates:
            ev_notes.append(f"Secondary report arrives/settles on {', '.join(sorted(set(pending_dates)))}.")

        results.append(
            PairPerformance(
                ad_id=ad_id,
                scope_id=scope_id,
                scope=scope,
                ad=ad,
                eligible_scope=(scope.eligible == 1),
                ad_spend_cap_usd=ad_cap,
                scope_spend_cap_usd=scope_cap,
                effective_cap_usd=effective_cap,
                remaining_capacity=rem_cap,
                limit_reasons=limit_reasons,
                delivery_ids=delivery_ids,
                impressions=impressions,
                clicks=clicks,
                interactions=interactions,
                video_starts=video_starts,
                spend_usd=spend_usd,
                qualifying_outcomes=qualifying_outcomes,
                primary_name=primary_name,
                primary_unit=primary_unit,
                primary_value=primary_value,
                primary_status=primary_status,
                secondary_name=req.secondary_metric,
                secondary_value=sec_val,
                secondary_numerator=sec_num,
                secondary_denominator=sec_den,
                secondary_status=sec_status,
                secondary_operator=req.secondary_operator,
                secondary_limit=req.secondary_limit_pct,
                meets_limit=meets_limit,
                evidence_quality=ev_quality,
                evidence_notes=ev_notes,
                source_ids=list(dict.fromkeys(source_ids)),
                pending_report_dates=sorted(set(pending_dates)),
            )
        )

    return results


def summarize_ab_tests(evidence: CaseEvidence, pair_perfs: list[PairPerformance]) -> list[dict[str, Any]]:
    """Aggregate completed A/B comparisons visible by as_of with arm-level metrics."""
    if not evidence.ab_test_rows:
        return []

    req = evidence.request
    del_map = {d.delivery_id: d for d in evidence.deliveries}
    out_by_del = defaultdict(list)
    for o in evidence.outcome_reports:
        out_by_del[o.delivery_id].append(o)
    sec_by_del = defaultdict(list)
    for s in evidence.secondary_reports:
        sec_by_del[s.delivery_id].append(s)
    pending_sec_by_del = defaultdict(list)
    for s in evidence.pending_secondary_reports:
        pending_sec_by_del[s.delivery_id].append(s)

    by_comp: dict[str, list[ABTestRow]] = defaultdict(list)
    for row in evidence.ab_test_rows:
        by_comp[row.comparison_id].append(row)

    summaries: list[dict[str, Any]] = []
    for comp_id, rows in sorted(by_comp.items()):
        arms_data: dict[str, list[ABTestRow]] = defaultdict(list)
        for r in rows:
            arms_data[r.arm_id].append(r)

        arm_metrics: dict[str, dict[str, Any]] = {}
        for arm_id, arm_rows in sorted(arms_data.items()):
            dids = [r.delivery_id for r in arm_rows]
            spend = sum(del_map[d].spend_usd for d in dids if d in del_map)
            outcomes = 0
            has_outcomes = False
            for d in dids:
                for o in out_by_del.get(d, []):
                    if o.event == req.success_event and o.count is not None:
                        outcomes += o.count
                        has_outcomes = True
            cpa = round(spend / outcomes, 2) if (has_outcomes and outcomes > 0) else None

            sec_num = 0
            sec_den = 0
            for d in dids:
                for s in sec_by_del.get(d, []):
                    if s.metric == req.secondary_metric and s.numerator is not None and s.denominator:
                        sec_num += s.numerator
                        sec_den += s.denominator
            sec_pct = round(100.0 * sec_num / sec_den, 2) if sec_den > 0 else None
            pending_sec = any(
                s.metric == req.secondary_metric
                for d in dids
                for s in pending_sec_by_del.get(d, [])
            )
            meets = (
                _check_limit(sec_pct, req.secondary_operator, req.secondary_limit_pct)
                if sec_pct is not None
                else None
            )
            ad_ids = sorted({del_map[d].ad_id for d in dids if d in del_map})
            arm_metrics[arm_id] = {
                "arm_id": arm_id,
                "delivery_ids": dids,
                "ad_ids": ad_ids,
                "spend_usd": round(spend, 2),
                "qualifying_outcomes": outcomes if has_outcomes else None,
                "cpa_usd": cpa,
                "secondary_pct": sec_pct,
                "secondary_numerator": sec_num if sec_den > 0 else None,
                "secondary_denominator": sec_den if sec_den > 0 else None,
                "secondary_pending": pending_sec,
                "meets_limit": meets,
            }

        summaries.append(
            {
                "comparison_id": comp_id,
                "arms": sorted(arms_data.keys()),
                "changed_element": rows[0].changed_element or "",
                "held_fixed": rows[0].held_fixed or "",
                "assignment_method": rows[0].assignment_method or "",
                "arm_metrics": arm_metrics,
            }
        )
    return summaries
