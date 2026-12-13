"""Deterministic engineering validator for output records and hard constraints."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from models import CaseEvidence, CaseOutput, PairPerformance


@dataclass
class ValidationResult:
    case_id: str
    passed: bool
    critical_failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def validate_case_output(
    evidence: CaseEvidence,
    pair_perfs: list[PairPerformance],
    output: CaseOutput,
) -> ValidationResult:
    req = evidence.request
    failures: list[str] = []
    warnings: list[str] = []

    perf_map = {(p.ad_id, p.scope_id): p for p in pair_perfs}
    scope_map = {s.scope_id: s for s in evidence.scopes}

    total_alloc = 0.0
    scope_allocs: dict[str, float] = defaultdict(float)

    for alloc in output.allocations_json:
        ad_id = alloc.get("ad_variant_id")
        scope_id = (alloc.get("scope") or {}).get("scope_id")
        amt = float(alloc.get("allocation_usd", -1))

        if amt < 0:
            failures.append(f"Negative allocation {amt} for ({ad_id}, {scope_id}).")
        total_alloc += amt
        if scope_id:
            scope_allocs[scope_id] += amt

        scope = scope_map.get(scope_id)
        if not scope or scope.eligible != 1:
            failures.append(f"Ineligible scope funded: {scope_id}.")

        perf = perf_map.get((ad_id, scope_id))
        if not perf:
            failures.append(f"Funded pair ({ad_id}, {scope_id}) has no performance record.")
            continue
        if perf.meets_limit is not True:
            failures.append(
                f"Secondary limit not met for funded ({ad_id}, {scope_id}): "
                f"status={perf.secondary_status}, meets_limit={perf.meets_limit}."
            )
        if perf.ad_spend_cap_usd is not None and amt > perf.ad_spend_cap_usd + 1e-6:
            failures.append(
                f"Ad spend cap exceeded for ({ad_id}, {scope_id}): {amt} > {perf.ad_spend_cap_usd}."
            )

    for sid, samt in scope_allocs.items():
        sc = scope_map.get(sid)
        if sc and sc.max_spend_usd is not None and samt > sc.max_spend_usd + 1e-6:
            failures.append(f"Scope spend cap exceeded for {sid}: {samt} > {sc.max_spend_usd}.")

    if total_alloc > req.budget_usd + 1e-6:
        failures.append(f"Budget overspent: {total_alloc} > {req.budget_usd}.")

    expected_unalloc = round(req.budget_usd - total_alloc, 2)
    if abs(float(output.unallocated_budget_usd) - expected_unalloc) > 1e-4:
        failures.append(
            f"Unallocated budget mismatch: got {output.unallocated_budget_usd}, expected {expected_unalloc}."
        )

    if not output.evidence_refs_json:
        warnings.append("No evidence_refs_json entries.")
    if not output.rationale.strip():
        failures.append("Empty rationale.")

    return ValidationResult(
        case_id=req.case_id,
        passed=(len(failures) == 0),
        critical_failures=failures,
        warnings=warnings,
    )
