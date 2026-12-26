"""Create packing_items and book_audit_logs tables.

Revision ID: 012
Revises: 011
Create Date: 2026-12-27
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "012"
down_revision: Union[str, None] = "011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "packing_items",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("book_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False, server_default=sa.text("'shared'")),
        sa.Column("owner_user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("assignee_member_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("book_members.id", ondelete="SET NULL"), nullable=True),
        sa.Column("checked", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_packing_items_book_id", "packing_items", ["book_id"])

    op.create_table(
        "book_audit_logs",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("book_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("books.id", ondelete="CASCADE"), nullable=False),
        sa.Column("actor_user_id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("actor_name", sa.String(length=32), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP")),
    )
    op.create_index("ix_book_audit_logs_book_id", "book_audit_logs", ["book_id"])


def downgrade() -> None:
    op.drop_index("ix_book_audit_logs_book_id", table_name="book_audit_logs")
    op.drop_table("book_audit_logs")
    op.drop_index("ix_packing_items_book_id", table_name="packing_items")
    op.drop_table("packing_items")
