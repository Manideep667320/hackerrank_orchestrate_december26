"""LLM-assisted creative, proposed-test, and rationale synthesis grounded in deterministic facts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from llm_client import GeminiClient
from models import CaseEvidence, CaseOutput, PairPerformance

PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "case_synthesis.txt"


def _ms_to_ts(ms: int) -> str:
    sec = ms / 1000.0
    mins = int(sec // 60)
    rem = sec - mins * 60
    if rem == int(rem):
        return f"{mins:02d}:{int(rem):02d}"
    return f"{mins:02d}:{rem:04.1f}"


def enrich_with_llm(
    llm: GeminiClient,
    evidence: CaseEvidence,
    pair_perfs: list[PairPerformance],
    ab_summaries: list[dict[str, Any]],
    base_output: CaseOutput,
    use_media: bool = True,
) -> CaseOutput:
    req = evidence.request
    q_lower = req.question.lower()

    # Only inspect media files when question touches creative/visual/video/copy/test/brief
    wants_creative = any(
        kw in q_lower
        for kw in (
            "creative", "video", "opening", "shot", "image", "still", "photo",
            "copy", "headline", "cta", "sentence", "wording", "brief", "test", "experiment",
        )
    )

    # Summarize placements concisely
    placement_lines: list[str] = []
    for p in pair_perfs:
        if not p.delivery_ids and p.ad_spend_cap_usd is None:
            continue
        placement_lines.append(
            f"- {p.ad_id} @ {p.scope_id} (eligible={p.eligible_scope}, region={p.scope.region}, "
            f"audience={p.scope.audience}, cap={p.effective_cap_usd}, spend={p.spend_usd}, "
            f"outcomes={p.qualifying_outcomes}, {p.primary_name}={p.primary_value}({p.primary_status}), "
            f"{p.secondary_name}={p.secondary_value}%({p.secondary_status}), meets_limit={p.meets_limit}, "
            f"pending_dates={p.pending_report_dates})"
        )

    # Summarize creatives + optional cached multimodal inspection
    del_to_ad = {d.delivery_id: d.ad_id for d in evidence.deliveries}
    segs_by_ad: dict[str, list[str]] = {}
    for seg in evidence.video_segments:
        aid = del_to_ad.get(seg.delivery_id, "unknown")
        ts = f"{_ms_to_ts(seg.segment_start_ms)}–{_ms_to_ts(seg.segment_end_ms)}"
        segs_by_ad.setdefault(aid, []).append(
            f"{seg.segment_report_id} ({ts}, starts={seg.playbacks_at_start}, "
            f"ends={seg.playbacks_at_end}, cta_clicks={seg.cta_clicks})"
        )

    creative_lines: list[str] = []
    relevant_ad_ids = {p.ad_id for p in pair_perfs if p.delivery_ids or p.ad_spend_cap_usd is not None}
    for aid in sorted(relevant_ad_ids):
        ad = evidence.ads.get(aid)
        if not ad:
            continue
        media_desc = ""
        if use_media and wants_creative and ad.media_path:
            media_desc = llm.inspect_media(ad.media_path)
        seg_txt = "; ".join(segs_by_ad.get(aid, []))
        creative_lines.append(
            f"- {aid}: copy={json.dumps(ad.ad_copy, ensure_ascii=False)}, cta={json.dumps(ad.cta)}, "
            f"media={ad.media_path}"
            + (f", visual_summary={json.dumps(media_desc, ensure_ascii=False)}" if media_desc else "")
            + (f", video_segments=[{seg_txt}]" if seg_txt else "")
        )

    peer_lines: list[str] = []
    if wants_creative and evidence.peer_ads:
        for pid, pad in sorted(evidence.peer_ads.items())[:3]:
            peer_lines.append(
                f"- {pid} ({pad.brand}): copy={json.dumps(pad.ad_copy, ensure_ascii=False)}, cta={json.dumps(pad.cta)}"
            )

    template = PROMPT_PATH.read_text(encoding="utf-8")
    prompt = template.format(
        case_id=req.case_id,
        campaign_id=req.campaign_id,
        as_of=req.as_of,
        decision_deadline=req.decision_deadline or "None",
        budget_usd=req.budget_usd,
        objective=req.objective,
        secondary_metric=req.secondary_metric,
        secondary_operator=req.secondary_operator,
        secondary_limit_pct=req.secondary_limit_pct,
        question=req.question,
        allocations_json=json.dumps(base_output.allocations_json, ensure_ascii=False),
        unallocated_budget_usd=base_output.unallocated_budget_usd,
        placements_summary="\n".join(placement_lines) or "None",
        ab_summary=json.dumps(ab_summaries, ensure_ascii=False) if ab_summaries else "None",
        creatives_summary="\n".join(creative_lines) or "None",
        peer_summary="\n".join(peer_lines) or "None",
    )

    res = llm.synthesize_case(f"v1:{req.case_id}", prompt)

    # Merge LLM creative recommendations (validated as list of dicts)
    cr_raw = res.get("creative_recommendations")
    creative_recs = (
        [x for x in cr_raw if isinstance(x, dict)]
        if isinstance(cr_raw, list)
        else base_output.creative_recommendations_json
    )

    # Keep deterministic analyzed A/B tests, replace proposed test with LLM's if provided
    analyzed_cmps = [c for c in base_output.comparisons_json if c.get("status") == "analyzed"]
    prop_cmp = res.get("proposed_comparison")
    comparisons = list(analyzed_cmps)
    if isinstance(prop_cmp, dict):
        prop_cmp["status"] = "proposed"
        prop_cmp["comparison_id"] = None
        # Deterministically enforce available_for_test_usd and fits_budget if estimated_cost_usd is given
        if "estimated_cost_usd" in prop_cmp and prop_cmp["estimated_cost_usd"] is not None:
            try:
                est = round(float(prop_cmp["estimated_cost_usd"]), 2)
                avail = round(float(base_output.unallocated_budget_usd), 2)
                prop_cmp["estimated_cost_usd"] = int(est) if est == int(est) else est
                prop_cmp["available_for_test_usd"] = int(avail) if avail == int(avail) else avail
                prop_cmp["fits_budget"] = est <= avail
            except (TypeError, ValueError):
                pass
        comparisons.append(prop_cmp)

    rationale = str(res.get("rationale") or "").strip() or base_output.rationale

    # Add cited creative source_ids to evidence_refs_json if not already present
    ev_refs = list(base_output.evidence_refs_json)
    seen_ids = {r.get("source_id") for r in ev_refs}
    for rec in creative_recs:
        src = rec.get("source_id")
        if src and src not in seen_ids:
            seen_ids.add(src)
            ev_refs.append({"source_id": src, "detail": f"Creative evidence for {rec.get('ad_variant_id')}."})

    return CaseOutput(
        case_id=base_output.case_id,
        allocations_json=base_output.allocations_json,
        unallocated_budget_usd=base_output.unallocated_budget_usd,
        decision_metrics_json=base_output.decision_metrics_json,
        creative_recommendations_json=creative_recs,
        comparisons_json=comparisons,
        evidence_refs_json=ev_refs,
        rationale=rationale,
    )
