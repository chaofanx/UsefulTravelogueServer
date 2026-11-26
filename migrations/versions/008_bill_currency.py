"""Add multi-currency columns to bills

amount 仍是折算后的人民币；历史账单全部视为 CNY，原币种金额和汇率为 NULL。

Revision ID: 008
Revises: 007
Create Date: 2026-11-27
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "bills",
        sa.Column("currency", sa.String(length=3), server_default="CNY", nullable=False),
    )
    op.add_column("bills", sa.Column("original_amount", sa.Numeric(14, 2), nullable=True))
    op.add_column("bills", sa.Column("exchange_rate", sa.Numeric(20, 10), nullable=True))


def downgrade() -> None:
    op.drop_column("bills", "exchange_rate")
    op.drop_column("bills", "original_amount")
    op.drop_column("bills", "currency")
