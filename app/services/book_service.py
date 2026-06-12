"""账本业务逻辑。"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.book import Book
from app.models.member import BookMember
from app.models.user import User
from app.utils.constants import get_avatar_color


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
) -> dict:
    """创建新账本，自动将创建者加入为第一个成员。

    Args:
        db: 数据库会话。
        user: 当前用户（创建者）。
        title: 账本名称。
        cover: 封面图 URL。
        cover_color: 封面底色。
        date: 出行月份。

    Returns:
        创建后的账本详情字典。

    Raises:
        PermissionError: 普通用户已创建过账本时抛出。
    """
    # 普通用户仅允许创建一个账本（删除后可重新创建），高级会员无限制
    if not user.vip:
        count_result = await db.execute(
            select(func.count(Book.id)).where(Book.creator_id == user.id)
        )
        existing = count_result.scalar() or 0
        if existing >= 1:
            raise PermissionError("普通用户仅可创建一个账本，升级高级会员可创建多个")

    book = Book(
        creator_id=user.id,
        title=title,
        cover=cover or "",
        cover_color=cover_color or "#4A90D9",
        date=date or "",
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
        raise LookupError("账本不存在")

    return _format_book_item(book)


async def update_book(
    db: AsyncSession,
    book_id: int,
    title: str | None = None,
    cover: str | None = None,
    cover_color: str | None = None,
) -> dict:
    """更新账本信息。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。
        title: 新名称。
        cover: 新封面。
        cover_color: 新底色。

    Returns:
        更新后的账本详情字典。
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
        raise LookupError("账本不存在")

    if title is not None:
        book.title = title
    if cover is not None:
        book.cover = cover
    if cover_color is not None:
        book.cover_color = cover_color

    await db.flush()
    return _format_book_item(book)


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
        raise LookupError("账本不存在")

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
        raise LookupError("账本不存在")

    # 过滤掉空别名的条目
    cleaned = {k: v for k, v in member_aliases.items() if v}
    book.member_aliases = cleaned if cleaned else None
    await db.flush()
    return _format_book_item(book)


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
        "title": book.title,
        "cover": book.cover or "",
        "cover_color": book.cover_color or "#4A90D9",
        "date": book.date or "",
        "vip": book.vip,
        "member_count": len(members),
        "members": members,
        "member_aliases": book.member_aliases,
        "created_at": book.created_at,
        "updated_at": book.updated_at,
    }
