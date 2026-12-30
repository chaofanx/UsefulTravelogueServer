"""账本业务逻辑。"""

import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.models.bill import Bill
from app.models.book import Book, generate_invite_code
from app.models.member import BookMember
from app.models.schedule import Schedule
from app.models.user import User
from app.services.audit_service import log_book_action
from app.services.exchange_rate_service import validate_currency
from app.utils.constants import get_avatar_color, today_str


def _parse_day(value: str | None, label: str) -> dt.date:
    try:
        return dt.date.fromisoformat(value or "")
    except ValueError:
        raise BadRequestError(f"{label}格式应为 YYYY-MM-DD")


def _validate_range(start: str | None, end: str | None) -> tuple[str, str]:
    """校验旅行范围并返回规范化后的 (开始, 结束)。"""
    s = _parse_day(start, "开始日期")
    e = _parse_day(end, "结束日期")
    if s > e:
        raise BadRequestError("开始日期不能晚于结束日期")
    return s.isoformat(), e.isoformat()


async def ensure_book_unlocked(db: AsyncSession, book_id: int) -> None:
    """校验账本未结账锁定；已锁定则拒绝写操作。"""
    locked = (
        await db.execute(select(Book.is_locked).where(Book.id == book_id))
    ).scalar_one_or_none()
    if locked:
        raise ForbiddenError("账本已结账锁定，请先由创建者解锁后再操作")


async def set_book_lock(
    db: AsyncSession, book_id: int, locked: bool, user: User | None = None
) -> dict:
    """结账锁定或解锁账本。"""
    book = await _get_book(db, book_id, for_update=True)
    book.is_locked = locked
    await db.flush()
    await log_book_action(
        db,
        book_id,
        user,
        "book_lock" if locked else "book_unlock",
        "结账锁定了账本" if locked else "解除了账本锁定",
    )
    totals = await _load_book_totals(db, [book.id])
    return _format_book_item(book, total_amount=totals.get(book.id, 0.0))


async def ensure_date_in_book_range(db: AsyncSession, book_id: int, date_str: str) -> None:
    """校验账单/行程日期落在账本旅行范围内；历史账本（无范围）不限制。

    Raises:
        BadRequestError: 日期格式错误或超出范围。
    """
    row = (
        await db.execute(
            select(Book.start_date, Book.end_date).where(Book.id == book_id)
        )
    ).first()
    if row is None or not row.start_date or not row.end_date:
        return
    day = _parse_day(date_str, "日期").isoformat()
    if not (row.start_date <= day <= row.end_date):
        raise BadRequestError(f"日期须在旅行范围内（{row.start_date} 至 {row.end_date}）")


async def get_book_list(db: AsyncSession, user: User) -> dict:
    """获取当前用户所属的所有账本。

    Args:
        db: 数据库会话。
        user: 当前用户。

    Returns:
        包含 books 列表和 total 的字典。
    """
    # 先查出用户所在的所有活跃 book_members，按 book_id 分组
    member_subquery = (
        select(BookMember.book_id)
        .where(
            BookMember.user_id == user.id,
            BookMember.is_active.is_(True),
        )
        .distinct()
        .subquery()
    )

    result = await db.execute(
        select(Book)
        .where(Book.id.in_(select(member_subquery.c.book_id)))
        .options(
            selectinload(Book.members).selectinload(BookMember.user),
            selectinload(Book.creator),
        )
        .order_by(Book.updated_at.desc())
    )
    books = result.unique().scalars().all()
    totals = await _load_book_totals(db, [b.id for b in books])

    book_list = []
    for book in books:
        book_list.append(_format_book_item(book, total_amount=totals.get(book.id, 0.0)))

    return {"books": book_list, "total": len(book_list)}


