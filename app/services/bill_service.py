"""账单业务逻辑。"""

from collections import defaultdict
from decimal import Decimal

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.models.bill import Bill
from app.models.member import BookMember
from app.services.book_service import ensure_date_in_book_range
from app.services.exchange_rate_service import get_rate_to_cny, to_cny, validate_currency
from app.services.member_identity import display_names, resolve_payer, resolve_split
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
    names = display_names(await _load_members(db, book_id))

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

        bill_item = _format_bill_item(bill, names)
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
    payer: str | None = None,
    remark: str | None = None,
    date: str | None = None,
    time: str | None = None,
    payer_id: int | None = None,
    icon: str | None = None,
    exclude_from_split: bool | None = None,
    split_participants: list | None = None,
    member_aliases: dict | None = None,
    payer_member_id: int | None = None,
    split_member_ids: list[int] | None = None,
    currency: str | None = None,
) -> dict:
    """添加一条账单。

    Args:
        db: 数据库会话。
        book_id: 所属账本 ID。
        category: 分类。
        amount: 金额，币种为 currency；非人民币时按当前汇率折算后存入 bill.amount。
        currency: 币种代码，默认 CNY。
        payer: 付款人昵称（旧客户端）；与 payer_member_id 至少传一个。
        payer_member_id: 付款人成员 ID，传了以它为准。
        split_member_ids: 分摊人成员 ID 列表，传了以它为准；split_participants 为昵称版。
        remark: 备注。
        date: 日期，默认今天。
        time: 时间，默认当前时分。
        payer_id: 付款人用户 ID。
        icon: 自定义图标 emoji，仅「其他」分类生效。
        exclude_from_split: 是否不计入分账。

    Returns:
        创建后的账单字典。
    """
    date = date or today_str()
    await ensure_date_in_book_range(db, book_id, date)
    members = await _load_members(db, book_id)
    payer_name, payer_member_id = resolve_payer(members, payer, payer_member_id)
    if split_participants is not None or split_member_ids is not None:
        split_participants, split_member_ids = resolve_split(
            members, split_participants, split_member_ids
        )
    currency = validate_currency(currency or "CNY")
    amount_cny, original_amount, exchange_rate = await _price(currency, amount)
    bill = Bill(
        book_id=book_id,
        category=category,
        icon=_resolve_icon(category, icon),
        amount=amount_cny,
        currency=currency,
        original_amount=original_amount,
        exchange_rate=exchange_rate,
        payer=payer_name,
        payer_member_id=payer_member_id,
        payer_id=payer_id,
        time=time or now_time_str(),
        date=date,
        remark=remark or "",
        exclude_from_split=bool(exclude_from_split),
        split_participants=split_participants,
        split_member_ids=split_member_ids,
        member_aliases=member_aliases,
    )
    db.add(bill)
    await db.flush()

    return _format_bill_item(bill, display_names(members))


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
    payer_member_id: int | None = None,
    split_member_ids: list[int] | None = None,
    currency: str | None = None,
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
    if amount is not None or currency is not None:
        new_currency = validate_currency(currency or bill.currency)
        if amount is not None:
            typed = amount
        elif new_currency != bill.currency:
            raise BadRequestError("更换币种时必须同时提供金额")
        else:
            typed = float(
                bill.original_amount if bill.original_amount is not None else bill.amount
            )
        # 币种不变时沿用记账时的汇率快照，改金额不会让历史账单随汇率波动
        keep_rate = bill.exchange_rate if new_currency == bill.currency else None
        bill.amount, bill.original_amount, bill.exchange_rate = await _price(
            new_currency, typed, keep_rate
        )
        bill.currency = new_currency
    members = await _load_members(db, bill.book_id)
    if payer is not None or payer_member_id is not None:
        bill.payer, bill.payer_member_id = resolve_payer(members, payer, payer_member_id)
    if remark is not None:
        bill.remark = remark
    if date is not None:
        await ensure_date_in_book_range(db, bill.book_id, date)
        bill.date = date
    if time is not None:
        bill.time = time
    if exclude_from_split is not None:
        bill.exclude_from_split = exclude_from_split
    if split_participants is not None or split_member_ids is not None:
        bill.split_participants, bill.split_member_ids = resolve_split(
            members, split_participants, split_member_ids
        )
    if member_aliases is not None:
        bill.member_aliases = member_aliases

    await db.flush()
    return _format_bill_item(bill, display_names(members))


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


async def _price(
    currency: str, amount: float, rate: "Decimal | float | None" = None
) -> tuple[float, float | None, "Decimal | None"]:
    """返回 (人民币金额, 原币种金额, 汇率)。人民币账单后两项为 None。"""
    if currency == "CNY":
        return round(amount, 2), None, None
    rate = Decimal(str(rate)) if rate is not None else await get_rate_to_cny(currency)
    return to_cny(amount, rate), round(amount, 2), rate


def _resolve_icon(category: str, icon: str | None) -> str:
    """计算账单图标：「其他」分类允许自定义 emoji，否则按分类映射。"""
    if category == "其他" and icon:
        return icon
    return get_icon_for_category(category)


async def _load_members(db: AsyncSession, book_id: int) -> list[BookMember]:
    result = await db.execute(
        select(BookMember).where(BookMember.book_id == book_id).order_by(BookMember.id)
    )
    return list(result.scalars().all())


def _format_bill_item(bill: Bill, names: dict[int, str]) -> dict:
    """将 Bill ORM 对象格式化为前端需要的字典。

    付款人和分摊人展示成员当前昵称（names: 成员 ID → 昵称）；
    成员已被移除、没有对应 ID 时回退到账单里保存的昵称快照。
    """
    split_participants = bill.split_participants
    if bill.split_member_ids:
        split_participants = [names[i] for i in bill.split_member_ids if i in names]
    return {
        "id": bill.id,
        "category": bill.category,
        "icon": bill.icon or "",
        "amount": float(bill.amount),
        "currency": bill.currency or "CNY",
        "original_amount": (
            float(bill.original_amount) if bill.original_amount is not None else None
        ),
        "exchange_rate": (
            float(bill.exchange_rate) if bill.exchange_rate is not None else None
        ),
        "payer": names.get(bill.payer_member_id, bill.payer),
        "payer_member_id": bill.payer_member_id,
        "split_member_ids": bill.split_member_ids,
        "time": bill.time or "",
        "date": bill.date,
        "remark": bill.remark or "",
        "exclude_from_split": bill.exclude_from_split,
        "created_at": bill.created_at,
        "split_participants": split_participants,
        "member_aliases": bill.member_aliases,
    }
