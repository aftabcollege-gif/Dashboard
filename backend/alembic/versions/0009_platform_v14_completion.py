"""Enterprise platform v1.4.0 schema completion (Security DataSource Connections, malware_type, Linked Annotation Revisions)

Revision ID: 0009_platform_v14_completion
Revises: 0008_enterprise_platform_v13
Create Date: 2026-11-16 22:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0009_platform_v14_completion"
down_revision: Union[str, None] = "0008_enterprise_platform_v13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(insp, table: str) -> set[str]:
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "security_events" in tables:
        cols = _col_names(insp, "security_events")
        with op.batch_alter_table("security_events", schema=None) as batch_op:
            if "malware_type" not in cols:
                batch_op.add_column(sa.Column("malware_type", sa.String(length=120), nullable=False, server_default=""))

    if "analytical_annotation_layers" in tables:
        cols = _col_names(insp, "analytical_annotation_layers")
        with op.batch_alter_table("analytical_annotation_layers", schema=None) as batch_op:
            if "parent_annotation_id" not in cols:
                batch_op.add_column(sa.Column("parent_annotation_id", sa.String(length=64), nullable=True))

    if "security_data_source_connections" not in tables:
        op.create_table(
            "security_data_source_connections",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=False),
            sa.Column("source_mode", sa.String(length=32), nullable=False, server_default="offline_dataset"),
            sa.Column("source_category", sa.String(length=48), nullable=False, server_default="excel_csv"),
            sa.Column("data_source_id", sa.String(length=64), nullable=True),
            sa.Column("dataset_id", sa.String(length=64), nullable=True),
            sa.Column("table_or_view", sa.String(length=200), nullable=False, server_default=""),
            sa.Column("sql_query", sa.Text(), nullable=False, server_default=""),
            sa.Column("sheet_name", sa.String(length=160), nullable=False, server_default=""),
            sa.Column("field_mapping_json", sa.JSON(), nullable=False),
            sa.Column("mapping_confidence_json", sa.JSON(), nullable=False),
            sa.Column("provenance_json", sa.JSON(), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="configured"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("1")),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("last_synced_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_error", sa.Text(), nullable=False, server_default=""),
            sa.Column("created_by", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["data_source_id"], ["data_sources.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["dataset_id"], ["datasets.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_security_data_source_connections_organization_id",
            "security_data_source_connections",
            ["organization_id"],
        )
        op.create_index(
            "ix_sec_ds_conn_org_del",
            "security_data_source_connections",
            ["organization_id", "is_deleted"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "security_data_source_connections" in tables:
        existing_idx = {ix["name"] for ix in insp.get_indexes("security_data_source_connections")}
        for idx_name in (
            "ix_sec_ds_conn_org_del",
            "ix_security_data_source_connections_organization_id",
            "ix_sec_ds_conn_org",
        ):
            if idx_name in existing_idx:
                op.drop_index(idx_name, table_name="security_data_source_connections")
        op.drop_table("security_data_source_connections")

    if "analytical_annotation_layers" in tables and "parent_annotation_id" in _col_names(insp, "analytical_annotation_layers"):
        with op.batch_alter_table("analytical_annotation_layers", schema=None) as batch_op:
            batch_op.drop_column("parent_annotation_id")

    if "security_events" in tables and "malware_type" in _col_names(insp, "security_events"):
        with op.batch_alter_table("security_events", schema=None) as batch_op:
            batch_op.drop_column("malware_type")
