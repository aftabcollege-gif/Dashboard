"""Enterprise platform v1.5.0 schema additions (UserSession idle activity tracking & SystemErrorLog)

Revision ID: 0010_session_idle_and_error_logs
Revises: 0009_platform_v14_completion
Create Date: 2026-11-16 23:30:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0010_session_idle_and_error_logs"
down_revision: Union[str, None] = "0009_platform_v14_completion"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _col_names(insp, table: str) -> set[str]:
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "user_sessions" in tables:
        cols = _col_names(insp, "user_sessions")
        with op.batch_alter_table("user_sessions", schema=None) as batch_op:
            if "last_activity_at" not in cols:
                batch_op.add_column(sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=True))

    if "system_error_logs" not in tables:
        op.create_table(
            "system_error_logs",
            sa.Column("id", sa.String(length=64), nullable=False),
            sa.Column("organization_id", sa.String(length=64), nullable=True),
            sa.Column("user_id", sa.String(length=64), nullable=True),
            sa.Column("source", sa.String(length=24), nullable=False, server_default="backend"),
            sa.Column("error_code", sa.String(length=80), nullable=False, server_default="INTERNAL_ERROR"),
            sa.Column("status_code", sa.Integer(), nullable=False, server_default="500"),
            sa.Column("request_id", sa.String(length=80), nullable=True),
            sa.Column("route", sa.String(length=240), nullable=False, server_default=""),
            sa.Column("method", sa.String(length=16), nullable=False, server_default=""),
            sa.Column("message", sa.Text(), nullable=False, server_default=""),
            sa.Column("details_json", sa.JSON(), nullable=False),
            sa.Column("resolved", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("resolved_by", sa.String(length=64), nullable=True),
            sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        for col in ("organization_id", "user_id", "source", "error_code", "request_id", "resolved", "created_at"):
            op.create_index(f"ix_system_error_logs_{col}", "system_error_logs", [col])


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "system_error_logs" in tables:
        existing_idx = {ix["name"] for ix in insp.get_indexes("system_error_logs")}
        for col in ("created_at", "resolved", "request_id", "error_code", "source", "user_id", "organization_id"):
            ix_name = f"ix_system_error_logs_{col}"
            if ix_name in existing_idx:
                op.drop_index(ix_name, table_name="system_error_logs")
        op.drop_table("system_error_logs")

    if "user_sessions" in tables:
        cols = _col_names(insp, "user_sessions")
        if "last_activity_at" in cols:
            with op.batch_alter_table("user_sessions", schema=None) as batch_op:
                batch_op.drop_column("last_activity_at")
