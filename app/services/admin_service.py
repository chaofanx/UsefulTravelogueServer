"""管理后台业务逻辑 — 用户管理、账单管理、资源管理、反馈列表。"""

from sqlalchemy import delete, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill import Bill
from app.models.book import Book
from app.models.feedback import Feedback
from app.models.member import BookMember
from app.models.user import User
from app.services.member_service import remove_member


def _search_condition(keyword: str | None, id_column, *text_columns):
    """构造搜索条件：纯数字关键词精确匹配 ID，否则对文本列模糊匹配。"""
    if not keyword or not keyword.strip():
        return None
    keyword = keyword.strip()
    if keyword.isdigit():
        return id_column == int(keyword)
    return or_(*[column.contains(keyword) for column in text_columns])


def _apply_sort(
    rows: list[dict], sort: str | None, order: str | None, allowed: set[str]
) -> list[dict]:
    """内存排序：默认按 id 升序，非法排序字段回退为 id。"""
    key = sort if sort in allowed else "id"
    reverse = (order or "").lower() == "desc"
    return sorted(rows, key=lambda row: (row[key] is None, row[key] or 0), reverse=reverse)


async def list_users(
    db: AsyncSession,
    keyword: str | None = None,
    sort: str | None = None,
    order: str | None = None,
) -> list[dict]:
    """获取用户列表（含创建账本数、参与账本数），支持关键词搜索与排序。"""
    stmt = select(User)
    condition = _search_condition(keyword, User.id, User.nickname, User.openid, User.phone)
    if condition is not None:
        stmt = stmt.where(condition)
    result = await db.execute(stmt.order_by(User.id))
    users = result.scalars().all()

    created_counts = dict(
        (await db.execute(
            select(Book.creator_id, func.count(Book.id)).group_by(Book.creator_id)
        )).all()
    )
    member_counts = dict(
        (await db.execute(
            select(BookMember.user_id, func.count(BookMember.id))
            .where(BookMember.user_id.is_not(None))
            .group_by(BookMember.user_id)
        )).all()
    )

    rows = [
        {
            "id": u.id,
            "openid": u.openid,
            "nickname": u.nickname or "",
            "avatar": u.avatar or "",
            "vip": u.vip,
            "created_book_count": created_counts.get(u.id, 0),
            "joined_book_count": member_counts.get(u.id, 0),
            "created_at": u.created_at,
        }
        for u in users
    ]
    return _apply_sort(rows, sort, order, {"id", "created_at", "created_book_count", "joined_book_count"})


async def set_user_vip(db: AsyncSession, user_id: int, vip: bool) -> None:
    """修改用户类型（高级会员/普通用户）。

    Raises:
        LookupError: 用户不存在时抛出。
    """
    user = await db.get(User, user_id)
    if user is None:
        raise LookupError("用户不存在")
    user.vip = vip
    await db.flush()


async def delete_user(db: AsyncSession, user_id: int) -> None:
    """删除用户及其所有表记录。

    级联规则：
    1. 删除该用户的所有反馈、账本成员记录；
    2. 受影响的账本若不再有任何关联注册用户的成员，连同账单/行程一并删除；
    3. 仍有其他注册用户的账本，若创建者是被删用户，则把创建者转移给剩余成员。

    Raises:
        LookupError: 用户不存在时抛出。
    """
    user = await db.get(User, user_id)
    if user is None:
        raise LookupError("用户不存在")

    # 收集受影响的账本（作为成员或创建者）
    member_book_ids = (
        await db.execute(
            select(BookMember.book_id).where(BookMember.user_id == user_id).distinct()
        )
    ).scalars().all()
    creator_book_ids = (
        await db.execute(select(Book.id).where(Book.creator_id == user_id))
    ).scalars().all()
    affected_book_ids = set(member_book_ids) | set(creator_book_ids)

    # 删除该用户的成员记录与反馈
    await db.execute(delete(BookMember).where(BookMember.user_id == user_id))
    await db.execute(delete(Feedback).where(Feedback.user_id == user_id))
    # 解除账单付款人与该用户的关联（保留付款人名称文本）
    await db.execute(
        Bill.__table__.update()
        .where(Bill.payer_id == user_id)
        .values(payer_id=None)
    )
    await db.flush()

    for book_id in affected_book_ids:
        remaining = (
            await db.execute(
                select(BookMember).where(
                    BookMember.book_id == book_id,
                    BookMember.user_id.is_not(None),
                )
            )
        ).scalars().all()

        book = await db.get(Book, book_id)
        if book is None:
            continue
        if not remaining:
            # 一个注册用户都不剩 → 整本删除（级联账单、行程、成员）
            await db.delete(book)
        elif book.creator_id == user_id:
            # 创建者转移给剩余第一位注册用户
            book.creator_id = remaining[0].user_id
            remaining[0].is_creator = True

    await db.flush()
    await db.delete(user)
    await db.flush()


