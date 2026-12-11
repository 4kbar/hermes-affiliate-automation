"""Add traffic source columns to affiliate commissions.

Additive and nullable: existing rows keep NULL, which the profit engine reports
as channel "unknown". No data is rewritten.
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_commission_traffic_source"
down_revision = "0001_daily_performance_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "affiliate_commissions",
        sa.Column("traffic_channel", sa.String(length=60), nullable=True),
    )
    op.add_column(
        "affiliate_commissions",
        sa.Column("sub_ids", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("affiliate_commissions", "sub_ids")
    op.drop_column("affiliate_commissions", "traffic_channel")
