"""公费池业务逻辑。"""

from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.models.bill import Bill
from app.models.member import BookMember
from app.models.pool_contribution import PoolContribution
from app.models.user import User
from app.services.audit_service import log_book_action
from app.services.book_service import ensure_book_unlocked
from app.services.settlement_service import CENT, ZERO


def _dec(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(CENT, rounding=ROUND_HALF_UP)


async def list_pool(db: AsyncSession, book_id: int) -> dict:
    """获取公费池充值/退还记录与余额汇总。"""
    members = {
        m.id: m.nickname
        for m in (
            await db.execute(select(BookMember).where(BookMember.book_id == book_id))
        ).scalars().all()
    }
    rows = (
        await db.execute(
            select(PoolContribution)
            .where(PoolContribution.book_id == book_id)
            .order_by(PoolContribution.id.desc())
        )
    ).scalars().all()

    total_deposited = ZERO
    items = []
    for r in rows:
        amt = _dec(r.amount)
        total_deposited += amt
        items.append({
            "id": r.id,
            "member_id": r.member_id,
            "nickname": members.get(r.member_id, ""),
            "amount": float(amt),
            "remark": r.remark or "",
            "created_at": r.created_at,
        })

    pool_bills = (
        await db.execute(
            select(Bill.amount).where(
                Bill.book_id == book_id,
                Bill.split_type == "pool",
                Bill.exclude_from_split.is_(False),
            )
        )
    ).scalars().all()
    total_spent = sum((_dec(a) for a in pool_bills), ZERO)

    return {
        "contributions": items,
        "total_deposited": float(total_deposited.quantize(CENT)),
        "total_spent": float(total_spent.quantize(CENT)),
        "balance": float((total_deposited - total_spent).quantize(CENT)),
    }


async def create_pool_contribution(
    db: AsyncSession,
    book_id: int,
    member_id: int,
    amount: float,
    remark: str | None,
    user: User,
) -> dict:
    """新增公费池充值（正数）或退还（负数）记录。"""
    await ensure_book_unlocked(db, book_id)
    amt = _dec(amount)
    if amt == ZERO:
        raise BadRequestError("金额不能为 0")

    member = (
        await db.execute(
            select(BookMember).where(
                BookMember.id == member_id,
                BookMember.book_id == book_id,
                BookMember.is_active.is_(True),
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise BadRequestError("成员不属于该账本或已退出")

    row = PoolContribution(
        book_id=book_id,
        member_id=member_id,
        amount=amt,
        remark=(remark or "").strip(),
        created_by=user.id,
    )
    db.add(row)
    await db.flush()
    verb = "充值" if amt > ZERO else "退还"
    await log_book_action(
        db, book_id, user, "pool_change", f"{member.nickname} {verb}公费 {abs(amt):.2f}"
    )
    return {
        "id": row.id,
        "member_id": row.member_id,
        "nickname": member.nickname,
        "amount": float(amt),
        "remark": row.remark or "",
        "created_at": row.created_at,
    }


async def delete_pool_contribution(
    db: AsyncSession, book_id: int, contrib_id: int, user: User
) -> None:
    """删除公费池记录。"""
    await ensure_book_unlocked(db, book_id)
    row = (
        await db.execute(
            select(PoolContribution).where(
                PoolContribution.id == contrib_id,
                PoolContribution.book_id == book_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("公费记录不存在")
    await db.delete(row)
    await db.flush()
    await log_book_action(db, book_id, user, "pool_delete", f"删除了一笔公费记录 {float(row.amount):.2f}")