async def create_book(
    db: AsyncSession,
    user: User,
    title: str,
    cover: str | None = None,
    cover_color: str | None = None,
    date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """创建新账本，自动将创建者加入为第一个成员。

    Args:
        db: 数据库会话。
        user: 当前用户（创建者）。
        title: 账本名称。
        cover: 封面图 URL。
        cover_color: 封面底色。
        date: 出行月份，缺省由开始日期推导。
        start_date: 旅行开始日期（必填）。
        end_date: 旅行结束日期（必填）。

    Returns:
        创建后的账本详情字典。

    Raises:
        PermissionError: 普通用户已创建过账本时抛出。
        BadRequestError: 旅行范围缺失或不合法时抛出。
    """
    if not start_date or not end_date:
        raise BadRequestError("请填写旅行开始日期和结束日期")
    start_date, end_date = _validate_range(start_date, end_date)
    # 普通用户仅允许创建一个账本（删除后可重新创建），高级会员无限制
    if not user.vip:
        count_result = await db.execute(
            select(func.count(Book.id)).where(Book.creator_id == user.id)
        )
        existing = count_result.scalar() or 0
        if existing >= 1:
            raise ForbiddenError("普通用户仅可创建一个账本，升级高级会员可创建多个")

    book = Book(
        creator_id=user.id,
        title=title,
        cover=cover or "",
        cover_color=cover_color or "#4A90D9",
        date=date or f"{start_date[:4]}年{int(start_date[5:7])}月",
        start_date=start_date,
        end_date=end_date,
    )
    db.add(book)
    await db.flush()

    # 自动添加创建者为第一个成员
    creator_member = BookMember(
        book_id=book.id,
        user_id=user.id,
        nickname=user.nickname or "创建者",
        avatar=user.avatar or "",
        avatar_color=get_avatar_color(0),
        is_creator=True,
    )
    db.add(creator_member)
    await db.flush()

    # 重新加载含关系的 book
    return await get_book_detail(db, book.id)


async def get_book_detail(db: AsyncSession, book_id: int) -> dict:
    """获取账本详情。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。

    Returns:
        账本详情字典。

    Raises:
        LookupError: 账本不存在时抛出。
    """
    book = await _get_book(db, book_id)
    totals = await _load_book_totals(db, [book.id])

    return _format_book_item(book, total_amount=totals.get(book.id, 0.0))


async def update_book(
    db: AsyncSession,
    book_id: int,
    title: str | None = None,
    cover: str | None = None,
    cover_color: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    base_currency: str | None = None,
    budget: float | None = None,
    custom_categories: list[dict] | None = None,
) -> dict:
    """更新账本信息。"""
    book = await _get_book(db, book_id, for_update=True)

    if not book.start_date or not book.end_date:
        if not start_date or not end_date:
            raise BadRequestError("请先设置旅行范围（开始日期和结束日期）")
    if start_date is not None or end_date is not None:
        new_start, new_end = _validate_range(
            start_date or book.start_date, end_date or book.end_date
        )
        if (new_start, new_end) != (book.start_date, book.end_date):
            await _ensure_range_covers_records(db, book_id, new_start, new_end)
            book.start_date, book.end_date = new_start, new_end
            book.date = f"{new_start[:4]}年{int(new_start[5:7])}月"

    if title is not None:
        book.title = title
    if cover is not None:
        book.cover = cover
    if cover_color is not None:
        book.cover_color = cover_color
    if base_currency is not None:
        book.base_currency = validate_currency(base_currency)
    if budget is not None:
        book.budget = None if budget == 0 else round(budget, 2)
    if custom_categories is not None:
        cleaned_cats = []
        seen_names: set[str] = set()
        for item in custom_categories[:20]:
            name = str(item.get("name", "")).strip()
            icon = str(item.get("icon", "📦")).strip() or "📦"
            if name and name not in seen_names:
                seen_names.add(name)
                cleaned_cats.append({"name": name[:16], "icon": icon[:16]})
        book.custom_categories = cleaned_cats or None

    await db.flush()
    totals = await _load_book_totals(db, [book.id])
    return _format_book_item(book, total_amount=totals.get(book.id, 0.0))


async def _ensure_range_covers_records(
    db: AsyncSession, book_id: int, start: str, end: str
) -> None:
    """新范围必须包含账本内所有已有账单和行程。"""
    for model, label in ((Bill, "账单"), (Schedule, "行程")):
        # 当前读（MySQL FOR UPDATE），确保能看到等待账本锁期间刚同步的行程。
        outside = (
            await db.execute(
                select(model.id)
                .where(model.book_id == book_id, (model.date < start) | (model.date > end))
                .limit(1)
                .with_for_update()
            )
        ).first()
        if outside is not None:
            raise BadRequestError(f"已有{label}的日期超出新的旅行范围，请先调整该{label}")


async def delete_book(db: AsyncSession, book_id: int) -> None:
    """删除账本（级联删除账单、行程、成员）。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。

    Raises:
        LookupError: 账本不存在时抛出。
    """
    result = await db.execute(select(Book).where(Book.id == book_id))
    book = result.scalar_one_or_none()
    if book is None:
        raise NotFoundError("账本不存在")

    await db.delete(book)
    await db.flush()


async def update_book_aliases(
    db: AsyncSession,
    book_id: int,
    member_aliases: dict,
) -> dict:
    """更新账本的成员别名。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。
        member_aliases: 别名映射 {原名: 别名}。

    Returns:
        更新后的账本详情字典。
    """
    book = await _get_book(db, book_id)

    # 过滤掉空别名的条目
    cleaned = {k: v for k, v in member_aliases.items() if v}
    book.member_aliases = cleaned if cleaned else None
    await db.flush()
    totals = await _load_book_totals(db, [book.id])
    return _format_book_item(book, total_amount=totals.get(book.id, 0.0))


async def _get_book(db: AsyncSession, book_id: int, *, for_update: bool = False) -> Book:
    """按 ID 加载账本（含成员及其用户、创建者）。

    Raises:
        NotFoundError: 账本不存在时抛出。
    """
    query = (
        select(Book)
        .where(Book.id == book_id)
        .options(
            selectinload(Book.members).selectinload(BookMember.user),
            selectinload(Book.creator),
        )
    )
    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)
    result = await db.execute(query)
    book = result.unique().scalar_one_or_none()
    if book is None:
        raise NotFoundError("账本不存在")
    return book


