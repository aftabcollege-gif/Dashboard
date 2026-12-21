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


class ProcessDefinition(Base, TimestampMixin):
    """Master BPMN process catalog entity with soft delete and active version pointer."""

    __tablename__ = "process_definitions"
    __table_args__ = (
        UniqueConstraint("organization_id", "code", name="uq_proc_def_org_code"),
        Index("ix_proc_def_org_status", "organization_id", "status", "is_deleted"),
        Index("ix_proc_def_org_ds_proc", "organization_id", "linked_dataset_id", "source_process_name", "is_deleted"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(96), nullable=False)
    name: Mapped[str] = mapped_column(String(220), nullable=False)
    source_process_name: Mapped[Optional[str]] = mapped_column(String(240), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    category: Mapped[str] = mapped_column(String(96), default="عملیاتی", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    active_version_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    owner_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    linked_dataset_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    tags_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    settings_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class ProcessSourceImage(Base, TimestampMixin):
    """Immutable original uploaded diagram image/PDF plus non-destructive preprocessing state."""

    __tablename__ = "process_source_images"
    __table_args__ = (
        Index("ix_proc_src_img_org", "organization_id", "is_deleted"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="SET NULL"), nullable=True
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(96), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sha256_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    original_file_path: Mapped[str] = mapped_column(Text, nullable=False)
    processed_file_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    page_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    selected_page: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    width_px: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    height_px: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    preprocess_config_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    uploaded_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class ProcessVersion(Base, TimestampMixin):
    """Versioned BPMN 2.0 specification; published versions are immutable unless explicit override."""

    __tablename__ = "process_versions"
    __table_args__ = (
        UniqueConstraint("process_id", "version_number", name="uq_proc_ver_num"),
        Index("ix_proc_ver_org_proc", "organization_id", "process_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="draft", nullable=False)
    is_immutable: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    changelog: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    schematic_mode: Mapped[str] = mapped_column(String(32), default="bpmn_xml", nullable=False)
    source_image_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_source_images.id", ondelete="SET NULL"), nullable=True
    )
    bpmn_xml: Mapped[str] = mapped_column(Text, default="", nullable=False)
    image_regions_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class ProcessDiagram(Base, TimestampMixin):
    """Stored diagram XML, SVG snapshot & viewport metadata linked 1:1 with a ProcessVersion."""

    __tablename__ = "process_diagrams"
    __table_args__ = (
        UniqueConstraint("process_version_id", name="uq_proc_diagram_ver"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_versions.id", ondelete="CASCADE"), nullable=False
    )
    bpmn_xml: Mapped[str] = mapped_column(Text, default="", nullable=False)
    svg_preview: Mapped[str] = mapped_column(Text, default="", nullable=False)
    viewport_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ProcessExtractionJob(Base, TimestampMixin):
    """Image-to-BPMN OCR & Vision AI extraction job record."""

    __tablename__ = "process_extraction_jobs"
    __table_args__ = (
        Index("ix_proc_extract_org_status", "organization_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    source_image_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_source_images.id", ondelete="CASCADE"), nullable=False
    )
    background_job_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("background_jobs.id", ondelete="SET NULL"), nullable=True
    )
    target_process_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="queued", nullable=False)
    provider_mode: Mapped[str] = mapped_column(String(48), default="local_cv_ocr", nullable=False)
    language_hint: Mapped[str] = mapped_column(String(24), default="fa+en", nullable=False)
    overall_confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    warnings_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    extracted_bpmn_xml: Mapped[str] = mapped_column(Text, default="", nullable=False)
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class ProcessExtractionElement(Base, TimestampMixin):
    """Detected element/edge/lane from Image-to-BPMN with bounding box, confidence & ambiguity flags."""

    __tablename__ = "process_extraction_elements"
    __table_args__ = (
        Index("ix_proc_ext_elem_job", "extraction_job_id", "element_type"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    extraction_job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_extraction_jobs.id", ondelete="CASCADE"), nullable=False
    )
    element_key: Mapped[str] = mapped_column(String(96), nullable=False)
    element_type: Mapped[str] = mapped_column(String(48), nullable=False)
    label: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    role_or_lane: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    source_ref: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    target_ref: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    condition_expression: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    bbox_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_ambiguous: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    warning_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    raw_ocr_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    user_edited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class ProcessLane(Base, TimestampMixin):
    """Pools & Swimlanes inside a ProcessVersion mapping to org units and roles."""

    __tablename__ = "process_lanes"
    __table_args__ = (
        UniqueConstraint("process_version_id", "lane_key", name="uq_proc_lane_key"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_versions.id", ondelete="CASCADE"), nullable=False
    )
    lane_key: Mapped[str] = mapped_column(String(96), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    lane_type: Mapped[str] = mapped_column(String(32), default="lane", nullable=False)
    parent_lane_key: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    org_unit: Mapped[str] = mapped_column(String(140), default="", nullable=False)
    role_name: Mapped[str] = mapped_column(String(140), default="", nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ProcessActivity(Base, TimestampMixin):
    """Normalized BPMN node (Task/Event/Gateway/SubProcess) preserving stable_step_id across renames."""

    __tablename__ = "process_activities"
    __table_args__ = (
        UniqueConstraint("process_version_id", "bpmn_element_id", name="uq_proc_act_ver_elem"),
        Index("ix_proc_act_stable", "organization_id", "stable_step_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_versions.id", ondelete="CASCADE"), nullable=False
    )
    stable_step_id: Mapped[str] = mapped_column(String(96), nullable=False, default=gen_uuid)
    bpmn_element_id: Mapped[str] = mapped_column(String(96), nullable=False)
    name: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    activity_type: Mapped[str] = mapped_column(String(48), default="userTask", nullable=False)
    lane_key: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    owner_role: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    org_unit: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    sla_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    standard_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_critical: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ProcessFlow(Base, TimestampMixin):
    """Sequence, Message, and Association flows connecting BPMN activities."""

    __tablename__ = "process_flows"
    __table_args__ = (
        UniqueConstraint("process_version_id", "bpmn_element_id", name="uq_proc_flow_ver_elem"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_version_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_versions.id", ondelete="CASCADE"), nullable=False
    )
    bpmn_element_id: Mapped[str] = mapped_column(String(96), nullable=False)
    flow_type: Mapped[str] = mapped_column(String(32), default="sequenceFlow", nullable=False)
    source_element_id: Mapped[str] = mapped_column(String(96), nullable=False)
    target_element_id: Mapped[str] = mapped_column(String(96), nullable=False)
    label: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    condition_expression: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    order_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ProcessDatasetLink(Base, TimestampMixin):
    """Links a ProcessDefinition to an offline Excel Dataset or online DataSource with 18-column mapping."""

    __tablename__ = "process_dataset_links"
    __table_args__ = (
        Index("ix_proc_ds_link_org_proc", "organization_id", "process_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="CASCADE"), nullable=False
    )
    process_version_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_versions.id", ondelete="SET NULL"), nullable=True
    )
    source_mode: Mapped[str] = mapped_column(String(32), default="offline_dataset", nullable=False)
    dataset_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    data_source_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True
    )
    table_or_query: Mapped[str] = mapped_column(Text, default="", nullable=False)
    column_mapping_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confirmed_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    provenance_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ProcessActivityMapping(Base, TimestampMixin):
    """Links BPMN stable_step_id <-> Excel/data step labels supporting 1:1, 1:N, N:1 and confidence."""

    __tablename__ = "process_activity_mappings"
    __table_args__ = (
        Index("ix_proc_act_map_link", "link_id", "stable_step_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    link_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_dataset_links.id", ondelete="CASCADE"), nullable=False
    )
    process_activity_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_activities.id", ondelete="SET NULL"), nullable=True
    )
    stable_step_id: Mapped[str] = mapped_column(String(96), nullable=False)
    bpmn_element_id: Mapped[str] = mapped_column(String(96), default="", nullable=False)
    bpmn_step_label: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    excel_step_name: Mapped[str] = mapped_column(String(240), nullable=False)
    match_type: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    relation_cardinality: Mapped[str] = mapped_column(String(16), default="1:1", nullable=False)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    confirmed_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)


class ProcessMappingReview(Base, TimestampMixin):
    """Audit snapshot of user review/confirmation of BPMN-to-Excel step matching."""

    __tablename__ = "process_mapping_reviews"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    link_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_dataset_links.id", ondelete="CASCADE"), nullable=False
    )
    reviewer_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), default="confirmed", nullable=False)
    matched_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unmatched_bpmn_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unmatched_excel_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    review_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ProcessInstance(Base, TimestampMixin):
    """Live process instance created from form submissions, imports, or online connectors."""

    __tablename__ = "process_instances"
    __table_args__ = (
        UniqueConstraint("organization_id", "case_code", name="uq_proc_inst_org_case"),
        Index("ix_proc_inst_org_proc", "organization_id", "process_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="CASCADE"), nullable=False
    )
    process_version_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_versions.id", ondelete="SET NULL"), nullable=True
    )
    case_code: Mapped[str] = mapped_column(String(120), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), default="form_submission", nullable=False)
    form_submission_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("form_submissions.id", ondelete="SET NULL"), nullable=True
    )
    current_step_id: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    owner_user_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    org_unit: Mapped[str] = mapped_column(String(140), default="", nullable=False)
    attributes_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ProcessInstanceEvent(Base, TimestampMixin):
    """Individual step event in a ProcessInstance trace."""

    __tablename__ = "process_instance_events"
    __table_args__ = (
        Index("ix_proc_inst_ev_inst", "instance_id", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    instance_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_instances.id", ondelete="CASCADE"), nullable=False
    )
    stable_step_id: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    activity_name: Mapped[str] = mapped_column(String(240), nullable=False)
    actor_name: Mapped[str] = mapped_column(String(180), default="", nullable=False)
    org_unit: Mapped[str] = mapped_column(String(140), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(48), default="active", nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    wait_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    processing_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sla_hours: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_rework: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    source_ref: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    raw_payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ProcessBottleneckRule(Base, TimestampMixin):
    """Versioned, AST-validated composite bottleneck scoring formula for a process or organization."""

    __tablename__ = "process_bottleneck_rules"
    __table_args__ = (
        Index("ix_proc_bn_rule_org_proc", "organization_id", "process_id", "is_active"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="CASCADE"), nullable=True
    )
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    formula_expression: Mapped[str] = mapped_column(Text, nullable=False)
    weights_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    warning_threshold: Mapped[float] = mapped_column(Float, default=45.0, nullable=False)
    critical_threshold: Mapped[float] = mapped_column(Float, default=82.0, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(32), default="validated", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class ProcessAnalysisSnapshot(Base, TimestampMixin):
    """Persisted 18-KPI Process Mining & Conformance analysis run with data provenance."""

    __tablename__ = "process_analysis_snapshots"
    __table_args__ = (
        Index("ix_proc_snap_org_proc", "organization_id", "process_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="SET NULL"), nullable=True
    )
    process_version_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_versions.id", ondelete="SET NULL"), nullable=True
    )
    link_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_dataset_links.id", ondelete="SET NULL"), nullable=True
    )
    dataset_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True
    )
    source_mode: Mapped[str] = mapped_column(String(32), default="offline_dataset", nullable=False)
    total_rows: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_cases: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    conformance_rate: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    summary_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    kpis_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    uncomputable_metrics_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    variants_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    transitions_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class ProcessBottleneckResult(Base, TimestampMixin):
    """Per-step 18-KPI metrics and 5-level bottleneck result linked to a ProcessAnalysisSnapshot."""

    __tablename__ = "process_bottleneck_results"
    __table_args__ = (
        Index("ix_proc_bn_res_snap", "snapshot_id", "rank_order"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_analysis_snapshots.id", ondelete="CASCADE"), nullable=False
    )
    stable_step_id: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    bpmn_element_id: Mapped[Optional[str]] = mapped_column(String(96), nullable=True)
    step_name: Mapped[str] = mapped_column(String(240), nullable=False)
    kpis_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    bottleneck_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    bottleneck_level: Mapped[str] = mapped_column(String(32), default="normal", nullable=False)
    rank_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class ProcessDeviation(Base, TimestampMixin):
    """Detected or user-annotated conformance deviation (skip, loop, rework, unexpected transition)."""

    __tablename__ = "process_deviations"
    __table_args__ = (
        Index("ix_proc_dev_snap", "snapshot_id", "deviation_type"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("process_analysis_snapshots.id", ondelete="CASCADE"), nullable=False
    )
    process_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="SET NULL"), nullable=True
    )
    deviation_type: Mapped[str] = mapped_column(String(48), nullable=False)
    case_code: Mapped[str] = mapped_column(String(120), default="", nullable=False)
    from_step: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    to_step: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    expected_step: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    severity: Mapped[str] = mapped_column(String(24), default="medium", nullable=False)
    frequency: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_user_override: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    override_layer_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class ProcessImprovementSuggestion(Base, TimestampMixin):
    """Evidence-backed AI process improvement recommendation requiring explicit user approval."""

    __tablename__ = "process_improvement_suggestions"
    __table_args__ = (
        Index("ix_proc_sugg_org_proc", "organization_id", "process_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    snapshot_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_analysis_snapshots.id", ondelete="SET NULL"), nullable=True
    )
    process_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("process_definitions.id", ondelete="SET NULL"), nullable=True
    )
    target_step_name: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    category: Mapped[str] = mapped_column(String(64), default="sla_tuning", nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, default="", nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    expected_impact_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="proposed", nullable=False)
    approved_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AnalyticalAnnotationLayer(Base, TimestampMixin):
    """Layered, versioned analytical edits (actual paths, deviations, hypotheses, correlations)
    preserving immutable raw events and requiring documented evidence to claim causation."""

    __tablename__ = "analytical_annotation_layers"
    __table_args__ = (
        Index("ix_ann_layer_org_dom", "organization_id", "domain", "target_ref_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=gen_uuid)
    organization_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    domain: Mapped[str] = mapped_column(String(32), default="process_intel", nullable=False)
    target_ref_id: Mapped[str] = mapped_column(String(120), nullable=False)
    layer_type: Mapped[str] = mapped_column(String(48), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    title: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    is_approved_causation: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    approval_evidence: Mapped[str] = mapped_column(Text, default="", nullable=False)
    approved_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str] = mapped_column(Text, default="", nullable=False)
    before_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    after_json: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    impact_preview_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    parent_annotation_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_by: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
