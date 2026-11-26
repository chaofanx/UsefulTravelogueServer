"""Add travel range to books

旅行开始/结束日期（YYYY-MM-DD）。历史账本为 NULL，下次编辑时强制补填。

Revision ID: 009
Revises: 008
Create Date: 2026-11-27
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("books", sa.Column("start_date", sa.String(length=10), nullable=True))
    op.add_column("books", sa.Column("end_date", sa.String(length=10), nullable=True))


def downgrade() -> None:
    op.drop_column("books", "end_date")
    op.drop_column("books", "start_date")
