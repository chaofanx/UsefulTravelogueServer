"""管理后台业务逻辑 — 用户管理、反馈列表。"""

from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bill import Bill
from app.models.book import Book
from app.models.feedback import Feedback
from app.models.member import BookMember
from app.models.user import User


async def list_users(db: AsyncSession) -> list[dict]:
    """获取全部用户列表（含创建账本数、参与账本数）。"""
    result = await db.execute(select(User).order_by(desc(User.created_at)))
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

    return [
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
