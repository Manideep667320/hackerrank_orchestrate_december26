"""Centralized SQLite and campaign brief evidence retrieval with strict as_of cutoffs."""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from models import (
    ABTestRow,
    AdLimitRecord,
    AdRecord,
    CaseEvidence,
    DeliveryRecord,
    MarketingRequest,
    OutcomeReportRecord,
    ScopeRecord,
    SecondaryReportRecord,
    VideoSegmentRecord,
)


def _is_on_or_before(date_str: str | None, cutoff: str) -> bool:
    """ISO-8601 YYYY-MM-DD lexical date comparison; None means no date restriction."""
    if not date_str:
        return True
    return date_str[:10] <= cutoff[:10]


class DatasetStore:
    """In-memory indexed store loaded from the read-only dataset SQLite DBs and briefs."""

    def __init__(self, dataset_dir: str | Path) -> None:
        self.dataset_dir = Path(dataset_dir)
        self.briefs_by_campaign: dict[str, tuple[str, str]] = {}
        self.scopes_by_case: dict[str, list[ScopeRecord]] = defaultdict(list)
        self.ads_by_id: dict[str, AdRecord] = {}
        self.ads_by_campaign: dict[str, list[AdRecord]] = defaultdict(list)
        self.ad_limits_by_scope_ad: dict[tuple[str, str], list[AdLimitRecord]] = defaultdict(list)
        self.deliveries_by_scope: dict[str, list[DeliveryRecord]] = defaultdict(list)
        self.deliveries_by_id: dict[str, DeliveryRecord] = {}
        self.outcomes_by_delivery: dict[str, list[OutcomeReportRecord]] = defaultdict(list)
        self.secondary_by_delivery: dict[str, list[SecondaryReportRecord]] = defaultdict(list)
        self.ab_tests_by_delivery: dict[str, list[ABTestRow]] = defaultdict(list)
        self.ab_tests_by_comparison: dict[str, list[ABTestRow]] = defaultdict(list)
        self.video_segments_by_delivery: dict[str, list[VideoSegmentRecord]] = defaultdict(list)
        self._load_all()

    def _query_all(self, db_name: str, sql: str) -> list[sqlite3.Row]:
        db_path = self.dataset_dir / db_name
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()

    def _load_all(self) -> None:
        briefs_dir = self.dataset_dir / "campaign_briefs"
        if briefs_dir.exists():
            for md_file in sorted(briefs_dir.glob("*.md")):
                text = md_file.read_text(encoding="utf-8")
                match = re.search(r"Campaign ID\*\*?\s*`([^`]+)`", text)
                if match:
                    cid = match.group(1).strip()
                    self.briefs_by_campaign[cid] = (str(md_file.relative_to(self.dataset_dir)), text)

        for row in self._query_all("case_scopes.sqlite", "SELECT * FROM case_scopes"):
            rec = ScopeRecord(**dict(row))
            self.scopes_by_case[rec.case_id].append(rec)

        for row in self._query_all("ads.sqlite", "SELECT * FROM ads"):
            rec = AdRecord(**dict(row))
            self.ads_by_id[rec.ad_id] = rec
            self.ads_by_campaign[rec.campaign_id].append(rec)

        for row in self._query_all("ad_limits.sqlite", "SELECT * FROM ad_limits"):
            rec = AdLimitRecord(**dict(row))
            self.ad_limits_by_scope_ad[(rec.scope_id, rec.ad_id)].append(rec)

        for row in self._query_all("delivery_report.sqlite", "SELECT * FROM delivery_report"):
            rec = DeliveryRecord(**dict(row))
            self.deliveries_by_scope[rec.scope_id].append(rec)
            self.deliveries_by_id[rec.delivery_id] = rec

        for row in self._query_all("outcome_reports.sqlite", "SELECT * FROM outcome_reports"):
            rec = OutcomeReportRecord(**dict(row))
            self.outcomes_by_delivery[rec.delivery_id].append(rec)

        for row in self._query_all("secondary_reports.sqlite", "SELECT * FROM secondary_reports"):
            rec = SecondaryReportRecord(**dict(row))
            self.secondary_by_delivery[rec.delivery_id].append(rec)

        for row in self._query_all("ab_tests.sqlite", "SELECT * FROM ab_tests"):
            rec = ABTestRow(**dict(row))
            self.ab_tests_by_delivery[rec.delivery_id].append(rec)
            self.ab_tests_by_comparison[rec.comparison_id].append(rec)

        for row in self._query_all("video_segment_metrics.sqlite", "SELECT * FROM video_segment_metrics"):
            rec = VideoSegmentRecord(**dict(row))
            self.video_segments_by_delivery[rec.delivery_id].append(rec)

    def retrieve_case_evidence(self, req: MarketingRequest) -> CaseEvidence:
        as_of = req.as_of
        brief_path, brief_text = self.briefs_by_campaign.get(req.campaign_id, ("", ""))
        scopes = list(self.scopes_by_case.get(req.case_id, []))

        deliveries: list[DeliveryRecord] = []
        excluded_future_deliveries: list[DeliveryRecord] = []
        for scope in scopes:
            for d in self.deliveries_by_scope.get(scope.scope_id, []):
                if _is_on_or_before(d.delivery_date, as_of):
                    deliveries.append(d)
                else:
                    excluded_future_deliveries.append(d)

        delivery_ids = {d.delivery_id for d in deliveries}
        ad_ids = {d.ad_id for d in deliveries}
        # Include campaign ads even if they have 0 deliveries in this case's scopes
        for ad in self.ads_by_campaign.get(req.campaign_id, []):
            if ad.ad_source == "campaign":
                ad_ids.add(ad.ad_id)

        ads: dict[str, AdRecord] = {}
        peer_ads: dict[str, AdRecord] = {}
        for aid in ad_ids:
            if aid in self.ads_by_id:
                ad = self.ads_by_id[aid]
                if ad.ad_source == "peer":
                    peer_ads[aid] = ad
                else:
                    ads[aid] = ad
        for ad in self.ads_by_campaign.get(req.campaign_id, []):
            if ad.ad_source == "peer":
                peer_ads[ad.ad_id] = ad

        ad_limits: list[AdLimitRecord] = []
        for scope in scopes:
            for aid in ad_ids:
                for lim in self.ad_limits_by_scope_ad.get((scope.scope_id, aid), []):
                    if _is_on_or_before(lim.effective_on, as_of) and _is_on_or_before(lim.reported_on, as_of):
                        ad_limits.append(lim)

        outcome_reports: list[OutcomeReportRecord] = []
        pending_outcome_reports: list[OutcomeReportRecord] = []
        for did in delivery_ids:
            for rep in self.outcomes_by_delivery.get(did, []):
                if _is_on_or_before(rep.reported_on, as_of) and _is_on_or_before(rep.settles_on, as_of):
                    outcome_reports.append(rep)
                else:
                    pending_outcome_reports.append(rep)

        secondary_reports: list[SecondaryReportRecord] = []
        pending_secondary_reports: list[SecondaryReportRecord] = []
        for did in delivery_ids:
            for rep in self.secondary_by_delivery.get(did, []):
                if _is_on_or_before(rep.reported_on, as_of) and _is_on_or_before(rep.settles_on, as_of):
                    secondary_reports.append(rep)
                else:
                    pending_secondary_reports.append(rep)

        # Pull full comparisons where any case delivery participates and reported_on <= as_of
        comparison_ids: set[str] = set()
        for did in delivery_ids:
            for row in self.ab_tests_by_delivery.get(did, []):
                if _is_on_or_before(row.reported_on, as_of):
                    comparison_ids.add(row.comparison_id)

        ab_test_rows: list[ABTestRow] = []
        for cid in sorted(comparison_ids):
            for row in self.ab_tests_by_comparison.get(cid, []):
                if _is_on_or_before(row.reported_on, as_of):
                    ab_test_rows.append(row)

        video_segments: list[VideoSegmentRecord] = []
        for did in delivery_ids:
            for seg in self.video_segments_by_delivery.get(did, []):
                if _is_on_or_before(seg.reported_on, as_of):
                    video_segments.append(seg)

        return CaseEvidence(
            request=req,
            campaign_brief_text=brief_text,
            campaign_brief_path=brief_path,
            scopes=scopes,
            deliveries=deliveries,
            excluded_future_deliveries=excluded_future_deliveries,
            ads=ads,
            peer_ads=peer_ads,
            ad_limits=ad_limits,
            outcome_reports=outcome_reports,
            pending_outcome_reports=pending_outcome_reports,
            secondary_reports=secondary_reports,
            pending_secondary_reports=pending_secondary_reports,
            ab_test_rows=ab_test_rows,
            video_segments=video_segments,
        )
