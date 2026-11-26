"""Bills reference members by id: payer_member_id, split_member_ids

回填规则：账本内昵称唯一时才能确定成员 ID；昵称重名的历史账单保持 NULL，
读取时回退到昵称（见 app/services/member_identity.py）。

Revision ID: 007
Revises: 006
Create Date: 2026-11-27
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("bills", sa.Column("payer_member_id", sa.BigInteger(), nullable=True))
    op.add_column("bills", sa.Column("split_member_ids", sa.JSON(), nullable=True))
    op.create_foreign_key(
        "fk_bills_payer_member_id",
        "bills",
        "book_members",
        ["payer_member_id"],
        ["id"],
        ondelete="SET NULL",
    )

    conn = op.get_bind()
    members = sa.table(
        "book_members",
        sa.column("id", sa.BigInteger),
        sa.column("book_id", sa.BigInteger),
        sa.column("nickname", sa.String),
    )
    bills = sa.table(
        "bills",
        sa.column("id", sa.BigInteger),
        sa.column("book_id", sa.BigInteger),
        sa.column("payer", sa.String),
        sa.column("split_participants", sa.JSON),
        sa.column("payer_member_id", sa.BigInteger),
        sa.column("split_member_ids", sa.JSON),
    )

    # book_id -> {nickname: [member_id, ...]}
    by_book: dict[int, dict[str, list[int]]] = {}
    for mid, book_id, nickname in conn.execute(
        sa.select(members.c.id, members.c.book_id, members.c.nickname)
    ):
        by_book.setdefault(book_id, {}).setdefault(nickname, []).append(mid)

    rows = conn.execute(
        sa.select(bills.c.id, bills.c.book_id, bills.c.payer, bills.c.split_participants)
    ).fetchall()
    for bill_id, book_id, payer, participants in rows:
        names = by_book.get(book_id, {})

        def unique_id(name):
            ids = names.get(name, [])
            return ids[0] if len(ids) == 1 else None

        values = {}
        payer_id = unique_id(payer)
        if payer_id is not None:
            values["payer_member_id"] = payer_id
        if participants:
            ids = [unique_id(n) for n in participants]
            # 只有全部能唯一匹配才回填；否则保持 NULL，读取时回退昵称
            if all(i is not None for i in ids):
                values["split_member_ids"] = ids
        if values:
            conn.execute(bills.update().where(bills.c.id == bill_id).values(**values))


def downgrade() -> None:
    op.drop_constraint("fk_bills_payer_member_id", "bills", type_="foreignkey")
    op.drop_column("bills", "split_member_ids")
    op.drop_column("bills", "payer_member_id")
