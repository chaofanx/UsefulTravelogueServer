"""账单业务逻辑（支持多模式分摊、公费池扣款、基准币种折算、行程关联、凭证图、锁定校验与动态日志）。"""

from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NotFoundError
from app.models.bill import Bill
from app.models.book import Book
from app.models.member import BookMember
from app.models.schedule import Schedule
from app.models.user import User
from app.services.audit_service import log_book_action
from app.services.book_service import ensure_book_unlocked, ensure_date_in_book_range
from app.services.exchange_rate_service import get_rate, to_base, validate_currency
from app.services.member_identity import display_names, resolve_payer, resolve_split
from app.services.settlement_service import CENT, SPLIT_TYPES, ZERO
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
    payer_member_id: int | None = None,
    keyword: str | None = None,
    page: int = 1,
    size: int = 50,
) -> dict:
    """获取账单列表，按日期分组、按日期降序排列，并返回全量筛选后的总金额与分页元信息。"""
    filters = [Bill.book_id == book_id]
    if date:
        filters.append(Bill.date == date)
    if category:
        filters.append(Bill.category == category)
    if payer_member_id is not None:
        filters.append(Bill.payer_member_id == payer_member_id)
    if keyword and keyword.strip():
        pattern = f"%{keyword.strip()}%"
        filters.append(
            or_(
                Bill.category.ilike(pattern),
                Bill.remark.ilike(pattern),
                Bill.payer.ilike(pattern),
            )
        )

    agg_row = (
        await db.execute(
            select(
                func.count(Bill.id),
                func.coalesce(func.sum(Bill.amount), 0),
            ).where(*filters)
        )
    ).one()
    total = int(agg_row[0] or 0)
    total_amount = Decimal(str(agg_row[1] or 0))

    query = (
        select(Bill)
        .where(*filters)
        .order_by(desc(Bill.date), desc(Bill.time), desc(Bill.id))
        .offset((page - 1) * size)
        .limit(size)
    )

    result = await db.execute(query)
    bills = result.scalars().all()
    names = display_names(await _load_members(db, book_id, active_only=False))

    groups_dict: dict[str, dict] = defaultdict(
        lambda: {"date": "", "day_of_week": "", "bills": [], "total_out": Decimal("0"), "total_in": Decimal("0")}
    )

    for bill in bills:
        date_key = bill.date
        if not groups_dict[date_key]["date"]:
            groups_dict[date_key]["date"] = date_key
            groups_dict[date_key]["day_of_week"] = get_day_of_week(date_key)

        amt = Decimal(str(bill.amount))
        bill_item = _format_bill_item(bill, names)
        groups_dict[date_key]["bills"].append(bill_item)
        groups_dict[date_key]["total_out"] += amt

    groups = []
    for g in sorted(groups_dict.values(), key=lambda g: g["date"], reverse=True):
        groups.append({
            **g,
            "total_out": float(g["total_out"].quantize(CENT)),
            "total_in": float(g["total_in"].quantize(CENT)),
        })

    return {
        "groups": groups,
        "total_amount": float(total_amount.quantize(CENT)),
        "total": total,
        "page": page,
        "size": size,
        "has_more": (page * size) < total,
    }


def _validate_split_config(
    split_type: str,
    split_details: dict | None,
    amount_base: float,
    valid_member_ids: set[int],
) -> tuple[str, dict[str, float] | None]:
    """校验分摊模式与明细，返回规范化后的 (split_type, split_details)。"""
    st = (split_type or "equal").lower()
    if st not in SPLIT_TYPES:
        raise BadRequestError(f"不支持的分摊方式: {split_type}")

    if st in ("exact", "shares", "percentage"):
        if not split_details or not isinstance(split_details, dict):
            raise BadRequestError("该分摊方式必须提供 split_details")
        normalized: dict[str, float] = {}
        total_val = ZERO
        for k, v in split_details.items():
            try:
                pid = int(k)
                dv = Decimal(str(v))
            except (TypeError, ValueError, Exception):
                raise BadRequestError("分摊明细格式错误")
            if pid not in valid_member_ids:
                raise BadRequestError("分摊成员不属于该账本")
            if dv < ZERO:
                raise BadRequestError("分摊数值不能为负数")
            if dv > ZERO:
                normalized[str(pid)] = float(dv.quantize(CENT, rounding=ROUND_HALF_UP))
                total_val += dv
        if not normalized:
            raise BadRequestError("至少需要一位成员参与分摊")
        if st == "exact":
            expected = Decimal(str(amount_base)).quantize(CENT, rounding=ROUND_HALF_UP)
            if abs(total_val - expected) > Decimal("0.01"):
                raise BadRequestError(f"按金额分摊总和（{total_val:.2f}）须等于账单金额（{expected:.2f}）")
        elif st == "percentage":
            if abs(total_val - Decimal("100")) > Decimal("0.05"):
                raise BadRequestError(f"按比例分摊总和（{total_val:.2f}%）须等于 100%")
        return st, normalized

    if st == "pool" and split_details:
        normalized = {}
        for k, v in split_details.items():
            try:
                pid = int(k)
                dv = Decimal(str(v))
            except (TypeError, ValueError, Exception):
                raise BadRequestError("分摊明细格式错误")
            if pid not in valid_member_ids or dv <= ZERO:
                continue
            normalized[str(pid)] = float(dv.quantize(CENT, rounding=ROUND_HALF_UP))
        return st, normalized or None

    return st, None