async def reset_invite_code(db: AsyncSession, book_id: int) -> dict:
    """重置账本邀请码，旧邀请链接立即失效。"""
    book = await _get_book(db, book_id)
    book.invite_code = generate_invite_code()
    await db.flush()
    return {"invite_code": book.invite_code}


async def _load_book_totals(db: AsyncSession, book_ids: list[int]) -> dict[int, float]:
    """批量聚合每个账本的支出总额（单条 GROUP BY SQL，避免 N+1）。"""
    if not book_ids:
        return {}
    rows = (
        await db.execute(
            select(Bill.book_id, func.coalesce(func.sum(Bill.amount), 0))
            .where(Bill.book_id.in_(book_ids))
            .group_by(Bill.book_id)
        )
    ).all()
    return {
        book_id: float(Decimal(str(total)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
        for book_id, total in rows
    }


def _format_book_item(book: Book, total_amount: float = 0.0) -> dict:
    """将 Book ORM 对象格式化为前端需要的字典（仅返回活跃成员）。"""
    members = []
    for m in book.members:
        if not m.is_active:
            continue
        member_dict = {
            "id": m.id,
            "user_id": m.user_id,
            "nickname": m.nickname,
            "avatar": m.avatar or "",
            "avatar_color": m.avatar_color or "",
        }
        members.append(member_dict)

    return {
        "id": book.id,
        "creator_id": book.creator_id,
        "invite_code": book.invite_code or "",
        "title": book.title,
        "cover": book.cover or "",
        "cover_color": book.cover_color or "#4A90D9",
        "date": book.date or "",
        "start_date": book.start_date or "",
        "end_date": book.end_date or "",
        # 今天晚于结束日期即已结束；结束日当天仍算进行中
        "ended": bool(book.end_date and today_str() > book.end_date),
        "vip": book.vip,
        "base_currency": book.base_currency or "CNY",
        "budget": float(book.budget) if book.budget is not None else None,
        "is_locked": bool(book.is_locked),
        "custom_categories": book.custom_categories or None,
        "member_count": len(members),
        "total_amount": total_amount,
        "members": members,
        "member_aliases": book.member_aliases,
        "created_at": book.created_at,
        "updated_at": book.updated_at,
    }
