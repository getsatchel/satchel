"""Query patterns: ``tool_call.fingerprint``, the shape of a ``run_sql`` / ``query_metrics`` call
with its filter values lifted out as parameters (``satchel.curation.fingerprint``). Filled by the
curation pass for calls in its window; ``'-'`` marks a call that has no fingerprint.

Frozen: explicit DDL.

Revision ID: 0022
Revises: 0021
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tool_call", sa.Column("fingerprint", sa.Text(), nullable=True))
    op.create_index("tool_call_fingerprint_idx", "tool_call", ["fingerprint"])


def downgrade() -> None:
    op.drop_index("tool_call_fingerprint_idx", table_name="tool_call")
    op.drop_column("tool_call", "fingerprint")
