"""成员业务逻辑。"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.book import Book
from app.models.member import BookMember
from app.models.user import User
from app.utils.constants import get_avatar_color


async def add_member(
    db: AsyncSession,
    book_id: int,
    nickname: str,
    user_id: int | None = None,
) -> dict:
    """向账本添加成员。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。
        nickname: 成员名称。
        user_id: 已注册用户 ID（可选）。

    Returns:
        成员信息字典。

    Raises:
        LookupError: 账本不存在。
        ValueError: 成员已存在。
    """
    # 检查账本存在
    book_result = await db.execute(select(Book).where(Book.id == book_id))
    book = book_result.scalar_one_or_none()
    if book is None:
        raise LookupError("账本不存在")

    # 检查是否已存在同名成员
    exist_result = await db.execute(
        select(BookMember).where(
            BookMember.book_id == book_id,
            BookMember.nickname == nickname,
        )
    )
    if exist_result.scalar_one_or_none():
        raise ValueError(f"成员「{nickname}」已存在")

    # 获取用户信息补充头像
    avatar = ""
    if user_id:
        user_result = await db.execute(select(User).where(User.id == user_id))
        u = user_result.scalar_one_or_none()
        if u:
            avatar = u.avatar or ""
            if u.nickname and nickname == u.nickname:
                pass  # 使用传入的 nickname

    # 计算 avatar_color（按已有成员数取模）
    count_result = await db.execute(
        select(func.count(BookMember.id)).where(BookMember.book_id == book_id)
    )
    member_count = count_result.scalar() or 0

    member = BookMember(
        book_id=book_id,
        user_id=user_id,
        nickname=nickname,
        avatar=avatar,
        avatar_color=get_avatar_color(member_count),
        is_creator=False,
    )
    db.add(member)
    await db.flush()

    return {
        "id": member.id,
        "nickname": member.nickname,
        "avatar": member.avatar or "",
        "avatar_color": member.avatar_color or "",
    }


async def remove_member(db: AsyncSession, book_id: int, member_id: int) -> None:
    """从账本移除成员。

    不可移除创建者（第一个成员）。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。
        member_id: 要移除的成员记录 ID。

    Raises:
        LookupError: 成员不存在。
        ValueError: 不能移除创建者。
    """
    result = await db.execute(
        select(BookMember).where(
            BookMember.id == member_id,
            BookMember.book_id == book_id,
        )
    )
    member = result.scalar_one_or_none()
    if member is None:
        raise LookupError("成员不存在")

    if member.is_creator:
        raise ValueError("不可移除账本创建者")

    await db.delete(member)
    await db.flush()
