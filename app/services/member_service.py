"""成员业务逻辑。"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, NicknameTakenError, NotFoundError
from app.models.bill import Bill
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
        raise NotFoundError("账本不存在")

    # 检查是否已存在同名成员
    exist_result = await db.execute(
        select(BookMember).where(
            BookMember.book_id == book_id,
            BookMember.nickname == nickname,
        )
    )
    if exist_result.scalar_one_or_none():
        raise BadRequestError(f"成员「{nickname}」已存在")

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


def _unique_nickname(base: str, taken: set[str]) -> str:
    """账本内昵称重名时追加 (2)、(3)… 后缀；总长度不超过 32（BookMember.nickname 的列宽）。"""
    if base not in taken:
        return base
    i = 2
    while True:
        suffix = f"({i})"
        candidate = base[: 32 - len(suffix)] + suffix
        if candidate not in taken:
            return candidate
        i += 1


async def join_book(
    db: AsyncSession, book_id: int, user: User, nickname: str | None = None
) -> dict:
    """当前用户通过邀请加入账本。

    默认使用用户个人资料中的昵称和头像，nickname 可覆盖（仅作用于本账本）。
    已加入的用户不可重复加入（按 user_id 去重）。昵称与账本内成员重名时抛 NicknameTakenError。

    Args:
        db: 数据库会话。
        book_id: 账本 ID。
        user: 当前登录用户。

    Returns:
        成员信息字典。

    Raises:
        LookupError: 账本不存在。
        ValueError: 用户已是账本成员。
    """
    # 检查账本存在
    book_result = await db.execute(select(Book).where(Book.id == book_id))
    book = book_result.scalar_one_or_none()
    if book is None:
        raise NotFoundError("账本不存在")

    # 检查用户是否已是成员（按 user_id 去重）
    if user.id:
        exist_result = await db.execute(
            select(BookMember).where(
                BookMember.book_id == book_id,
                BookMember.user_id == user.id,
            )
        )
        if exist_result.scalar_one_or_none():
            raise BadRequestError("你已是该账本的成员")

    # 账本内昵称不能重名（重名成员在界面上无法区分）。不替用户悄悄改名：
    # 返回 409 + 建议昵称，由客户端让用户确认或自己改后带 nickname 重试。
    desired = (nickname if nickname is not None else (user.nickname or "旅行者")).strip()
    if not desired:
        raise BadRequestError("昵称不能为空")
    taken = set(
        (
            await db.execute(
                select(BookMember.nickname).where(BookMember.book_id == book_id)
            )
        ).scalars().all()
    )
    if desired in taken:
        raise NicknameTakenError(
            f"账本里已有叫「{desired}」的成员，请换一个昵称",
            suggested=_unique_nickname(desired, taken),
        )
    member_count = len(taken)

    member = BookMember(
        book_id=book_id,
        user_id=user.id,
        nickname=desired,
        avatar=user.avatar or "",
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
        raise NotFoundError("成员不存在")

    if member.is_creator:
        raise BadRequestError("不可移除账本创建者")

    removed_nickname = member.nickname
    removed_id = member.id

    await db.delete(member)
    await db.flush()

    # 从所有账单的分摊人中移除该成员，自动重新分账（成员 ID 与昵称两份都要清理）
    bill_result = await db.execute(
        select(Bill).where(Bill.book_id == book_id)
    )
    bills = list(bill_result.scalars().all())
    for bill in bills:
        if bill.payer_member_id == removed_id:
            bill.payer_member_id = None
        if bill.split_member_ids and removed_id in bill.split_member_ids:
            bill.split_member_ids = [
                i for i in bill.split_member_ids if i != removed_id
            ] or None
        if bill.split_participants and removed_nickname in bill.split_participants:
            bill.split_participants = [
                n for n in bill.split_participants if n != removed_nickname
            ] or None

    # 从账本的 member_aliases 中移除该成员
    book_result = await db.execute(select(Book).where(Book.id == book_id))
    book = book_result.scalar_one_or_none()
    if book and book.member_aliases and removed_nickname in book.member_aliases:
        aliases = dict(book.member_aliases)
        del aliases[removed_nickname]
        book.member_aliases = aliases if aliases else None

    await db.flush()
