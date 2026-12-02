"""Golden query usage: ``golden_query_use``, one row per call that answered with a golden query,
either through ``run_golden_query`` or a ``run_sql`` / ``query_metrics`` call with the same shape
(found by the curation pass). Feeds ranking and the Library / Observability counts.

Frozen: explicit DDL.

Revision ID: 0023
Revises: 0022
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('satchel.workspace_id', true), '')::uuid"


def upgrade() -> None:
    op.create_table(
        "golden_query_use",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("workspace_id", UUID(as_uuid=True), sa.ForeignKey("workspace.id"),
                  nullable=False),
        sa.Column("item_id", UUID(as_uuid=True), sa.ForeignKey("context_item.id"),
                  nullable=False),
        sa.Column("version_id", UUID(as_uuid=True), sa.ForeignKey("context_version.id"),
                  nullable=True),
        sa.Column("tool_call_id", sa.BigInteger(), sa.ForeignKey("tool_call.id"),
                  nullable=False),
        sa.Column("user_id", UUID(as_uuid=True), sa.ForeignKey("app_user.id"), nullable=True),
        sa.Column("via", sa.Text(), nullable=False),
        sa.Column("params", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("now()")),
        sa.UniqueConstraint("tool_call_id", name="golden_query_use_tool_call_uq"),
        sa.CheckConstraint("via in ('tool','match')", name="golden_query_use_via_ck"),
    )
    op.create_index("golden_query_use_item_idx", "golden_query_use", ["item_id", "created_at"])
    op.execute("ALTER TABLE golden_query_use ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE golden_query_use FORCE ROW LEVEL SECURITY")
    op.execute(
        f"CREATE POLICY golden_query_use_rls ON golden_query_use USING (workspace_id = {WS}) "
        f"WITH CHECK (workspace_id = {WS})"
    )
    op.execute(
        "CREATE POLICY golden_query_use_worker ON golden_query_use FOR ALL TO satchel_worker "
        "USING (true) WITH CHECK (true)"
    )


def downgrade() -> None:
    op.drop_table("golden_query_use")
