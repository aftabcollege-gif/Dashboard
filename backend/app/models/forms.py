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
    event,
)
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base
from app.models.common import TimestampMixin, gen_uuid, utcnow


class FormDefinition(Base, TimestampMixin):
    """Master dynamic form metadata, lifecycle state, and process/dataset integration."""

    __tablename__ = "form_definitions"
    __table_args__ = (
        UniqueConstraint("organization_id", "slug", name="uq_form_def_org_slug"),
        Index("ix_form_def_org_status", "organization_id", "status", "is_deleted"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    category: Mapped[str] = mapped_column(String(96), default="عمومی", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    active_version_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    linked_process_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="SET NULL"), nullable=True
    )
    linked_step_id: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    linked_dataset_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    settings_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class FormVersion(Base, TimestampMixin):
    """Versioned form schema & validation snapshot preserving historical submission rendering."""

    __tablename__ = "form_versions"
    __table_args__ = (
        UniqueConstraint("form_id", "version_number", name="uq_form_ver_num"),
        Index("ix_form_ver_org_form", "organization_id", "form_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    form_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("form_definitions.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    is_immutable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    changelog: Mapped[str] = mapped_column(Text, default="", nullable=False)
    schema_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class FormSection(Base, TimestampMixin):
    """Multi-page & multi-column form section container with conditional visibility."""

    __tablename__ = "form_sections"
    __table_args__ = (
        UniqueConstraint("form_version_id", "section_key", name="uq_form_sec_key"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    form_version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("form_versions.id", ondelete="CASCADE"), nullable=False
    )
    section_key: Mapped[str] = mapped_column(String(96), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    columns_count: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    visibility_rule_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class FormField(Base, TimestampMixin):
    """Individual form field definition across 25 supported types with validation & formulas."""

    __tablename__ = "form_fields"
    __table_args__ = (
        UniqueConstraint("form_version_id", "field_key", name="uq_form_field_key"),
        Index("ix_form_field_ver_order", "form_version_id", "order_index"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    form_version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("form_versions.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("form_sections.id", ondelete="SET NULL"), nullable=True
    )
    field_key: Mapped[str] = mapped_column(String(96), nullable=False)
    label: Mapped[str] = mapped_column(String(220), nullable=False)
    field_type: Mapped[str] = mapped_column(String(48), nullable=False)
    placeholder: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    help_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    default_value_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_required: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_readonly: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_unique: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    width_cols: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    options_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    validation_rules_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    visibility_rule_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    required_rule_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    dependency_rule_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    formula_expression: Mapped[str] = mapped_column(Text, default="", nullable=False)
    lookup_config_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class FormPermission(Base, TimestampMixin):
    """Per-form ACL separating submit from view_submissions across user/role/group/org_unit."""

    __tablename__ = "form_permissions"
    __table_args__ = (
        Index("ix_form_perm_lookup", "organization_id", "form_id", "subject_type", "subject_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    form_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("form_definitions.id", ondelete="CASCADE"), nullable=False
    )
    subject_type: Mapped[str] = mapped_column(String(24), nullable=False)
    subject_id: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    effect: Mapped[str] = mapped_column(String(16), default="allow", nullable=False)
    row_scope: Mapped[str] = mapped_column(String(32), default="own_only", nullable=False)


class FormSubmission(Base, TimestampMixin):
    """Submitted or draft form entry with tracking code, duplicate prevention, and process link."""

    __tablename__ = "form_submissions"
    __table_args__ = (
        UniqueConstraint("organization_id", "tracking_code", name="uq_form_sub_tracking"),
        Index("ix_form_sub_org_form", "organization_id", "form_id", "status", "is_deleted"),
        Index("ix_form_sub_dedup", "form_id", "dedup_signature"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    form_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("form_definitions.id", ondelete="CASCADE"), nullable=False
    )
    form_version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("form_versions.id", ondelete="CASCADE"), nullable=False
    )
    tracking_code: Mapped[str] = mapped_column(String(64), nullable=False)
    dedup_signature: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="submitted", nullable=False)
    submitted_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    submitter_org_unit: Mapped[str] = mapped_column(String(140), default="", nullable=False)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    data_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    linked_process_instance_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class FormSubmissionValue(Base, TimestampMixin):
    """Typed normalized EAV index for fast querying, duplicate check, and BI export."""

    __tablename__ = "form_submission_values"
    __table_args__ = (
        Index("ix_form_sub_val_sub", "submission_id", "field_key"),
        Index("ix_form_sub_val_key", "organization_id", "field_key"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    submission_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("form_submissions.id", ondelete="CASCADE"), nullable=False
    )
    field_key: Mapped[str] = mapped_column(String(96), nullable=False)
    field_type: Mapped[str] = mapped_column(String(48), nullable=False)
    value_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    value_number: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    value_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    value_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class FormSubmissionAttachment(Base, TimestampMixin):
    """Validated file attachment stored securely outside webroot with SHA-256 checksum."""

    __tablename__ = "form_submission_attachments"
    __table_args__ = (
        Index("ix_form_att_sub", "submission_id", "field_key"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    submission_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("form_submissions.id", ondelete="CASCADE"), nullable=False
    )
    field_key: Mapped[str] = mapped_column(String(96), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    uploaded_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class FormAuditLog(Base):
    """Immutable audit log dedicated to form design, permissions, and submission changes."""

    __tablename__ = "form_audit_logs"
    __table_args__ = (
        Index("ix_form_audit_org_form", "organization_id", "form_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    form_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    submission_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    username: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="success", nullable=False)
    before_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    after_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    details_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class FormValidationTelemetry(Base):
    """Non-sensitive form validation telemetry (stores only form/field/error_code — NEVER field values or PII)."""

    __tablename__ = "form_validation_telemetry"
    __table_args__ = (
        Index("ix_form_tel_org_form", "organization_id", "form_name", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    form_name: Mapped[str] = mapped_column(String(120), nullable=False)
    route: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    field_key: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    error_code: Mapped[str] = mapped_column(String(80), nullable=False)
    source: Mapped[str] = mapped_column(String(24), default="client", nullable=False)
    locale: Mapped[str] = mapped_column(String(16), default="fa", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


@event.listens_for(FormAuditLog, "before_update")
def _prevent_form_audit_log_update(mapper, connection, target):
    raise ValueError("FormAuditLog entries are immutable and cannot be modified")


@event.listens_for(FormAuditLog, "before_delete")
def _prevent_form_audit_log_delete(mapper, connection, target):
    raise ValueError("FormAuditLog entries are immutable and cannot be deleted")
