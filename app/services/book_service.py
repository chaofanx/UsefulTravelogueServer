"""账本业务逻辑。"""

import datetime as dt

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.models.bill import Bill
from app.models.book import Book
from app.models.member import BookMember
from app.models.schedule import Schedule
from app.models.user import User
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
    # 先查出用户所在的所有 book_members，按 book_id 分组
    member_subquery = (
        select(BookMember.book_id)
        .where(BookMember.user_id == user.id)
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

    book_list = []
    for book in books:
        book_list.append(_format_book_item(book))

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

    return _format_book_item(book)


async def update_book(
    db: AsyncSession,
    book_id: int,
    title: str | None = None,
    cover: str | None = None,
    cover_color: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict:
    """更新账本信息。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。
        title: 新名称。
        cover: 新封面。
        cover_color: 新底色。
        start_date: 新旅行开始日期。
        end_date: 新旅行结束日期。

    Returns:
        更新后的账本详情字典。

    Raises:
        BadRequestError: 历史账本未补填旅行范围、范围不合法，
            或新范围无法包含已有账单/行程时抛出。
    """
    book = await _get_book(db, book_id)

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

    await db.flush()
    return _format_book_item(book)


async def _ensure_range_covers_records(
    db: AsyncSession, book_id: int, start: str, end: str
) -> None:
    """新范围必须包含账本内所有已有账单和行程。"""
    for model, label in ((Bill, "账单"), (Schedule, "行程")):
        lo, hi = (
            await db.execute(
                select(func.min(model.date), func.max(model.date)).where(
                    model.book_id == book_id
                )
            )
        ).one()
        if lo is not None and (lo < start or hi > end):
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
    return _format_book_item(book)


async def _get_book(db: AsyncSession, book_id: int) -> Book:
    """按 ID 加载账本（含成员及其用户、创建者）。

    Raises:
        NotFoundError: 账本不存在时抛出。
    """
    result = await db.execute(
        select(Book)
        .where(Book.id == book_id)
        .options(
            selectinload(Book.members).selectinload(BookMember.user),
            selectinload(Book.creator),
        )
    )
    book = result.unique().scalar_one_or_none()
    if book is None:
        raise NotFoundError("账本不存在")
    return book


def _format_book_item(book: Book) -> dict:
    """将 Book ORM 对象格式化为前端需要的字典。"""
    members = []
    for m in book.members:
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
        "title": book.title,
        "cover": book.cover or "",
        "cover_color": book.cover_color or "#4A90D9",
        "date": book.date or "",
        "start_date": book.start_date or "",
        "end_date": book.end_date or "",
        # 今天晚于结束日期即已结束；结束日当天仍算进行中
        "ended": bool(book.end_date and today_str() > book.end_date),
        "vip": book.vip,
        "member_count": len(members),
        "members": members,
        "member_aliases": book.member_aliases,
        "created_at": book.created_at,
        "updated_at": book.updated_at,
    }
