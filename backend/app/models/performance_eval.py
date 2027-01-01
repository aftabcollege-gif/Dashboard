from datetime import datetime
from typing import Optional
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base
from app.models.common import TimestampMixin, gen_uuid, utcnow


class PerfEvalConfigVersion(Base, TimestampMixin):
    """Versioned governance, mapping, weights, thresholds & calendar configuration for Performance Evaluation."""

    __tablename__ = "perf_eval_config_versions"
    __table_args__ = (
        Index("ix_perf_cfg_org_ds_active", "organization_id", "dataset_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("datasets.id", ondelete="CASCADE"), nullable=True, index=True
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    changelog: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    # Canonical 14-field mapping overrides
    field_mapping_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # 5 scoring components: sla_compliance, throughput, overdue_control, quality_rework, period_improvement
    weights_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Governance & fairness thresholds: min_sample_events, min_sample_cases, k_anonymity_min,
    # near_sla_ratio, severe_sla_ratio, missing_component_policy, min_coverage_pct, overdue_dwell_policy, outlier_mode
    thresholds_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Working hours & official holidays calendar (Jalali YYYY/MM/DD list + shift window + workdays)
    working_calendar_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Explicit office -> deputy mapping when dataset lacks deputy column
    office_to_deputy_map_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Explicit status value overrides -> finished / in_progress
    status_mapping_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    # Confirmed terminal steps / completion rule
    completion_rule_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class PerfEvalOrgAssignment(Base, TimestampMixin):
    """Time-bounded historical organizational attribution for assignees (individual -> office -> deputy)."""

    __tablename__ = "perf_eval_org_assignments"
    __table_args__ = (
        Index("ix_perf_assign_org_person", "organization_id", "assignee_name"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    assignee_name: Mapped[str] = mapped_column(String(200), nullable=False)
    org_post: Mapped[Optional[str]] = mapped_column(String(160), nullable=True)
    office_name: Mapped[str] = mapped_column(String(200), nullable=False)
    deputy_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_to: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    source: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class PerfEvalScopeBinding(Base, TimestampMixin):
    """Server-authoritative performance evaluation scope binding for users (beyond free-text profile)."""

    __tablename__ = "perf_eval_scope_bindings"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_perf_scope_org_user"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role_level: Mapped[str] = mapped_column(String(32), default="regular_user", nullable=False)
    assignee_aliases_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    allowed_offices_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    allowed_deputies_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    mask_individual_names: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class PerfEvalAlertRule(Base, TimestampMixin):
    """Configurable alert thresholds for smart performance evaluation monitoring."""

    __tablename__ = "perf_eval_alert_rules"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    title_fa: Mapped[str] = mapped_column(String(240), nullable=False)
    metric_key: Mapped[str] = mapped_column(String(80), nullable=False)
    operator: Mapped[str] = mapped_column(String(16), default="gt", nullable=False)  # gt | lt | gte | lte
    threshold_value: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(24), default="warning", nullable=False)  # info | warning | critical
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class PerfEvalAlertState(Base, TimestampMixin):
    """Human review/resolution tracking for deterministic smart alerts (prevents alert fatigue)."""

    __tablename__ = "perf_eval_alert_states"
    __table_args__ = (
        UniqueConstraint("organization_id", "signal_fingerprint", name="uq_perf_alert_fingerprint"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    signal_fingerprint: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="acknowledged", nullable=False)
    note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    resolved_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    resolved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PerfEvalAppeal(Base, TimestampMixin):
    """Human review / appeal / data correction request workflow for analytical fairness."""

    __tablename__ = "perf_eval_appeals"
    __table_args__ = (
        Index("ix_perf_appeals_org_status", "organization_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    dataset_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)  # individual | office | deputy | case
    entity_name: Mapped[str] = mapped_column(String(240), nullable=False)
    object_id: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    period_label: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    reason_category: Mapped[str] = mapped_column(String(64), default="other", nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    submitted_by_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    submitted_by_username: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="open", nullable=False)
    reviewer_user_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    reviewer_username: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    review_note: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class PerfEvalSavedPreset(Base, TimestampMixin):
    """Saved personal/shared filter, layout and chart-type presets for Performance Evaluation pages."""

    __tablename__ = "perf_eval_saved_presets"
    __table_args__ = (
        Index("ix_perf_presets_org_user_page", "organization_id", "user_id", "page_key"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_key: Mapped[str] = mapped_column(String(48), nullable=False)  # individual | office | deputy | compare | bottlenecks | executive_report
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
