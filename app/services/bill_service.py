"""账单业务逻辑。"""

from collections import defaultdict

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.bill import Bill
from app.utils.constants import (
    get_day_of_week,
    get_icon_for_category,
    now_time_str,
    today_str,
)


async def get_bills(
    db: AsyncSession,
    book_id: int,
    date: str | None = None,
    category: str | None = None,
    page: int = 1,
    size: int = 50,
) -> dict:
    """获取账单列表，按日期分组、按日期降序排列。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。
        date: 按日期筛选。
        category: 按分类筛选。
        page: 页码。
        size: 每页条数。

    Returns:
        包含 groups 和 total_amount 的字典。
    """
    # 构建查询
    query = select(Bill).where(Bill.book_id == book_id)
    count_query = select(func.count(Bill.id)).where(Bill.book_id == book_id)

    if date:
        query = query.where(Bill.date == date)
        count_query = count_query.where(Bill.date == date)
    if category:
        query = query.where(Bill.category == category)
        count_query = count_query.where(Bill.category == category)

    # 按日期降序、时间降序
    query = query.order_by(desc(Bill.date), desc(Bill.time))
    query = query.offset((page - 1) * size).limit(size)

    result = await db.execute(query)
    bills = result.scalars().all()

    # 按日期分组
    groups_dict: dict[str, dict] = defaultdict(
        lambda: {"date": "", "day_of_week": "", "bills": [], "total_out": 0.0, "total_in": 0.0}
    )

    total_amount = 0.0
    for bill in bills:
        date_key = bill.date
        if not groups_dict[date_key]["date"]:
            groups_dict[date_key]["date"] = date_key
            groups_dict[date_key]["day_of_week"] = get_day_of_week(date_key)

        bill_item = {
            "id": bill.id,
            "category": bill.category,
            "icon": bill.icon or "",
            "amount": float(bill.amount),
            "payer": bill.payer,
            "time": bill.time or "",
            "date": bill.date,
            "remark": bill.remark or "",
            "exclude_from_split": bill.exclude_from_split,
            "created_at": bill.created_at,
            "split_participants": bill.split_participants,
            "member_aliases": bill.member_aliases,
        }
        groups_dict[date_key]["bills"].append(bill_item)
        groups_dict[date_key]["total_out"] += float(bill.amount)
        groups_dict[date_key]["total_out"] = round(groups_dict[date_key]["total_out"], 2)
        total_amount += float(bill.amount)

    # 按日期降序排列 groups（已在 defaultdict 中自动维持插入顺序，
    # 但考虑到不同日期可能交错，需要按日期降序重新排列）
    groups = sorted(
        groups_dict.values(),
        key=lambda g: g["date"],
        reverse=True,
    )

    return {
        "groups": groups,
        "total_amount": round(total_amount, 2),
    }


async def create_bill(
    db: AsyncSession,
    book_id: int,
    category: str,
    amount: float,
    payer: str,
    remark: str | None = None,
    date: str | None = None,
    time: str | None = None,
    payer_id: int | None = None,
    icon: str | None = None,
    exclude_from_split: bool | None = None,
    split_participants: list | None = None,
    member_aliases: dict | None = None,
) -> dict:
    """添加一条账单。

    Args:
        db: 数据库会话。
        book_id: 所属账本 ID。
        category: 分类。
        amount: 金额。
        payer: 付款人名称。
        remark: 备注。
        date: 日期，默认今天。
        time: 时间，默认当前时分。
        payer_id: 付款人用户 ID。
        icon: 自定义图标 emoji，仅「其他」分类生效。
        exclude_from_split: 是否不计入分账。

    Returns:
        创建后的账单字典。
    """
    bill = Bill(
        book_id=book_id,
        category=category,
        icon=_resolve_icon(category, icon),
        amount=round(amount, 2),
        payer=payer,
        payer_id=payer_id,
        time=time or now_time_str(),
        date=date or today_str(),
        remark=remark or "",
        exclude_from_split=bool(exclude_from_split),
        split_participants=split_participants,
        member_aliases=member_aliases,
    )
    db.add(bill)
    await db.flush()

    return _format_bill_item(bill)


async def update_bill(
    db: AsyncSession,
    bill_id: int,
    book_id: int | None = None,
    category: str | None = None,
    amount: float | None = None,
    payer: str | None = None,
    remark: str | None = None,
    date: str | None = None,
    time: str | None = None,
    icon: str | None = None,
    exclude_from_split: bool | None = None,
    split_participants: list | None = None,
    member_aliases: dict | None = None,
) -> dict:
    """更新账单。

    Args:
        db: 数据库会话。
        bill_id: 账单 ID。
        book_id: 所属账本 ID；传入时只匹配该账本内的账单（API 层必传，防止跨账本操作）。
        category: 新分类。
        amount: 新金额。
        payer: 新付款人。
        remark: 新备注。
        date: 新日期。
        time: 新时间。
        icon: 自定义图标 emoji，仅「其他」分类生效。
        exclude_from_split: 是否不计入分账。

    Returns:
        更新后的账单字典。

    Raises:
        LookupError: 账单不存在时抛出。
    """
    query = select(Bill).where(Bill.id == bill_id)
    if book_id is not None:
        query = query.where(Bill.book_id == book_id)
    result = await db.execute(query)
    bill = result.scalar_one_or_none()
    if bill is None:
        raise NotFoundError("账单不存在")

    if category is not None:
        bill.category = category
        bill.icon = _resolve_icon(category, icon)
    elif icon is not None:
        bill.icon = _resolve_icon(bill.category, icon)
    if amount is not None:
        bill.amount = round(amount, 2)
    if payer is not None:
        bill.payer = payer
    if remark is not None:
        bill.remark = remark
    if date is not None:
        bill.date = date
    if time is not None:
        bill.time = time
    if exclude_from_split is not None:
        bill.exclude_from_split = exclude_from_split
    if split_participants is not None:
        bill.split_participants = split_participants
    if member_aliases is not None:
        bill.member_aliases = member_aliases

    await db.flush()
    return _format_bill_item(bill)


async def delete_bill(
    db: AsyncSession, bill_id: int, book_id: int | None = None
) -> None:
    """删除账单。

    Args:
        db: 数据库会话。
        bill_id: 账单 ID。
        book_id: 所属账本 ID；传入时只匹配该账本内的账单（API 层必传，防止跨账本操作）。

    Raises:
        LookupError: 账单不存在时抛出。
    """
    query = select(Bill).where(Bill.id == bill_id)
    if book_id is not None:
        query = query.where(Bill.book_id == book_id)
    result = await db.execute(query)
    bill = result.scalar_one_or_none()
    if bill is None:
        raise NotFoundError("账单不存在")

    await db.delete(bill)
    await db.flush()


def _resolve_icon(category: str, icon: str | None) -> str:
    """计算账单图标：「其他」分类允许自定义 emoji，否则按分类映射。"""
    if category == "其他" and icon:
        return icon
    return get_icon_for_category(category)


def _format_bill_item(bill: Bill) -> dict:
    """将 Bill ORM 对象格式化为前端需要的字典。"""
    return {
        "id": bill.id,
        "category": bill.category,
        "icon": bill.icon or "",
        "amount": float(bill.amount),
        "payer": bill.payer,
        "time": bill.time or "",
        "date": bill.date,
        "remark": bill.remark or "",
        "exclude_from_split": bill.exclude_from_split,
        "created_at": bill.created_at,
        "split_participants": bill.split_participants,
        "member_aliases": bill.member_aliases,
    }
