"""管理后台业务逻辑 — 需要级联清理/特殊规则的写操作。

普通的列表、搜索、排序、编辑由 SQLAdmin 视图（app/admin/views.py）直接提供。
"""

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.bill import Bill
from app.models.book import Book
from app.models.feedback import Feedback
from app.models.member import BookMember
from app.models.user import User


async def set_user_vip(db: AsyncSession, user_id: int, vip: bool) -> None:
    """修改用户类型（高级会员/普通用户）。

    Raises:
        NotFoundError: 用户不存在时抛出。
    """
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError("用户不存在")
    user.vip = vip
    await db.flush()


async def delete_user(db: AsyncSession, user_id: int) -> None:
    """删除用户及其所有表记录。

    级联规则：
    1. 删除该用户的所有反馈、账本成员记录；
    2. 受影响的账本若不再有任何关联注册用户的成员，连同账单/行程一并删除；
    3. 仍有其他注册用户的账本，若创建者是被删用户，则把创建者转移给剩余成员。

    Raises:
        NotFoundError: 用户不存在时抛出。
    """
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError("用户不存在")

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
                    BookMember.is_active.is_(True),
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


async def reset_book_cover(db: AsyncSession, book_id: int, cover_url: str) -> None:
    """重置账本封面为指定的随机封面 URL。

    Raises:
        NotFoundError: 账本不存在时抛出。
    """
    book = await db.get(Book, book_id)
    if book is None:
        raise NotFoundError("账本不存在")
    book.cover = cover_url
    await db.flush()