async def _validate_schedule_id(
    db: AsyncSession, book_id: int, schedule_id: int | None
) -> int | None:
    if schedule_id is None:
        return None
    row = (
        await db.execute(
            select(Schedule.id).where(
                Schedule.id == schedule_id, Schedule.book_id == book_id
            )
        )
    ).first()
    if row is None:
        raise BadRequestError("关联的行程不属于该账本")
    return schedule_id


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
    split_type: str = "equal",
    split_details: dict | None = None,
    receipt_image: str | None = None,
    schedule_id: int | None = None,
    actor: User | None = None,
) -> dict:
    """添加一条账单。"""
    await ensure_book_unlocked(db, book_id)
    date = date or today_str()
    await ensure_date_in_book_range(db, book_id, date)
    await _validate_schedule_id(db, book_id, schedule_id)

    book_base = (
        await db.execute(select(Book.base_currency).where(Book.id == book_id))
    ).scalar_one_or_none() or "CNY"

    active_members = await _load_members(db, book_id, active_only=True)
    active_ids = {m.id for m in active_members}

    st_norm = (split_type or "equal").lower()
    if st_norm == "pool":
        payer_name, payer_member_id = "公费池", None
    else:
        payer_name, payer_member_id = resolve_payer(active_members, payer, payer_member_id)

    currency = validate_currency(currency or book_base)
    amount_base, original_amount, exchange_rate = await _price(db, currency, book_base, amount)
    st_norm, norm_details = _validate_split_config(st_norm, split_details, amount_base, active_ids)

    if norm_details and st_norm in ("exact", "shares", "percentage"):
        by_id = {m.id: m.nickname for m in active_members}
        split_member_ids = [int(k) for k in norm_details.keys()]
        split_participants = [by_id[i] for i in split_member_ids if i in by_id]
    elif split_participants is not None or split_member_ids is not None:
        split_participants, split_member_ids = resolve_split(
            active_members, split_participants, split_member_ids
        )
    elif active_members:
        split_participants = [m.nickname for m in active_members]
        split_member_ids = [m.id for m in active_members]

    bill = Bill(
        book_id=book_id,
        category=category,
        icon=_resolve_icon(category, icon),
        amount=amount_base,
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
        split_type=st_norm,
        split_details=norm_details,
        receipt_image=receipt_image or None,
        schedule_id=schedule_id,
        split_participants=split_participants,
        split_member_ids=split_member_ids,
        member_aliases=member_aliases,
    )
    db.add(bill)
    await db.flush()

    await log_book_action(
        db,
        book_id,
        actor,
        "bill_create",
        f"记了一笔 {category} {amount_base:.2f}（{payer_name}）",
    )
    return _format_bill_item(bill, display_names(active_members))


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
    split_type: str | None = None,
    split_details: dict | None = None,
    receipt_image: str | None = None,
    schedule_id: int | None = None,
    actor: User | None = None,
) -> dict:
    """更新账单。"""
    query = select(Bill).where(Bill.id == bill_id)
    if book_id is not None:
        query = query.where(Bill.book_id == book_id)
    result = await db.execute(query)
    bill = result.scalar_one_or_none()
    if bill is None:
        raise NotFoundError("账单不存在")

    await ensure_book_unlocked(db, bill.book_id)
    book_base = (
        await db.execute(select(Book.base_currency).where(Book.id == bill.book_id))
    ).scalar_one_or_none() or "CNY"

    old_amount = float(bill.amount)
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
        keep_rate = bill.exchange_rate if new_currency == bill.currency else None
        bill.amount, bill.original_amount, bill.exchange_rate = await _price(
            db, new_currency, book_base, typed, keep_rate
        )
        bill.currency = new_currency

    all_members = await _load_members(db, bill.book_id, active_only=False)
    active_members = [m for m in all_members if m.is_active]
    existing_split_ids = set(bill.split_member_ids or [])
    allowed_split_members = [
        m for m in all_members if m.is_active or m.id in existing_split_ids
    ]
    allowed_ids = {m.id for m in allowed_split_members}

    if split_type is not None or split_details is not None:
        target_st = split_type if split_type is not None else bill.split_type
        target_details = split_details if split_details is not None else bill.split_details
        st_norm, norm_details = _validate_split_config(
            target_st, target_details, float(bill.amount), allowed_ids
        )
        bill.split_type = st_norm
        bill.split_details = norm_details
        if st_norm == "pool":
            bill.payer = "公费池"
            bill.payer_member_id = None
        if norm_details and st_norm in ("exact", "shares", "percentage"):
            by_id = {m.id: m.nickname for m in allowed_split_members}
            bill.split_member_ids = [int(k) for k in norm_details.keys()]
            bill.split_participants = [by_id[i] for i in bill.split_member_ids if i in by_id]

    if bill.split_type != "pool" and (payer is not None or payer_member_id is not None):
        allowed_payer_members = active_members
        if payer_member_id is not None and payer_member_id == bill.payer_member_id:
            allowed_payer_members = all_members
        bill.payer, bill.payer_member_id = resolve_payer(
            allowed_payer_members, payer, payer_member_id
        )
    if remark is not None:
        bill.remark = remark
    if date is not None:
        await ensure_date_in_book_range(db, bill.book_id, date)
        bill.date = date
    if time is not None:
        bill.time = time
    if receipt_image is not None:
        bill.receipt_image = receipt_image or None
    if schedule_id is not None:
        bill.schedule_id = await _validate_schedule_id(db, bill.book_id, schedule_id)
    if exclude_from_split is not None:
        bill.exclude_from_split = exclude_from_split
    if (split_participants is not None or split_member_ids is not None) and bill.split_type in ("equal", "pool"):
        bill.split_participants, bill.split_member_ids = resolve_split(
            allowed_split_members, split_participants, split_member_ids
        )
    if member_aliases is not None:
        bill.member_aliases = member_aliases

    await db.flush()
    await log_book_action(
        db,
        bill.book_id,
        actor,
        "bill_update",
        f"修改了 {bill.category} 账单（{old_amount:.2f} → {float(bill.amount):.2f}）",
    )
    return _format_bill_item(bill, display_names(all_members))


