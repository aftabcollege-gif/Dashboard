"""Add performance evaluation module tables (configs, org history, scope bindings, alerts, appeals, presets)

Revision ID: 0012_performance_evaluation_module
Revises: 0011_bpmn_schematic_dataset_binding
Create Date: 2026-11-16 23:59:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0012_performance_evaluation_module"
down_revision: Union[str, None] = "0011_bpmn_schematic_dataset_binding"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "perf_eval_config_versions" not in tables:
        op.create_table(
            "perf_eval_config_versions",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dataset_id", sa.String(length=64), sa.ForeignKey("datasets.id", ondelete="CASCADE"), nullable=True),
            sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("changelog", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("field_mapping_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("weights_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("thresholds_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("working_calendar_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("office_to_deputy_map_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("status_mapping_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("completion_rule_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_perf_eval_config_versions_organization_id", "perf_eval_config_versions", ["organization_id"])
        op.create_index("ix_perf_eval_config_versions_dataset_id", "perf_eval_config_versions", ["dataset_id"])
        op.create_index("ix_perf_cfg_org_ds_active", "perf_eval_config_versions", ["organization_id", "dataset_id", "is_active"])

    if "perf_eval_org_assignments" not in tables:
        op.create_table(
            "perf_eval_org_assignments",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("assignee_name", sa.String(length=200), nullable=False),
            sa.Column("org_post", sa.String(length=160), nullable=True),
            sa.Column("office_name", sa.String(length=200), nullable=False),
            sa.Column("deputy_name", sa.String(length=200), nullable=True),
            sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
            sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
            sa.Column("source", sa.String(length=32), nullable=False, server_default="manual"),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_perf_eval_org_assignments_organization_id", "perf_eval_org_assignments", ["organization_id"])
        op.create_index("ix_perf_assign_org_person", "perf_eval_org_assignments", ["organization_id", "assignee_name"])

    if "perf_eval_scope_bindings" not in tables:
        op.create_table(
            "perf_eval_scope_bindings",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("role_level", sa.String(length=32), nullable=False, server_default="regular_user"),
            sa.Column("assignee_aliases_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("allowed_offices_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("allowed_deputies_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("mask_individual_names", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("updated_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", "user_id", name="uq_perf_scope_org_user"),
        )
        op.create_index("ix_perf_eval_scope_bindings_organization_id", "perf_eval_scope_bindings", ["organization_id"])
        op.create_index("ix_perf_eval_scope_bindings_user_id", "perf_eval_scope_bindings", ["user_id"])

    if "perf_eval_alert_rules" not in tables:
        op.create_table(
            "perf_eval_alert_rules",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dataset_id", sa.String(length=64), nullable=True),
            sa.Column("code", sa.String(length=80), nullable=False),
            sa.Column("title_fa", sa.String(length=240), nullable=False),
            sa.Column("metric_key", sa.String(length=80), nullable=False),
            sa.Column("operator", sa.String(length=16), nullable=False, server_default="gt"),
            sa.Column("threshold_value", sa.Float(), nullable=False),
            sa.Column("severity", sa.String(length=24), nullable=False, server_default="warning"),
            sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_perf_eval_alert_rules_organization_id", "perf_eval_alert_rules", ["organization_id"])
        op.create_index("ix_perf_eval_alert_rules_dataset_id", "perf_eval_alert_rules", ["dataset_id"])

    if "perf_eval_alert_states" not in tables:
        op.create_table(
            "perf_eval_alert_states",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("signal_fingerprint", sa.String(length=160), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="acknowledged"),
            sa.Column("note", sa.Text(), nullable=False, server_default=""),
            sa.Column("resolved_by", sa.String(length=64), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", "signal_fingerprint", name="uq_perf_alert_fingerprint"),
        )
        op.create_index("ix_perf_eval_alert_states_organization_id", "perf_eval_alert_states", ["organization_id"])

    if "perf_eval_appeals" not in tables:
        op.create_table(
            "perf_eval_appeals",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("dataset_id", sa.String(length=64), nullable=True),
            sa.Column("entity_type", sa.String(length=32), nullable=False),
            sa.Column("entity_name", sa.String(length=240), nullable=False),
            sa.Column("object_id", sa.String(length=200), nullable=True),
            sa.Column("period_label", sa.String(length=80), nullable=True),
            sa.Column("reason_category", sa.String(length=64), nullable=False, server_default="other"),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("submitted_by_user_id", sa.String(length=64), nullable=False),
            sa.Column("submitted_by_username", sa.String(length=120), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="open"),
            sa.Column("reviewer_user_id", sa.String(length=64), nullable=True),
            sa.Column("reviewer_username", sa.String(length=120), nullable=True),
            sa.Column("review_note", sa.Text(), nullable=True),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_perf_eval_appeals_organization_id", "perf_eval_appeals", ["organization_id"])
        op.create_index("ix_perf_appeals_org_status", "perf_eval_appeals", ["organization_id", "status"])
        op.create_index("ix_perf_eval_appeals_submitted_by_user_id", "perf_eval_appeals", ["submitted_by_user_id"])

    if "perf_eval_saved_presets" not in tables:
        op.create_table(
            "perf_eval_saved_presets",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("page_key", sa.String(length=48), nullable=False),
            sa.Column("name", sa.String(length=160), nullable=False),
            sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("config_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_perf_eval_saved_presets_organization_id", "perf_eval_saved_presets", ["organization_id"])
        op.create_index("ix_perf_eval_saved_presets_user_id", "perf_eval_saved_presets", ["user_id"])
        op.create_index("ix_perf_presets_org_user_page", "perf_eval_saved_presets", ["organization_id", "user_id", "page_key"])


def downgrade() -> None:
    for tbl in (
        "perf_eval_saved_presets",
        "perf_eval_appeals",
        "perf_eval_alert_states",
        "perf_eval_alert_rules",
        "perf_eval_scope_bindings",
        "perf_eval_org_assignments",
        "perf_eval_config_versions",
    ):
        op.drop_table(tbl)
