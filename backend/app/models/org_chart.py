from datetime import datetime
from typing import Optional
from sqlalchemy import (
    Boolean,
    DateTime,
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
from app.models.common import TimestampMixin, gen_uuid


class OrgChartSource(Base, TimestampMixin):
    """Dynamic, zero-hardcode configuration connecting org chart & personnel to a DataSource SQL Query or Dataset."""

    __tablename__ = "org_chart_sources"
    __table_args__ = (
        Index("ix_org_chart_src_org", "organization_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    source_mode: Mapped[str] = mapped_column(String(32), default="datasource_query", nullable=False)  # datasource_query | dataset | manual
    data_source_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True
    )
    dataset_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    sql_query: Mapped[str] = mapped_column(Text, default="", nullable=False)
    personnel_sql_query: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source_table: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    mapping_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_sync_summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    last_validation_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    enforce_mandatory_scope: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class OrgChartUnit(Base, TimestampMixin):
    """Canonical organizational tree node synchronized from source query or managed manually in Admin UI."""

    __tablename__ = "org_chart_units"
    __table_args__ = (
        UniqueConstraint("organization_id", "external_unit_id", name="uq_org_chart_unit_ext"),
        Index("ix_org_chart_unit_org_parent", "organization_id", "parent_unit_id"),
        Index("ix_org_chart_unit_org_level", "organization_id", "unit_level", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    source_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("org_chart_sources.id", ondelete="SET NULL"), nullable=True
    )
    external_unit_id: Mapped[str] = mapped_column(String(140), nullable=False)
    parent_external_id: Mapped[Optional[str]] = mapped_column(String(140), nullable=True)
    parent_unit_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("org_chart_units.id", ondelete="SET NULL"), nullable=True
    )
    unit_name: Mapped[str] = mapped_column(String(220), nullable=False)
    unit_level: Mapped[str] = mapped_column(String(64), default="unit", nullable=False)
    level_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    dataset_match_values_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class OrgChartAssignment(Base, TimestampMixin):
    """Personnel and system-user positional mapping onto organizational units for recursive backend data scoping."""

    __tablename__ = "org_chart_assignments"
    __table_args__ = (
        Index("ix_org_chart_asg_org_user", "organization_id", "user_id", "is_active"),
        Index("ix_org_chart_asg_unit", "unit_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    unit_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("org_chart_units.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    external_person_id: Mapped[Optional[str]] = mapped_column(String(140), nullable=True)
    person_name: Mapped[str] = mapped_column(String(200), default="", nullable=False)
    username: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    position_title: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    position_role: Mapped[str] = mapped_column(String(48), default="staff", nullable=False)  # head|manager|deputy|supervisor|staff
    scope_mode: Mapped[str] = mapped_column(String(32), default="self_only", nullable=False)  # subtree|self_only|custom
    dataset_match_values_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class OrgSecuritySetting(Base, TimestampMixin):
    """Persisted single-source-of-truth security & session policy per organization (survives service restarts)."""

    __tablename__ = "org_security_settings"
    __table_args__ = (
        UniqueConstraint("organization_id", name="uq_org_security_setting_org"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    session_idle_timeout_minutes: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    session_warning_seconds: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    allow_session_extend: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    enforce_org_chart_rls: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
