"""Add advanced split modes, public pool, budget, base_currency, lock, and custom categories.

Revision ID: 011
Revises: 010
Create Date: 2026-12-27
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "011"
down_revision: Union[str, None] = "010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "books",
        sa.Column("base_currency", sa.String(length=3), nullable=False, server_default=sa.text("'CNY'")),
    )
    op.add_column("books", sa.Column("budget", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "books",
        sa.Column("is_locked", sa.Boolean(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column("books", sa.Column("custom_categories", sa.JSON(), nullable=True))

    op.add_column(
        "bills",
        sa.Column("split_type", sa.String(length=16), nullable=False, server_default=sa.text("'equal'")),
    )
    op.add_column("bills", sa.Column("split_details", sa.JSON(), nullable=True))
    op.add_column("bills", sa.Column("receipt_image", sa.String(length=512), nullable=True))
    with op.batch_alter_table("bills") as batch_op:
        batch_op.add_column(sa.Column("schedule_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), nullable=True))
        batch_op.create_index("ix_bills_schedule_id", ["schedule_id"])
        batch_op.create_foreign_key("fk_bills_schedule_id", "schedules", ["schedule_id"], ["id"], ondelete="SET NULL")

    op.create_table(
        "pool_contributions",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("book_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("member_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("book_members.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("remark", sa.String(length=200), nullable=True),
        sa.Column("created_by", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_pool_contributions_book_id", "pool_contributions", ["book_id"])


def downgrade() -> None:
    op.drop_index("ix_pool_contributions_book_id", table_name="pool_contributions")
    op.drop_table("pool_contributions")

    with op.batch_alter_table("bills") as batch_op:
        batch_op.drop_constraint("fk_bills_schedule_id", type_="foreignkey")
        batch_op.drop_index("ix_bills_schedule_id")
        batch_op.drop_column("schedule_id")
    op.drop_column("bills", "receipt_image")
    op.drop_column("bills", "split_details")
    op.drop_column("bills", "split_type")

    op.drop_column("books", "custom_categories")
    op.drop_column("books", "is_locked")
    op.drop_column("books", "budget")
    op.drop_column("books", "base_currency")
