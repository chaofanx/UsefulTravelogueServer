"""Align created_at nullability and users.openid unique index with models.

Revision ID: 013
Revises: 012
Create Date: 2026-12-27
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "013"
down_revision: Union[str, None] = "012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CREATED_AT_TABLES = ("book_audit_logs", "packing_items", "pool_contributions")


def upgrade() -> None:
    for table in _CREATED_AT_TABLES:
        op.alter_column(
            table,
            "created_at",
            existing_type=sa.DateTime(),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
            existing_server_default=sa.text("CURRENT_TIMESTAMP"),
        )

    # 先替换非唯一索引为目标名称的唯一索引，再删旧的 openid 唯一索引，保证唯一约束全程有效
    op.drop_index("ix_users_openid", table_name="users")
    op.create_index("ix_users_openid", "users", ["openid"], unique=True)
    op.drop_index("openid", table_name="users")


def downgrade() -> None:
    op.drop_index("ix_users_openid", table_name="users")
    op.create_index("openid", "users", ["openid"], unique=True)
    op.create_index("ix_users_openid", "users", ["openid"], unique=False)

    for table in _CREATED_AT_TABLES:
        op.alter_column(
            table,
            "created_at",
            existing_type=sa.DateTime(),
            nullable=True,
            server_default=sa.text("CURRENT_TIMESTAMP"),
            existing_server_default=sa.text("CURRENT_TIMESTAMP"),
        )
