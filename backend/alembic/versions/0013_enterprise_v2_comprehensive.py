"""Enterprise v2.0 comprehensive schema: org chart tree, session policy, widget visibility/labels/table settings, per-level drill analysis unit

Revision ID: 0013_enterprise_v2_comprehensive
Revises: 0012_performance_evaluation_module
Create Date: 2026-11-16 23:59:30
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0013_enterprise_v2_comprehensive"
down_revision: Union[str, None] = "0012_performance_evaluation_module"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    # 1. Org Chart Sources (dynamic DataSource SQL Query / Dataset / Manual)
    if "org_chart_sources" not in tables:
        op.create_table(
            "org_chart_sources",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("name", sa.String(length=180), nullable=False),
            sa.Column("source_mode", sa.String(length=32), nullable=False, server_default="datasource_query"),
            sa.Column("data_source_id", sa.String(length=64), sa.ForeignKey("data_sources.id", ondelete="SET NULL"), nullable=True),
            sa.Column("dataset_id", sa.String(length=64), sa.ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True),
            sa.Column("sql_query", sa.Text(), nullable=False, server_default=""),
            sa.Column("personnel_sql_query", sa.Text(), nullable=False, server_default=""),
            sa.Column("source_table", sa.String(length=200), nullable=False, server_default=""),
            sa.Column("mapping_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_sync_summary_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("last_validation_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("enforce_mandatory_scope", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_by", sa.String(length=64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_org_chart_src_org", "org_chart_sources", ["organization_id", "is_active"])

    # 2. Org Chart Units (hierarchical tree nodes)
    if "org_chart_units" not in tables:
        op.create_table(
            "org_chart_units",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_id", sa.String(length=64), sa.ForeignKey("org_chart_sources.id", ondelete="SET NULL"), nullable=True),
            sa.Column("external_unit_id", sa.String(length=140), nullable=False),
            sa.Column("parent_external_id", sa.String(length=140), nullable=True),
            sa.Column("parent_unit_id", sa.String(length=64), sa.ForeignKey("org_chart_units.id", ondelete="SET NULL"), nullable=True),
            sa.Column("unit_name", sa.String(length=220), nullable=False),
            sa.Column("unit_level", sa.String(length=64), nullable=False, server_default="unit"),
            sa.Column("level_order", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("dataset_match_values_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", "external_unit_id", name="uq_org_chart_unit_ext"),
        )
        op.create_index("ix_org_chart_unit_org_parent", "org_chart_units", ["organization_id", "parent_unit_id"])
        op.create_index("ix_org_chart_unit_org_level", "org_chart_units", ["organization_id", "unit_level", "is_active"])

    # 3. Org Chart Assignments (personnel & system-user position links)
    if "org_chart_assignments" not in tables:
        op.create_table(
            "org_chart_assignments",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("unit_id", sa.String(length=64), sa.ForeignKey("org_chart_units.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("external_person_id", sa.String(length=140), nullable=True),
            sa.Column("person_name", sa.String(length=200), nullable=False, server_default=""),
            sa.Column("username", sa.String(length=150), nullable=True),
            sa.Column("position_title", sa.String(length=180), nullable=False, server_default=""),
            sa.Column("position_role", sa.String(length=48), nullable=False, server_default="staff"),
            sa.Column("scope_mode", sa.String(length=32), nullable=False, server_default="self_only"),
            sa.Column("dataset_match_values_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
            sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_org_chart_asg_org_user", "org_chart_assignments", ["organization_id", "user_id", "is_active"])
        op.create_index("ix_org_chart_asg_unit", "org_chart_assignments", ["unit_id", "is_active"])

    # 4. Organization Security & Session Policy (single authoritative persisted source, default 120m)
    if "org_security_settings" not in tables:
        op.create_table(
            "org_security_settings",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("organization_id", sa.String(length=64), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
            sa.Column("session_idle_timeout_minutes", sa.Integer(), nullable=False, server_default="120"),
            sa.Column("session_warning_seconds", sa.Integer(), nullable=False, server_default="300"),
            sa.Column("allow_session_extend", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("enforce_org_chart_rls", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("updated_by", sa.String(length=64), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("organization_id", name="uq_org_security_setting_org"),
        )

    # 5. WidgetConfig extensions (visibility rules, custom display labels, advanced data table settings)
    if "widget_configs" in tables:
        wc_cols = {c["name"] for c in insp.get_columns("widget_configs")}
        if "visibility_rules_json" not in wc_cols:
            op.add_column(
                "widget_configs",
                sa.Column("visibility_rules_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            )
        if "label_overrides_json" not in wc_cols:
            op.add_column(
                "widget_configs",
                sa.Column("label_overrides_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            )
        if "table_settings_json" not in wc_cols:
            op.add_column(
                "widget_configs",
                sa.Column("table_settings_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            )

    # 6. WidgetDrillRule extension (per-widget root analysis unit alongside level_rules_json[*].analysis_unit)
    if "widget_drill_rules" in tables:
        wdr_cols = {c["name"] for c in insp.get_columns("widget_drill_rules")}
        if "root_analysis_unit" not in wdr_cols:
            op.add_column(
                "widget_drill_rules",
                sa.Column("root_analysis_unit", sa.String(length=32), nullable=True),
            )

    # 7. Scale & session validation performance index on user_sessions
    if "user_sessions" in tables:
        us_indexes = {idx["name"] for idx in insp.get_indexes("user_sessions")}
        if "ix_user_sessions_active_lookup" not in us_indexes:
            op.create_index(
                "ix_user_sessions_active_lookup",
                "user_sessions",
                ["user_id", "is_revoked", "last_activity_at"],
            )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "user_sessions" in tables:
        us_indexes = {idx["name"] for idx in insp.get_indexes("user_sessions")}
        if "ix_user_sessions_active_lookup" in us_indexes:
            op.drop_index("ix_user_sessions_active_lookup", table_name="user_sessions")

    if "widget_drill_rules" in tables:
        wdr_cols = {c["name"] for c in insp.get_columns("widget_drill_rules")}
        if "root_analysis_unit" in wdr_cols:
            with op.batch_alter_table("widget_drill_rules") as batch_op:
                batch_op.drop_column("root_analysis_unit")

    if "widget_configs" in tables:
        wc_cols = {c["name"] for c in insp.get_columns("widget_configs")}
        drop_cols = [c for c in ("table_settings_json", "label_overrides_json", "visibility_rules_json") if c in wc_cols]
        if drop_cols:
            with op.batch_alter_table("widget_configs") as batch_op:
                for c in drop_cols:
                    batch_op.drop_column(c)

    if "org_security_settings" in tables:
        op.drop_table("org_security_settings")

    if "org_chart_assignments" in tables:
        op.drop_index("ix_org_chart_asg_unit", table_name="org_chart_assignments")
        op.drop_index("ix_org_chart_asg_org_user", table_name="org_chart_assignments")
        op.drop_table("org_chart_assignments")

    if "org_chart_units" in tables:
        op.drop_index("ix_org_chart_unit_org_level", table_name="org_chart_units")
        op.drop_index("ix_org_chart_unit_org_parent", table_name="org_chart_units")
        op.drop_table("org_chart_units")

    if "org_chart_sources" in tables:
        op.drop_index("ix_org_chart_src_org", table_name="org_chart_sources")
        op.drop_table("org_chart_sources")
