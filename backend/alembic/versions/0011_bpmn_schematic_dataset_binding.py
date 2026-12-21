"""Bind BPMN schematics directly to dataset & process name with interactive image overlay regions

Revision ID: 0011_bpmn_schematic_dataset_binding
Revises: 0010_session_idle_and_error_logs
Create Date: 2026-11-16 23:55:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0011_bpmn_schematic_dataset_binding"
down_revision: Union[str, None] = "0010_session_idle_and_error_logs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(insp, table: str) -> set[str]:
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "process_definitions" in tables:
        cols = _col_names(insp, "process_definitions")
        if "source_process_name" not in cols:
            with op.batch_alter_table("process_definitions", schema=None) as batch_op:
                batch_op.add_column(sa.Column("source_process_name", sa.String(length=240), nullable=True))
        existing_idx = {ix["name"] for ix in insp.get_indexes("process_definitions")}
        if "ix_proc_def_org_ds_proc" not in existing_idx:
            op.create_index(
                "ix_proc_def_org_ds_proc",
                "process_definitions",
                ["organization_id", "linked_dataset_id", "source_process_name", "is_deleted"],
            )

    if "process_versions" in tables:
        cols = _col_names(insp, "process_versions")
        with op.batch_alter_table("process_versions", schema=None) as batch_op:
            if "schematic_mode" not in cols:
                batch_op.add_column(
                    sa.Column("schematic_mode", sa.String(length=32), nullable=False, server_default="bpmn_xml")
                )
            if "image_regions_json" not in cols:
                batch_op.add_column(
                    sa.Column("image_regions_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
                )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "process_versions" in tables:
        cols = _col_names(insp, "process_versions")
        with op.batch_alter_table("process_versions", schema=None) as batch_op:
            if "image_regions_json" in cols:
                batch_op.drop_column("image_regions_json")
            if "schematic_mode" in cols:
                batch_op.drop_column("schematic_mode")

    if "process_definitions" in tables:
        existing_idx = {ix["name"] for ix in insp.get_indexes("process_definitions")}
        if "ix_proc_def_org_ds_proc" in existing_idx:
            op.drop_index("ix_proc_def_org_ds_proc", table_name="process_definitions")
        cols = _col_names(insp, "process_definitions")
        if "source_process_name" in cols:
            with op.batch_alter_table("process_definitions", schema=None) as batch_op:
                batch_op.drop_column("source_process_name")