async def delete_bill(
    db: AsyncSession,
    bill_id: int,
    book_id: int | None = None,
    actor: User | None = None,
) -> None:
    """删除账单。"""
    query = select(Bill).where(Bill.id == bill_id)
    if book_id is not None:
        query = query.where(Bill.book_id == book_id)
    result = await db.execute(query)
    bill = result.scalar_one_or_none()
    if bill is None:
        raise NotFoundError("账单不存在")

    await ensure_book_unlocked(db, bill.book_id)
    summary = f"删除了 {bill.date} {bill.category} {float(bill.amount):.2f}"
    target_book_id = bill.book_id
    await db.delete(bill)
    await db.flush()
    await log_book_action(db, target_book_id, actor, "bill_delete", summary)


async def _price(
    db: AsyncSession,
    currency: str,
    base_currency: str,
    amount: float,
    rate: "Decimal | float | None" = None,
) -> tuple[float, float | None, "Decimal | None"]:
    """返回 (基准币种金额, 原币种金额, 汇率)。基准币种账单后两项为 None。"""
    if currency == base_currency:
        return round(amount, 2), None, None
    rate = (
        Decimal(str(rate))
        if rate is not None
        else await get_rate(currency, base_currency, db=db)
    )
    return to_base(amount, rate), round(amount, 2), rate


def _resolve_icon(category: str, icon: str | None) -> str:
    """计算账单图标：「其他」分类允许自定义 emoji，否则按分类映射。"""
    if category == "其他" and icon:
        return icon
    return get_icon_for_category(category)


async def _load_members(
    db: AsyncSession, book_id: int, active_only: bool = False
) -> list[BookMember]:
    query = select(BookMember).where(BookMember.book_id == book_id)
    if active_only:
        query = query.where(BookMember.is_active.is_(True))
    query = query.order_by(BookMember.id)
    result = await db.execute(query)
    return list(result.scalars().all())


def _format_bill_item(bill: Bill, names: dict[int, str]) -> dict:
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
        "payer": "公费池" if bill.split_type == "pool" else names.get(bill.payer_member_id, bill.payer),
        "payer_member_id": bill.payer_member_id,
        "split_member_ids": bill.split_member_ids,
        "split_type": bill.split_type or "equal",
        "split_details": bill.split_details,
        "receipt_image": bill.receipt_image or "",
        "schedule_id": bill.schedule_id,
        "time": bill.time or "",
        "date": bill.date,
        "remark": bill.remark or "",
        "exclude_from_split": bill.exclude_from_split,
        "created_at": bill.created_at,
        "split_participants": split_participants,
        "member_aliases": bill.member_aliases,
    }
