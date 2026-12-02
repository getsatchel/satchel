"""Metric graduation: the ``promote_to_metric`` suggestion change, a dbt or Cube YAML file proposed
for a golden query that is heavily used and keeps passing its eval case.

Frozen: explicit DDL.

Revision ID: 0024
Revises: 0023
"""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

OLD = ("op in ('create_item','update_item','deprecate_item','endorse_asset',"
       "'update_asset_doc','promote_golden_query')")
NEW = ("op in ('create_item','update_item','deprecate_item','endorse_asset',"
       "'update_asset_doc','promote_golden_query','promote_to_metric')")


def upgrade() -> None:
    op.drop_constraint("suggestion_change_op_ck", "suggestion_change", type_="check")
    op.create_check_constraint("suggestion_change_op_ck", "suggestion_change", NEW)


def downgrade() -> None:
    op.execute("delete from suggestion_change where op = 'promote_to_metric'")
    op.drop_constraint("suggestion_change_op_ck", "suggestion_change", type_="check")
    op.create_check_constraint("suggestion_change_op_ck", "suggestion_change", OLD)
