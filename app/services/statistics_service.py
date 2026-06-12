"""统计业务逻辑。"""

from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill import Bill
from app.models.member import BookMember
from app.utils.constants import get_color_for_category, get_icon_for_category


async def get_statistics(db: AsyncSession, book_id: int) -> dict:
    """获取账本的支出统计。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。

    Returns:
        包含 total_amount、categories、member_stats 的字典。
    """
    # 查询所有账单
    result = await db.execute(
        select(Bill).where(Bill.book_id == book_id)
    )
    bills = result.scalars().all()

    # 查询所有成员
    member_result = await db.execute(
        select(BookMember).where(BookMember.book_id == book_id)
    )
    members = member_result.scalars().all()
    member_count = len(members)

    # 总支出
    total_amount = sum(float(b.amount) for b in bills)

    # 按分类统计
    category_map: dict[str, dict] = defaultdict(
        lambda: {"name": "", "icon": "", "icon_color": "", "value": 0.0, "count": 0}
    )
    for bill in bills:
        cat = bill.category
        category_map[cat]["name"] = cat
        category_map[cat]["icon"] = get_icon_for_category(cat)
        category_map[cat]["icon_color"] = get_color_for_category(cat)
        category_map[cat]["value"] += float(bill.amount)
        category_map[cat]["count"] += 1

    # 四舍五入并计算百分比
    categories = []
    for cat_name, cat_data in category_map.items():
        cat_data["value"] = round(cat_data["value"], 2)
        cat_data["percent"] = round(
            (cat_data["value"] / total_amount * 100) if total_amount > 0 else 0, 1
        )
        categories.append(cat_data)

    # 按金额降序排列
    categories.sort(key=lambda c: c["value"], reverse=True)

    # 按成员统计：已付金额
    member_paid: dict[str, float] = defaultdict(float)
    for bill in bills:
        member_paid[bill.payer] += float(bill.amount)

    # 按成员统计：应付金额（均分）
    per_member_should_pay = total_amount / member_count if member_count > 0 else 0.0

    member_stats = []
    for m in members:
        member_id = m.user_id or m.id
        paid = round(member_paid.get(m.nickname, 0.0), 2)
        should_pay = round(per_member_should_pay, 2)
        member_stats.append({
            "member_id": member_id,
            "nickname": m.nickname,
            "paid": paid,
            "should_pay": should_pay,
        })

    return {
        "total_amount": round(total_amount, 2),
        "categories": categories,
        "member_stats": member_stats,
    }