async def list_feedbacks(db: AsyncSession) -> list[dict]:
    """获取全部反馈列表（含用户昵称）。"""
    result = await db.execute(
        select(Feedback, User)
        .join(User, User.id == Feedback.user_id, isouter=True)
        .order_by(desc(Feedback.created_at))
    )
    rows = result.all()
    return [
        {
            "id": fb.id,
            "type": fb.type,
            "content": fb.content,
            "user_id": fb.user_id,
            "user_nickname": (user.nickname if user else None) or f"用户#{fb.user_id}",
            "created_at": fb.created_at,
        }
        for fb, user in rows
    ]


# ---- 账单管理 ----


async def list_bills(
    db: AsyncSession,
    keyword: str | None = None,
    sort: str | None = None,
    order: str | None = None,
) -> list[dict]:
    """获取账单列表（含账本标题、创建用户），支持关键词搜索与排序。"""
    stmt = (
        select(Bill, Book, User)
        .join(Book, Book.id == Bill.book_id)
        .join(User, User.id == Bill.payer_id, isouter=True)
    )
    condition = _search_condition(
        keyword, Bill.id, Bill.category, Bill.payer, Bill.remark, Book.title
    )
    if condition is not None:
        stmt = stmt.where(condition)
    result = await db.execute(stmt.order_by(Bill.id))
    rows = [
        {
            "id": bill.id,
            "book_id": bill.book_id,
            "book_title": book.title,
            "category": bill.category,
            "icon": bill.icon or "",
            "amount": float(bill.amount),
            "payer": bill.payer,
            "payer_id": bill.payer_id,
            "payer_user_nickname": payer_user.nickname if payer_user else None,
            "payer_user_avatar": (payer_user.avatar or "") if payer_user else "",
            "date": bill.date,
            "time": bill.time or "",
            "remark": bill.remark or "",
            "exclude_from_split": bill.exclude_from_split,
            "created_at": bill.created_at,
        }
        for bill, book, payer_user in result.all()
    ]
    return _apply_sort(rows, sort, order, {"id", "amount", "date", "created_at"})


async def get_bill_detail(db: AsyncSession, bill_id: int) -> dict:
    """获取账单详情（含所属账本与创建用户信息）。

    Raises:
        LookupError: 账单不存在时抛出。
    """
    result = await db.execute(
        select(Bill, Book, User)
        .join(Book, Book.id == Bill.book_id)
        .join(User, User.id == Bill.payer_id, isouter=True)
        .where(Bill.id == bill_id)
    )
    row = result.first()
    if row is None:
        raise LookupError("账单不存在")
    bill, book, payer_user = row
    return {
        "id": bill.id,
        "book_id": bill.book_id,
        "book_title": book.title,
        "category": bill.category,
        "icon": bill.icon or "",
        "amount": float(bill.amount),
        "payer": bill.payer,
        "payer_id": bill.payer_id,
        "payer_user": (
            {
                "id": payer_user.id,
                "nickname": payer_user.nickname or "",
                "avatar": payer_user.avatar or "",
            }
            if payer_user
            else None
        ),
        "date": bill.date,
        "time": bill.time or "",
        "remark": bill.remark or "",
        "split_participants": bill.split_participants,
        "member_aliases": bill.member_aliases,
        "exclude_from_split": bill.exclude_from_split,
        "created_at": bill.created_at,
        "updated_at": bill.updated_at,
    }


# ---- 资源管理：用户资料 ----


async def list_user_resources(
    db: AsyncSession,
    keyword: str | None = None,
    sort: str | None = None,
    order: str | None = None,
) -> list[dict]:
    """用户资料资源列表，支持关键词搜索与排序。"""
    stmt = select(User)
    condition = _search_condition(keyword, User.id, User.nickname, User.phone, User.openid)
    if condition is not None:
        stmt = stmt.where(condition)
    result = await db.execute(stmt.order_by(User.id))
    rows = [
        {
            "id": u.id,
            "nickname": u.nickname or "",
            "avatar": u.avatar or "",
            "phone": u.phone or "",
            "openid": u.openid,
            "vip": u.vip,
            "created_at": u.created_at,
        }
        for u in result.scalars().all()
    ]
    return _apply_sort(rows, sort, order, {"id", "created_at"})


async def update_user_resource(
    db: AsyncSession, user_id: int, nickname: str, avatar: str, phone: str
) -> None:
    """编辑用户资料（昵称/头像/手机号，留空表示置空）。

    Raises:
        LookupError: 用户不存在时抛出。
    """
    user = await db.get(User, user_id)
    if user is None:
        raise LookupError("用户不存在")
    user.nickname = nickname.strip() or None
    user.avatar = avatar.strip() or None
    user.phone = phone.strip() or None
    await db.flush()


async def clear_user_resource(db: AsyncSession, user_id: int) -> None:
    """清空用户资料（昵称/头像/手机号置空，不影响登录）。

    Raises:
        LookupError: 用户不存在时抛出。
    """
    user = await db.get(User, user_id)
    if user is None:
        raise LookupError("用户不存在")
    user.nickname = None
    user.avatar = None
    user.phone = None
    await db.flush()


# ---- 资源管理：账本 ----


