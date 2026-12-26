"""统计业务逻辑（Decimal 分精度、多模式分摊、公费池、预算与每日趋势）。"""

import datetime as dt
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill import Bill
from app.models.book import Book
from app.models.member import BookMember
from app.models.pool_contribution import PoolContribution
from app.services.member_identity import bill_payer_id, unique_name_map
from app.services.settlement_service import CENT, ZERO, compute_bill_shares
from app.utils.constants import get_color_for_category, get_icon_for_category


def _dec(val: Decimal | float | int | str) -> Decimal:
    return Decimal(str(val)).quantize(CENT, rounding=ROUND_HALF_UP)


async def get_statistics(
    db: AsyncSession,
    book_id: int,
    current_user_id: int | None = None,
) -> dict:
    """获取账本的支出统计（含预算监控、每日趋势、公费池余额与成员分摊）。"""
    book = (await db.execute(select(Book).where(Book.id == book_id))).scalar_one_or_none()
    result = await db.execute(select(Bill).where(Bill.book_id == book_id))
    bills = list(result.scalars().all())

    member_result = await db.execute(
        select(BookMember).where(BookMember.book_id == book_id).order_by(BookMember.id)
    )
    members = list(member_result.scalars().all())

    contributions = list(
        (
            await db.execute(
                select(PoolContribution).where(PoolContribution.book_id == book_id)
            )
        ).scalars().all()
    )

    total_amount = sum((_dec(b.amount) for b in bills), ZERO)

    category_map: dict[str, dict] = defaultdict(
        lambda: {"name": "", "icon": "", "icon_color": "", "value": ZERO, "count": 0}
    )
    daily_map: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for bill in bills:
        amt = _dec(bill.amount)
        cat = bill.category
        category_map[cat]["name"] = cat
        category_map[cat]["icon"] = get_icon_for_category(cat)
        category_map[cat]["icon_color"] = get_color_for_category(cat)
        category_map[cat]["value"] += amt
        category_map[cat]["count"] += 1
        if bill.date:
            daily_map[bill.date] += amt

    categories = []
    for cat_data in category_map.values():
        val = cat_data["value"].quantize(CENT)
        percent = (
            (val / total_amount * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            if total_amount > ZERO
            else Decimal("0.0")
        )
        categories.append({
            "name": cat_data["name"],
            "icon": cat_data["icon"],
            "icon_color": cat_data["icon_color"],
            "value": float(val),
            "percent": float(percent),
            "count": cat_data["count"],
        })
    categories.sort(key=lambda c: c["value"], reverse=True)

    daily_stats = [
        {"date": d, "amount": float(daily_map[d].quantize(CENT))}
        for d in sorted(daily_map.keys())
    ]

    # 预算与日均消费
    budget_val = _dec(book.budget) if book and book.budget is not None else None
    budget_used_percent = None
    if budget_val is not None and budget_val > ZERO:
        budget_used_percent = float(
            (total_amount / budget_val * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
        )

    days_count = len(daily_map)
    if book and book.start_date and book.end_date:
        try:
            diff = (
                dt.date.fromisoformat(book.end_date)
                - dt.date.fromisoformat(book.start_date)
            ).days + 1
            if diff > 0:
                days_count = max(days_count, diff)
        except ValueError:
            pass
    daily_average = (
        float((total_amount / Decimal(days_count)).quantize(CENT, rounding=ROUND_HALF_UP))
        if days_count > 0
        else 0.0
    )

    # 按成员统计（兼容多模式分摊与公费池）
    split_bills = [b for b in bills if not b.exclude_from_split]
    name_map = unique_name_map(members)
    member_paid: dict[int, Decimal] = defaultdict(lambda: ZERO)
    member_should_pay: dict[int, Decimal] = defaultdict(lambda: ZERO)
    pool_deposited = ZERO
    pool_spent = ZERO

    for c in contributions:
        c_amt = _dec(c.amount)
        member_paid[c.member_id] += c_amt
        pool_deposited += c_amt

    for bill in split_bills:
        amt = _dec(bill.amount)
        if bill.split_type == "pool":
            pool_spent += amt
        else:
            payer_id = bill_payer_id(bill, name_map)
            if payer_id is not None:
                member_paid[payer_id] += amt
        for pid, share in compute_bill_shares(bill, members, name_map).items():
            member_should_pay[pid] += share

    member_stats = []
    current_user_stats = None
    for m in members:
        paid = member_paid[m.id].quantize(CENT)
        should_pay = member_should_pay[m.id].quantize(CENT)
        if not m.is_active and paid == ZERO and should_pay == ZERO:
            continue
        stat = {
            "member_id": m.id,
            "user_id": m.user_id,
            "nickname": m.nickname,
            "paid": float(paid),
            "should_pay": float(should_pay),
        }
        member_stats.append(stat)
        if current_user_id is not None and m.user_id == current_user_id:
            current_user_stats = {
                **stat,
                "net": float((paid - should_pay).quantize(CENT)),
            }

    return {
        "total_amount": float(total_amount.quantize(CENT)),
        "categories": categories,
        "member_stats": member_stats,
        "current_user_stats": current_user_stats,
        "daily_stats": daily_stats,
        "budget": float(budget_val) if budget_val is not None else None,
        "budget_used_percent": budget_used_percent,
        "daily_average": daily_average,
        "pool_balance": float((pool_deposited - pool_spent).quantize(CENT)),
    }
