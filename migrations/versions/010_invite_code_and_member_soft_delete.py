"""Add invite_code to books and soft-delete fields to book_members.

Revision ID: 010
Revises: 009
Create Date: 2026-12-27
"""

import secrets
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "010"
down_revision: Union[str, None] = "009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _gen_code() -> str:
    return secrets.token_urlsafe(12)[:16]


def upgrade() -> None:
    op.add_column("books", sa.Column("invite_code", sa.String(length=32), nullable=True))

    bind = op.get_bind()
    books_table = sa.table(
        "books",
        sa.column("id", sa.Integer),
        sa.column("invite_code", sa.String(length=32)),
    )
    rows = bind.execute(sa.select(books_table.c.id)).fetchall()
    used_codes: set[str] = set()
    for (book_id,) in rows:
        code = _gen_code()
        while code in used_codes:
            code = _gen_code()
        used_codes.add(code)
        bind.execute(
            books_table.update()
            .where(books_table.c.id == book_id)
            .values(invite_code=code)
        )

    with op.batch_alter_table("books") as batch_op:
        batch_op.alter_column(
            "invite_code",
            existing_type=sa.String(length=32),
            nullable=False,
        )
        batch_op.create_index("ix_books_invite_code", ["invite_code"], unique=True)

    op.add_column(
        "book_members",
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )
    op.add_column("book_members", sa.Column("left_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("book_members", "left_at")
    op.drop_column("book_members", "is_active")
    with op.batch_alter_table("books") as batch_op:
        batch_op.drop_index("ix_books_invite_code")
        batch_op.drop_column("invite_code")
