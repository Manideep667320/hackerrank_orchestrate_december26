"""Typed data models for the marketing campaign decision agent."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class MarketingRequest(BaseModel):
    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: Optional[str] = None
    budget_usd: float
    objective: Literal["cost_per_outcome", "max_confirmed_outcomes", "net_value"]
    success_event: str
    outcome_value_usd: Optional[float] = None
    incentive_cost_usd: Optional[float] = None
    secondary_metric: str
    secondary_operator: Literal["<=", ">="]
    secondary_limit_pct: float


class ScopeRecord(BaseModel):
    scope_id: str
    case_id: Optional[str] = None
    country: Optional[str] = None
    region: Optional[str] = None
    audience: Optional[str] = None
    platform: Optional[str] = None
    channel: Optional[str] = None
    device: Optional[str] = None
    os: Optional[str] = None
    language: Optional[str] = None
    age_band: Optional[str] = None
    eligible: Optional[int] = None
    max_spend_usd: Optional[float] = None


class AdRecord(BaseModel):
    ad_id: str
    campaign_id: str
    ad_copy: Optional[str] = None
    cta: Optional[str] = None
    media_path: Optional[str] = None
    ad_source: Optional[str] = None
    brand: Optional[str] = None


class AdLimitRecord(BaseModel):
    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: Optional[float] = None
    remaining_capacity: Optional[int] = None
    effective_on: Optional[str] = None
    reported_on: Optional[str] = None
    reason: Optional[str] = None


class DeliveryRecord(BaseModel):
    delivery_id: str
    scope_id: str
    delivery_date: Optional[str] = None
    impressions: Optional[int] = 0
    clicks: Optional[int] = 0
    interactions: Optional[int] = 0
    video_starts: Optional[int] = None
    spend_usd: Optional[float] = 0.0
    ad_id: str


class OutcomeReportRecord(BaseModel):
    report_id: str
    delivery_id: str
    event: str
    stage: str
    count: Optional[int] = None
    reported_on: Optional[str] = None
    settles_on: Optional[str] = None
    measurement_definition: Optional[str] = None


class SecondaryReportRecord(BaseModel):
    report_id: str
    delivery_id: str
    metric: str
    numerator: Optional[int] = None
    denominator: Optional[int] = None
    window_days: Optional[int] = None
    reported_on: Optional[str] = None
    settles_on: Optional[str] = None


class ABTestRow(BaseModel):
    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: Optional[str] = None
    changed_element: Optional[str] = None
    held_fixed: Optional[str] = None
    reported_on: Optional[str] = None


class VideoSegmentRecord(BaseModel):
    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: Optional[int] = None
    playbacks_at_end: Optional[int] = None
    cta_clicks: Optional[int] = None
    reported_on: Optional[str] = None


class CaseEvidence(BaseModel):
    request: MarketingRequest
    campaign_brief_text: str = ""
    campaign_brief_path: str = ""
    scopes: list[ScopeRecord] = Field(default_factory=list)
    deliveries: list[DeliveryRecord] = Field(default_factory=list)
    excluded_future_deliveries: list[DeliveryRecord] = Field(default_factory=list)
    ads: dict[str, AdRecord] = Field(default_factory=dict)
    peer_ads: dict[str, AdRecord] = Field(default_factory=dict)
    ad_limits: list[AdLimitRecord] = Field(default_factory=list)
    outcome_reports: list[OutcomeReportRecord] = Field(default_factory=list)
    pending_outcome_reports: list[OutcomeReportRecord] = Field(default_factory=list)
    secondary_reports: list[SecondaryReportRecord] = Field(default_factory=list)
    pending_secondary_reports: list[SecondaryReportRecord] = Field(default_factory=list)
    ab_test_rows: list[ABTestRow] = Field(default_factory=list)
    video_segments: list[VideoSegmentRecord] = Field(default_factory=list)


class PairPerformance(BaseModel):
    ad_id: str
    scope_id: str
    scope: ScopeRecord
    ad: Optional[AdRecord] = None
    eligible_scope: bool
    ad_spend_cap_usd: Optional[float] = None
    scope_spend_cap_usd: Optional[float] = None
    effective_cap_usd: Optional[float] = None
    remaining_capacity: Optional[int] = None
    limit_reasons: list[str] = Field(default_factory=list)
    delivery_ids: list[str] = Field(default_factory=list)
    impressions: int = 0
    clicks: int = 0
    interactions: int = 0
    video_starts: int = 0
    spend_usd: float = 0.0
    qualifying_outcomes: Optional[int] = None
    primary_name: str
    primary_unit: str
    primary_value: Optional[float] = None
    primary_status: Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]
    secondary_name: str
    secondary_value: Optional[float] = None
    secondary_numerator: Optional[int] = None
    secondary_denominator: Optional[int] = None
    secondary_status: Literal["confirmed", "pending", "unavailable", "partial_window", "projected"]
    secondary_operator: str
    secondary_limit: float
    meets_limit: Optional[bool] = None
    evidence_quality: Literal["Stronger evidence", "Limited evidence", "Insufficient evidence"]
    evidence_notes: list[str] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)
    pending_report_dates: list[str] = Field(default_factory=list)


class AllocationDecision(BaseModel):
    ad_variant_id: str
    scope: dict[str, str]
    allocation_usd: float


class CaseOutput(BaseModel):
    case_id: str
    allocations_json: list[dict[str, Any]]
    unallocated_budget_usd: float
    decision_metrics_json: list[dict[str, Any]]
    creative_recommendations_json: list[dict[str, Any]]
    comparisons_json: list[dict[str, Any]]
    evidence_refs_json: list[dict[str, Any]]
    rationale: str