async def list_book_resources(
    db: AsyncSession,
    keyword: str | None = None,
    sort: str | None = None,
    order: str | None = None,
) -> list[dict]:
    """账本资源列表（含创建者、成员数、账单数），支持关键词搜索与排序。"""
    stmt = select(Book, User).join(User, User.id == Book.creator_id, isouter=True)
    condition = _search_condition(keyword, Book.id, Book.title, User.nickname)
    if condition is not None:
        stmt = stmt.where(condition)
    result = await db.execute(stmt.order_by(Book.id))

    member_counts = dict(
        (await db.execute(
            select(BookMember.book_id, func.count(BookMember.id)).group_by(BookMember.book_id)
        )).all()
    )
    bill_counts = dict(
        (await db.execute(
            select(Bill.book_id, func.count(Bill.id)).group_by(Bill.book_id)
        )).all()
    )

    rows = [
        {
            "id": book.id,
            "title": book.title,
            "cover": book.cover or "",
            "cover_color": book.cover_color or "",
            "date": book.date or "",
            "vip": book.vip,
            "creator_id": book.creator_id,
            "creator_nickname": (creator.nickname if creator else None)
            or f"用户#{book.creator_id}",
            "member_count": member_counts.get(book.id, 0),
            "bill_count": bill_counts.get(book.id, 0),
            "created_at": book.created_at,
        }
        for book, creator in result.all()
    ]
    return _apply_sort(rows, sort, order, {"id", "created_at", "member_count", "bill_count"})


async def update_book_resource(
    db: AsyncSession, book_id: int, title: str, cover: str, cover_color: str
) -> None:
    """编辑账本资源（标题/封面/封面色，封面留空表示置空）。

    Raises:
        LookupError: 账本不存在时抛出。
        ValueError: 标题为空时抛出。
    """
    book = await db.get(Book, book_id)
    if book is None:
        raise LookupError("账本不存在")
    title = title.strip()
    if not title:
        raise ValueError("标题不能为空")
    book.title = title
    book.cover = cover.strip() or None
    book.cover_color = cover_color.strip() or None
    await db.flush()


async def reset_book_cover(db: AsyncSession, book_id: int, cover_url: str) -> None:
    """重置账本封面为指定的随机封面 URL。

    Raises:
        LookupError: 账本不存在时抛出。
    """
    book = await db.get(Book, book_id)
    if book is None:
        raise LookupError("账本不存在")
    book.cover = cover_url
    await db.flush()


async def delete_book_resource(db: AsyncSession, book_id: int) -> None:
    """删除账本（ORM 级联删除其账单、行程、成员）。

    Raises:
        LookupError: 账本不存在时抛出。
    """
    book = await db.get(Book, book_id)
    if book is None:
        raise LookupError("账本不存在")
    await db.delete(book)
    await db.flush()


# ---- 资源管理：成员名片 ----


async def list_member_resources(
    db: AsyncSession,
    keyword: str | None = None,
    sort: str | None = None,
    order: str | None = None,
) -> list[dict]:
    """成员名片资源列表（含所属账本、关联用户），支持关键词搜索与排序。"""
    stmt = (
        select(BookMember, Book, User)
        .join(Book, Book.id == BookMember.book_id)
        .join(User, User.id == BookMember.user_id, isouter=True)
    )
    condition = _search_condition(keyword, BookMember.id, BookMember.nickname, Book.title)
    if condition is not None:
        stmt = stmt.where(condition)
    result = await db.execute(stmt.order_by(BookMember.id))
    rows = [
        {
            "id": m.id,
            "book_id": m.book_id,
            "book_title": book.title,
            "user_id": m.user_id,
            "user_nickname": user.nickname if user else None,
            "nickname": m.nickname,
            "avatar": m.avatar or "",
            "avatar_color": m.avatar_color or "",
            "is_creator": m.is_creator,
            "joined_at": m.joined_at,
        }
        for m, book, user in result.all()
    ]
    return _apply_sort(rows, sort, order, {"id", "joined_at"})


async def update_member_resource(
    db: AsyncSession, member_id: int, nickname: str, avatar: str, avatar_color: str
) -> None:
    """编辑成员名片（昵称/头像/头像色，头像留空表示置空）。

    注意：历史账单中的付款人/分摊昵称文本不会同步修改。

    Raises:
        LookupError: 成员不存在时抛出。
        ValueError: 昵称为空时抛出。
    """
    member = await db.get(BookMember, member_id)
    if member is None:
        raise LookupError("成员不存在")
    nickname = nickname.strip()
    if not nickname:
        raise ValueError("昵称不能为空")
    member.nickname = nickname
    member.avatar = avatar.strip() or None
    member.avatar_color = avatar_color.strip() or None
    await db.flush()


async def delete_member_resource(db: AsyncSession, member_id: int) -> None:
    """删除成员名片，并从账单分摊与账本别名中清除该昵称。

    Raises:
        LookupError: 成员不存在时抛出。
        ValueError: 不可删除账本创建者。
    """
    member = await db.get(BookMember, member_id)
    if member is None:
        raise LookupError("成员不存在")
    await remove_member(db, member.book_id, member_id)
