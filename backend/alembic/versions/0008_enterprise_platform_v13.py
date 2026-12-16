"""Enterprise platform v1.3.0 schema upgrade (Image-to-BPMN, BPMN Designer & Versioning, 18-KPI Process Mining, Dynamic Form Builder, Layered Analytical Annotations, Job Cancellation & Preferences)

Revision ID: 0008_enterprise_platform_v13
Revises: 0007_enterprise_platform_v12
Create Date: 2026-11-16 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0008_enterprise_platform_v13"
down_revision: Union[str, None] = "0007_enterprise_platform_v12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(insp, table: str) -> set[str]:
    return {c["name"] for c in insp.get_columns(table)}


def _fk_names(insp, table: str) -> set[str]:
    return {fk["name"] for fk in insp.get_foreign_keys(table) if fk.get("name")}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    # 1. Additive columns on existing tables
    if "user_profiles" in tables:
        cols = _col_names(insp, "user_profiles")
        with op.batch_alter_table("user_profiles", schema=None) as batch_op:
            if "preferences_json" not in cols:
                batch_op.add_column(sa.Column("preferences_json", sa.JSON(), nullable=False, server_default="{}"))

    if "datasets" in tables:
        cols = _col_names(insp, "datasets")
        with op.batch_alter_table("datasets", schema=None) as batch_op:
            if "source_mode" not in cols:
                batch_op.add_column(sa.Column("source_mode", sa.String(length=32), nullable=False, server_default="offline_file"))
            if "provenance_json" not in cols:
                batch_op.add_column(sa.Column("provenance_json", sa.JSON(), nullable=False, server_default="{}"))

    if "background_jobs" in tables:
        cols = _col_names(insp, "background_jobs")
        fks = _fk_names(insp, "background_jobs")
        with op.batch_alter_table("background_jobs", schema=None) as batch_op:
            if "cancel_requested" not in cols:
                batch_op.add_column(sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()))
            if "cancelled_at" not in cols:
                batch_op.add_column(sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))
            if "cancelled_by" not in cols:
                batch_op.add_column(sa.Column("cancelled_by", sa.String(length=64), nullable=True))
            if "job_metadata_json" not in cols:
                batch_op.add_column(sa.Column("job_metadata_json", sa.JSON(), nullable=False, server_default="{}"))
            if "fk_bg_job_cancelled_by" not in fks:
                batch_op.create_foreign_key(
                    "fk_bg_job_cancelled_by", "users", ["cancelled_by"], ["id"], ondelete="SET NULL"
                )

    # 2. Process Definitions & Image-to-BPMN tables
    if "process_definitions" not in tables:
        op.create_table(
            "process_definitions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("code", sa.String(length=96), nullable=False),
            sa.Column("name", sa.String(length=220), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("category", sa.String(length=96), nullable=False, server_default="عملیاتی"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
            sa.Column("active_version_id", sa.String(length=64), nullable=True),
            sa.Column("owner_id", sa.String(length=64), nullable=True),
            sa.Column("linked_dataset_id", sa.String(length=64), nullable=True),
            sa.Column("tags_json", sa.JSON(), nullable=False),
            sa.Column("settings_json", sa.JSON(), nullable=False),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["linked_dataset_id"], ["datasets.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("organization_id", "code", name="uq_proc_def_org_code"),
        )
        op.create_index("ix_proc_def_org_status", "process_definitions", ["organization_id", "status", "is_deleted"])
        op.create_index("ix_process_definitions_active_version_id", "process_definitions", ["active_version_id"])

    if "process_source_images" not in tables:
        op.create_table(
            "process_source_images",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_id", sa.String(length=64), nullable=True),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("mime_type", sa.String(length=96), nullable=False),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sha256_hash", sa.String(length=64), nullable=False),
            sa.Column("original_file_path", sa.Text(), nullable=False),
            sa.Column("processed_file_path", sa.Text(), nullable=True),
            sa.Column("page_count", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("selected_page", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("width_px", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("height_px", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("preprocess_config_json", sa.JSON(), nullable=False),
            sa.Column("uploaded_by", sa.String(length=64), nullable=True),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_id"], ["process_definitions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_src_img_org", "process_source_images", ["organization_id", "is_deleted"])

    if "process_versions" not in tables:
        op.create_table(
            "process_versions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_id", sa.String(length=64), nullable=False),
            sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
            sa.Column("is_immutable", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("changelog", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_type", sa.String(length=32), nullable=False, server_default="manual"),
            sa.Column("source_image_id", sa.String(length=64), nullable=True),
            sa.Column("bpmn_xml", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("published_by", sa.String(length=64), nullable=True),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_id"], ["process_definitions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["published_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["source_image_id"], ["process_source_images.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("process_id", "version_number", name="uq_proc_ver_num"),
        )
        op.create_index("ix_proc_ver_org_proc", "process_versions", ["organization_id", "process_id"])

    if "process_diagrams" not in tables:
        op.create_table(
            "process_diagrams",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_version_id", sa.String(length=64), nullable=False),
            sa.Column("bpmn_xml", sa.Text(), nullable=False, server_default=""),
            sa.Column("svg_preview", sa.Text(), nullable=False, server_default=""),
            sa.Column("viewport_json", sa.JSON(), nullable=False),
            sa.Column("metadata_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_version_id"], ["process_versions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("process_version_id", name="uq_proc_diagram_ver"),
        )

    if "process_extraction_jobs" not in tables:
        op.create_table(
            "process_extraction_jobs",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("source_image_id", sa.String(length=64), nullable=False),
            sa.Column("background_job_id", sa.String(length=64), nullable=True),
            sa.Column("target_process_id", sa.String(length=64), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
            sa.Column("provider_mode", sa.String(length=48), nullable=False, server_default="local_cv_ocr"),
            sa.Column("language_hint", sa.String(length=24), nullable=False, server_default="fa+en"),
            sa.Column("overall_confidence", sa.Float(), nullable=False, server_default="0.0"),
            sa.Column("warnings_json", sa.JSON(), nullable=False),
            sa.Column("extracted_bpmn_xml", sa.Text(), nullable=False, server_default=""),
            sa.Column("summary_json", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["background_job_id"], ["background_jobs.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["source_image_id"], ["process_source_images.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["target_process_id"], ["process_definitions.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_extract_org_status", "process_extraction_jobs", ["organization_id", "status"])

    if "process_extraction_elements" not in tables:
        op.create_table(
            "process_extraction_elements",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("extraction_job_id", sa.String(length=64), nullable=False),
            sa.Column("element_key", sa.String(length=96), nullable=False),
            sa.Column("element_type", sa.String(length=48), nullable=False),
            sa.Column("label", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("role_or_lane", sa.String(length=160), nullable=False, server_default=""),
            sa.Column("source_ref", sa.String(length=96), nullable=True),
            sa.Column("target_ref", sa.String(length=96), nullable=True),
            sa.Column("condition_expression", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("bbox_json", sa.JSON(), nullable=False),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="0.0"),
            sa.Column("is_ambiguous", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("warning_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("raw_ocr_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("user_edited", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["extraction_job_id"], ["process_extraction_jobs.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_ext_elem_job", "process_extraction_elements", ["extraction_job_id", "element_type"])

    if "process_lanes" not in tables:
        op.create_table(
            "process_lanes",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_version_id", sa.String(length=64), nullable=False),
            sa.Column("lane_key", sa.String(length=96), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("lane_type", sa.String(length=32), nullable=False, server_default="lane"),
            sa.Column("parent_lane_key", sa.String(length=96), nullable=True),
            sa.Column("org_unit", sa.String(length=140), nullable=False, server_default=""),
            sa.Column("role_name", sa.String(length=140), nullable=False, server_default=""),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("metadata_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_version_id"], ["process_versions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("process_version_id", "lane_key", name="uq_proc_lane_key"),
        )

    if "process_activities" not in tables:
        op.create_table(
            "process_activities",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_version_id", sa.String(length=64), nullable=False),
            sa.Column("stable_step_id", sa.String(length=96), nullable=False),
            sa.Column("bpmn_element_id", sa.String(length=96), nullable=False),
            sa.Column("name", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("activity_type", sa.String(length=48), nullable=False, server_default="userTask"),
            sa.Column("lane_key", sa.String(length=96), nullable=True),
            sa.Column("owner_role", sa.String(length=160), nullable=False, server_default=""),
            sa.Column("org_unit", sa.String(length=160), nullable=False, server_default=""),
            sa.Column("sla_hours", sa.Float(), nullable=True),
            sa.Column("standard_cost", sa.Float(), nullable=True),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("is_critical", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("metadata_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_version_id"], ["process_versions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("process_version_id", "bpmn_element_id", name="uq_proc_act_ver_elem"),
        )
        op.create_index("ix_proc_act_stable", "process_activities", ["organization_id", "stable_step_id"])

    if "process_flows" not in tables:
        op.create_table(
            "process_flows",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_version_id", sa.String(length=64), nullable=False),
            sa.Column("bpmn_element_id", sa.String(length=96), nullable=False),
            sa.Column("flow_type", sa.String(length=32), nullable=False, server_default="sequenceFlow"),
            sa.Column("source_element_id", sa.String(length=96), nullable=False),
            sa.Column("target_element_id", sa.String(length=96), nullable=False),
            sa.Column("label", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("condition_expression", sa.Text(), nullable=False, server_default=""),
            sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_version_id"], ["process_versions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("process_version_id", "bpmn_element_id", name="uq_proc_flow_ver_elem"),
        )

    if "process_dataset_links" not in tables:
        op.create_table(
            "process_dataset_links",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_id", sa.String(length=64), nullable=False),
            sa.Column("process_version_id", sa.String(length=64), nullable=True),
            sa.Column("source_mode", sa.String(length=32), nullable=False, server_default="offline_dataset"),
            sa.Column("dataset_id", sa.String(length=64), nullable=True),
            sa.Column("data_source_id", sa.String(length=64), nullable=True),
            sa.Column("table_or_query", sa.Text(), nullable=False, server_default=""),
            sa.Column("column_mapping_json", sa.JSON(), nullable=False),
            sa.Column("is_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("confirmed_by", sa.String(length=64), nullable=True),
            sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("provenance_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["confirmed_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["data_source_id"], ["data_sources.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_id"], ["process_definitions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_version_id"], ["process_versions.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_ds_link_org_proc", "process_dataset_links", ["organization_id", "process_id"])

    if "process_activity_mappings" not in tables:
        op.create_table(
            "process_activity_mappings",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("link_id", sa.String(length=64), nullable=False),
            sa.Column("process_activity_id", sa.String(length=64), nullable=True),
            sa.Column("stable_step_id", sa.String(length=96), nullable=False),
            sa.Column("bpmn_element_id", sa.String(length=96), nullable=False, server_default=""),
            sa.Column("bpmn_step_label", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("excel_step_name", sa.String(length=240), nullable=False),
            sa.Column("match_type", sa.String(length=32), nullable=False, server_default="manual"),
            sa.Column("confidence", sa.Float(), nullable=False, server_default="1.0"),
            sa.Column("relation_cardinality", sa.String(length=16), nullable=False, server_default="1:1"),
            sa.Column("is_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("confirmed_by", sa.String(length=64), nullable=True),
            sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["confirmed_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["link_id"], ["process_dataset_links.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_activity_id"], ["process_activities.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_act_map_link", "process_activity_mappings", ["link_id", "stable_step_id"])

    if "process_mapping_reviews" not in tables:
        op.create_table(
            "process_mapping_reviews",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("link_id", sa.String(length=64), nullable=False),
            sa.Column("reviewer_id", sa.String(length=64), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="confirmed"),
            sa.Column("matched_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("unmatched_bpmn_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("unmatched_excel_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("review_notes", sa.Text(), nullable=False, server_default=""),
            sa.Column("snapshot_json", sa.JSON(), nullable=False),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["link_id"], ["process_dataset_links.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["reviewer_id"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )

    # 3. Dynamic Form Builder & Submissions tables
    if "form_definitions" not in tables:
        op.create_table(
            "form_definitions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("slug", sa.String(length=120), nullable=False),
            sa.Column("title", sa.String(length=220), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("category", sa.String(length=96), nullable=False, server_default="عمومی"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
            sa.Column("active_version_id", sa.String(length=64), nullable=True),
            sa.Column("linked_process_id", sa.String(length=64), nullable=True),
            sa.Column("linked_step_id", sa.String(length=96), nullable=True),
            sa.Column("linked_dataset_id", sa.String(length=64), nullable=True),
            sa.Column("settings_json", sa.JSON(), nullable=False),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["linked_dataset_id"], ["datasets.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["linked_process_id"], ["process_definitions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("organization_id", "slug", name="uq_form_def_org_slug"),
        )
        op.create_index("ix_form_def_org_status", "form_definitions", ["organization_id", "status", "is_deleted"])
        op.create_index("ix_form_definitions_active_version_id", "form_definitions", ["active_version_id"])

    if "form_versions" not in tables:
        op.create_table(
            "form_versions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("form_id", sa.String(length=64), nullable=False),
            sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="draft"),
            sa.Column("is_immutable", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("changelog", sa.Text(), nullable=False, server_default=""),
            sa.Column("schema_json", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("published_by", sa.String(length=64), nullable=True),
            sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["form_id"], ["form_definitions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["published_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("form_id", "version_number", name="uq_form_ver_num"),
        )
        op.create_index("ix_form_ver_org_form", "form_versions", ["organization_id", "form_id"])

    if "form_sections" not in tables:
        op.create_table(
            "form_sections",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("form_version_id", sa.String(length=64), nullable=False),
            sa.Column("section_key", sa.String(length=96), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("page_number", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("columns_count", sa.Integer(), nullable=False, server_default="2"),
            sa.Column("visibility_rule_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["form_version_id"], ["form_versions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("form_version_id", "section_key", name="uq_form_sec_key"),
        )

    if "form_fields" not in tables:
        op.create_table(
            "form_fields",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("form_version_id", sa.String(length=64), nullable=False),
            sa.Column("section_id", sa.String(length=64), nullable=True),
            sa.Column("field_key", sa.String(length=96), nullable=False),
            sa.Column("label", sa.String(length=220), nullable=False),
            sa.Column("field_type", sa.String(length=48), nullable=False),
            sa.Column("placeholder", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("help_text", sa.Text(), nullable=False, server_default=""),
            sa.Column("default_value_json", sa.JSON(), nullable=False),
            sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_readonly", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_hidden", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("is_unique", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("order_index", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("width_cols", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("options_json", sa.JSON(), nullable=False),
            sa.Column("validation_rules_json", sa.JSON(), nullable=False),
            sa.Column("visibility_rule_json", sa.JSON(), nullable=False),
            sa.Column("required_rule_json", sa.JSON(), nullable=False),
            sa.Column("dependency_rule_json", sa.JSON(), nullable=False),
            sa.Column("formula_expression", sa.Text(), nullable=False, server_default=""),
            sa.Column("lookup_config_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["form_version_id"], ["form_versions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["section_id"], ["form_sections.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("form_version_id", "field_key", name="uq_form_field_key"),
        )
        op.create_index("ix_form_field_ver_order", "form_fields", ["form_version_id", "order_index"])

    if "form_permissions" not in tables:
        op.create_table(
            "form_permissions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("form_id", sa.String(length=64), nullable=False),
            sa.Column("subject_type", sa.String(length=24), nullable=False),
            sa.Column("subject_id", sa.String(length=120), nullable=False),
            sa.Column("action", sa.String(length=48), nullable=False),
            sa.Column("effect", sa.String(length=16), nullable=False, server_default="allow"),
            sa.Column("row_scope", sa.String(length=32), nullable=False, server_default="own_only"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["form_id"], ["form_definitions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_form_perm_lookup", "form_permissions", ["organization_id", "form_id", "subject_type", "subject_id"])

    if "form_submissions" not in tables:
        op.create_table(
            "form_submissions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("form_id", sa.String(length=64), nullable=False),
            sa.Column("form_version_id", sa.String(length=64), nullable=False),
            sa.Column("tracking_code", sa.String(length=64), nullable=False),
            sa.Column("dedup_signature", sa.String(length=128), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="submitted"),
            sa.Column("submitted_by", sa.String(length=64), nullable=True),
            sa.Column("submitter_org_unit", sa.String(length=140), nullable=False, server_default=""),
            sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("data_json", sa.JSON(), nullable=False),
            sa.Column("linked_process_instance_id", sa.String(length=64), nullable=True),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["form_id"], ["form_definitions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["form_version_id"], ["form_versions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["submitted_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("organization_id", "tracking_code", name="uq_form_sub_tracking"),
        )
        op.create_index("ix_form_sub_org_form", "form_submissions", ["organization_id", "form_id", "status", "is_deleted"])
        op.create_index("ix_form_sub_dedup", "form_submissions", ["form_id", "dedup_signature"])
        op.create_index("ix_form_submissions_linked_process_instance_id", "form_submissions", ["linked_process_instance_id"])

    if "form_submission_values" not in tables:
        op.create_table(
            "form_submission_values",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("submission_id", sa.String(length=64), nullable=False),
            sa.Column("field_key", sa.String(length=96), nullable=False),
            sa.Column("field_type", sa.String(length=48), nullable=False),
            sa.Column("value_text", sa.Text(), nullable=True),
            sa.Column("value_number", sa.Float(), nullable=True),
            sa.Column("value_date", sa.DateTime(timezone=True), nullable=True),
            sa.Column("value_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["submission_id"], ["form_submissions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_form_sub_val_sub", "form_submission_values", ["submission_id", "field_key"])
        op.create_index("ix_form_sub_val_key", "form_submission_values", ["organization_id", "field_key"])

    if "form_submission_attachments" not in tables:
        op.create_table(
            "form_submission_attachments",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("submission_id", sa.String(length=64), nullable=False),
            sa.Column("field_key", sa.String(length=96), nullable=False),
            sa.Column("original_filename", sa.String(length=255), nullable=False),
            sa.Column("mime_type", sa.String(length=120), nullable=False),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("sha256_hash", sa.String(length=64), nullable=False),
            sa.Column("storage_path", sa.Text(), nullable=False),
            sa.Column("uploaded_by", sa.String(length=64), nullable=True),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["submission_id"], ["form_submissions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["uploaded_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_form_att_sub", "form_submission_attachments", ["submission_id", "field_key"])

    if "form_audit_logs" not in tables:
        op.create_table(
            "form_audit_logs",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("form_id", sa.String(length=64), nullable=True),
            sa.Column("submission_id", sa.String(length=64), nullable=True),
            sa.Column("user_id", sa.String(length=64), nullable=True),
            sa.Column("username", sa.String(length=120), nullable=True),
            sa.Column("action", sa.String(length=80), nullable=False),
            sa.Column("status", sa.String(length=24), nullable=False, server_default="success"),
            sa.Column("before_json", sa.JSON(), nullable=True),
            sa.Column("after_json", sa.JSON(), nullable=True),
            sa.Column("details_json", sa.JSON(), nullable=False),
            sa.Column("ip_address", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_form_audit_org_form", "form_audit_logs", ["organization_id", "form_id", "created_at"])

    if "form_validation_telemetry" not in tables:
        op.create_table(
            "form_validation_telemetry",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("user_id", sa.String(length=64), nullable=True),
            sa.Column("form_name", sa.String(length=120), nullable=False),
            sa.Column("route", sa.String(length=180), nullable=False, server_default=""),
            sa.Column("field_key", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("error_code", sa.String(length=80), nullable=False),
            sa.Column("source", sa.String(length=24), nullable=False, server_default="client"),
            sa.Column("locale", sa.String(length=16), nullable=False, server_default="fa"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_form_tel_org_form", "form_validation_telemetry", ["organization_id", "form_name", "created_at"])

    # 4. Process Instances, Snapshots, Bottleneck Rules/Results, Deviations, Suggestions & Layered Annotations
    if "process_instances" not in tables:
        op.create_table(
            "process_instances",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_id", sa.String(length=64), nullable=False),
            sa.Column("process_version_id", sa.String(length=64), nullable=True),
            sa.Column("case_code", sa.String(length=120), nullable=False),
            sa.Column("source_type", sa.String(length=32), nullable=False, server_default="form_submission"),
            sa.Column("form_submission_id", sa.String(length=64), nullable=True),
            sa.Column("current_step_id", sa.String(length=96), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("owner_user_id", sa.String(length=64), nullable=True),
            sa.Column("org_unit", sa.String(length=140), nullable=False, server_default=""),
            sa.Column("attributes_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["form_submission_id"], ["form_submissions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["process_id"], ["process_definitions.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_version_id"], ["process_versions.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("organization_id", "case_code", name="uq_proc_inst_org_case"),
        )
        op.create_index("ix_proc_inst_org_proc", "process_instances", ["organization_id", "process_id", "status"])

    if "process_instance_events" not in tables:
        op.create_table(
            "process_instance_events",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("instance_id", sa.String(length=64), nullable=False),
            sa.Column("stable_step_id", sa.String(length=96), nullable=True),
            sa.Column("activity_name", sa.String(length=240), nullable=False),
            sa.Column("actor_name", sa.String(length=180), nullable=False, server_default=""),
            sa.Column("org_unit", sa.String(length=140), nullable=False, server_default=""),
            sa.Column("status", sa.String(length=48), nullable=False, server_default="active"),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("wait_hours", sa.Float(), nullable=True),
            sa.Column("processing_hours", sa.Float(), nullable=True),
            sa.Column("sla_hours", sa.Float(), nullable=True),
            sa.Column("is_rework", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("source_ref", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("raw_payload_json", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["instance_id"], ["process_instances.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_inst_ev_inst", "process_instance_events", ["instance_id", "started_at"])

    if "process_bottleneck_rules" not in tables:
        op.create_table(
            "process_bottleneck_rules",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_id", sa.String(length=64), nullable=True),
            sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("formula_expression", sa.Text(), nullable=False),
            sa.Column("weights_json", sa.JSON(), nullable=False),
            sa.Column("warning_threshold", sa.Float(), nullable=False, server_default="45.0"),
            sa.Column("critical_threshold", sa.Float(), nullable=False, server_default="82.0"),
            sa.Column("validation_status", sa.String(length=32), nullable=False, server_default="validated"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_id"], ["process_definitions.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_bn_rule_org_proc", "process_bottleneck_rules", ["organization_id", "process_id", "is_active"])

    if "process_analysis_snapshots" not in tables:
        op.create_table(
            "process_analysis_snapshots",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("process_id", sa.String(length=64), nullable=True),
            sa.Column("process_version_id", sa.String(length=64), nullable=True),
            sa.Column("link_id", sa.String(length=64), nullable=True),
            sa.Column("dataset_id", sa.String(length=64), nullable=True),
            sa.Column("source_mode", sa.String(length=32), nullable=False, server_default="offline_dataset"),
            sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("total_cases", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("conformance_rate", sa.Float(), nullable=False, server_default="0.0"),
            sa.Column("summary_json", sa.JSON(), nullable=False),
            sa.Column("kpis_json", sa.JSON(), nullable=False),
            sa.Column("uncomputable_metrics_json", sa.JSON(), nullable=False),
            sa.Column("variants_json", sa.JSON(), nullable=False),
            sa.Column("transitions_json", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["link_id"], ["process_dataset_links.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_id"], ["process_definitions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["process_version_id"], ["process_versions.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_snap_org_proc", "process_analysis_snapshots", ["organization_id", "process_id", "created_at"])

    if "process_bottleneck_results" not in tables:
        op.create_table(
            "process_bottleneck_results",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("snapshot_id", sa.String(length=64), nullable=False),
            sa.Column("stable_step_id", sa.String(length=96), nullable=True),
            sa.Column("bpmn_element_id", sa.String(length=96), nullable=True),
            sa.Column("step_name", sa.String(length=240), nullable=False),
            sa.Column("kpis_json", sa.JSON(), nullable=False),
            sa.Column("bottleneck_score", sa.Float(), nullable=False, server_default="0.0"),
            sa.Column("bottleneck_level", sa.String(length=32), nullable=False, server_default="normal"),
            sa.Column("rank_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["snapshot_id"], ["process_analysis_snapshots.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_bn_res_snap", "process_bottleneck_results", ["snapshot_id", "rank_order"])

    if "process_deviations" not in tables:
        op.create_table(
            "process_deviations",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("snapshot_id", sa.String(length=64), nullable=False),
            sa.Column("process_id", sa.String(length=64), nullable=True),
            sa.Column("deviation_type", sa.String(length=48), nullable=False),
            sa.Column("case_code", sa.String(length=120), nullable=False, server_default=""),
            sa.Column("from_step", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("to_step", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("expected_step", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("severity", sa.String(length=24), nullable=False, server_default="medium"),
            sa.Column("frequency", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("description", sa.Text(), nullable=False, server_default=""),
            sa.Column("is_user_override", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("override_layer_id", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_id"], ["process_definitions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["snapshot_id"], ["process_analysis_snapshots.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_dev_snap", "process_deviations", ["snapshot_id", "deviation_type"])

    if "process_improvement_suggestions" not in tables:
        op.create_table(
            "process_improvement_suggestions",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("snapshot_id", sa.String(length=64), nullable=True),
            sa.Column("process_id", sa.String(length=64), nullable=True),
            sa.Column("target_step_name", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("category", sa.String(length=64), nullable=False, server_default="sla_tuning"),
            sa.Column("title", sa.String(length=240), nullable=False),
            sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
            sa.Column("evidence_json", sa.JSON(), nullable=False),
            sa.Column("expected_impact_json", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="proposed"),
            sa.Column("approved_by", sa.String(length=64), nullable=True),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("decision_note", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["process_id"], ["process_definitions.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["snapshot_id"], ["process_analysis_snapshots.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_proc_sugg_org_proc", "process_improvement_suggestions", ["organization_id", "process_id", "status"])

    if "analytical_annotation_layers" not in tables:
        op.create_table(
            "analytical_annotation_layers",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("domain", sa.String(length=32), nullable=False, server_default="process_intel"),
            sa.Column("target_ref_id", sa.String(length=120), nullable=False),
            sa.Column("layer_type", sa.String(length=48), nullable=False),
            sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
            sa.Column("title", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("payload_json", sa.JSON(), nullable=False),
            sa.Column("is_approved_causation", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("approval_evidence", sa.Text(), nullable=False, server_default=""),
            sa.Column("approved_by", sa.String(length=64), nullable=True),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reason", sa.Text(), nullable=False, server_default=""),
            sa.Column("before_json", sa.JSON(), nullable=True),
            sa.Column("after_json", sa.JSON(), nullable=True),
            sa.Column("impact_preview_json", sa.JSON(), nullable=False),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["approved_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_ann_layer_org_dom", "analytical_annotation_layers", ["organization_id", "domain", "target_ref_id"])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    for tbl in (
        "analytical_annotation_layers",
        "process_improvement_suggestions",
        "process_deviations",
        "process_bottleneck_results",
        "process_analysis_snapshots",
        "process_bottleneck_rules",
        "process_instance_events",
        "process_instances",
        "form_validation_telemetry",
        "form_audit_logs",
        "form_submission_attachments",
        "form_submission_values",
        "form_submissions",
        "form_permissions",
        "form_fields",
        "form_sections",
        "form_versions",
        "form_definitions",
        "process_mapping_reviews",
        "process_activity_mappings",
        "process_dataset_links",
        "process_flows",
        "process_activities",
        "process_lanes",
        "process_extraction_elements",
        "process_extraction_jobs",
        "process_diagrams",
        "process_versions",
        "process_source_images",
        "process_definitions",
    ):
        if tbl in tables:
            op.drop_table(tbl)

    if "background_jobs" in tables:
        cols = _col_names(insp, "background_jobs")
        fks = _fk_names(insp, "background_jobs")
        with op.batch_alter_table("background_jobs", schema=None) as batch_op:
            if "fk_bg_job_cancelled_by" in fks:
                batch_op.drop_constraint("fk_bg_job_cancelled_by", type_="foreignkey")
            for c in ("job_metadata_json", "cancelled_by", "cancelled_at", "cancel_requested"):
                if c in cols:
                    batch_op.drop_column(c)

    if "datasets" in tables:
        cols = _col_names(insp, "datasets")
        with op.batch_alter_table("datasets", schema=None) as batch_op:
            for c in ("provenance_json", "source_mode"):
                if c in cols:
                    batch_op.drop_column(c)

    if "user_profiles" in tables:
        cols = _col_names(insp, "user_profiles")
        with op.batch_alter_table("user_profiles", schema=None) as batch_op:
            if "preferences_json" in cols:
                batch_op.drop_column("preferences_json")
