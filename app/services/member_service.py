"""成员业务逻辑。"""

import secrets
from datetime import datetime, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import (
    BadRequestError,
    ForbiddenError,
    NicknameTakenError,
    NotFoundError,
)
from app.models.bill import Bill
from app.models.book import Book
from app.models.member import BookMember
from app.models.settlement_record import SettlementRecord
from app.models.user import User
from app.utils.constants import get_avatar_color


async def add_member(
    db: AsyncSession,
    book_id: int,
    nickname: str,
    user_id: int | None = None,
) -> dict:
    """向账本添加成员。"""
    book_result = await db.execute(select(Book).where(Book.id == book_id))
    book = book_result.scalar_one_or_none()
    if book is None:
        raise NotFoundError("账本不存在")

    exist_result = await db.execute(
        select(BookMember).where(
            BookMember.book_id == book_id,
            BookMember.nickname == nickname,
            BookMember.is_active.is_(True),
        )
    )
    if exist_result.scalar_one_or_none():
        raise BadRequestError(f"成员「{nickname}」已存在")

    avatar = ""
    if user_id:
        user_result = await db.execute(select(User).where(User.id == user_id))
        u = user_result.scalar_one_or_none()
        if u:
            avatar = u.avatar or ""

    count_result = await db.execute(
        select(func.count(BookMember.id)).where(
            BookMember.book_id == book_id,
            BookMember.is_active.is_(True),
        )
    )
    member_count = count_result.scalar() or 0

    member = BookMember(
        book_id=book_id,
        user_id=user_id,
        nickname=nickname,
        avatar=avatar,
        avatar_color=get_avatar_color(member_count),
        is_creator=False,
        is_active=True,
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
    db: AsyncSession,
    book_id: int,
    user: User,
    invite_code: str,
    nickname: str | None = None,
    claim_member_id: int | None = None,
) -> dict:
    """当前用户通过邀请码加入账本。

    - 若传 claim_member_id，则认领账本内尚未绑定用户的占位成员（继承历史账务）。
    - 若用户曾退出/被软删除，则重新激活其成员记录以保留历史账务关联。
    """
    book_result = await db.execute(select(Book).where(Book.id == book_id))
    book = book_result.scalar_one_or_none()
    if book is None:
        raise NotFoundError("账本不存在")

    expected = book.invite_code or ""
    if not invite_code or not expected or not secrets.compare_digest(invite_code, expected):
        raise ForbiddenError("邀请链接无效或已过期")

    existing_member = None
    if user.id:
        exist_result = await db.execute(
            select(BookMember).where(
                BookMember.book_id == book_id,
                BookMember.user_id == user.id,
            )
        )
        existing_member = exist_result.scalar_one_or_none()
        if existing_member is not None and existing_member.is_active:
            raise BadRequestError("你已是该账本的成员")

    if claim_member_id is not None:
        if existing_member is not None:
            raise BadRequestError("你曾是该账本成员，请直接加入恢复原身份")
        target = (
            await db.execute(
                select(BookMember).where(
                    BookMember.id == claim_member_id,
                    BookMember.book_id == book_id,
                    BookMember.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if target is None or target.user_id is not None:
            raise BadRequestError("该成员不存在或已被认领")
        if nickname is not None:
            desired_claim = nickname.strip()
            if not desired_claim:
                raise BadRequestError("昵称不能为空")
            if desired_claim != target.nickname:
                taken_claim = set(
                    (
                        await db.execute(
                            select(BookMember.nickname).where(
                                BookMember.book_id == book_id,
                                BookMember.is_active.is_(True),
                                BookMember.id != target.id,
                            )
                        )
                    ).scalars().all()
                )
                if desired_claim in taken_claim:
                    raise NicknameTakenError(
                        f"账本里已有叫「{desired_claim}」的成员，请换一个昵称",
                        suggested=_unique_nickname(desired_claim, taken_claim),
                    )
                target.nickname = desired_claim
        target.user_id = user.id
        target.avatar = user.avatar or target.avatar or ""
        await db.flush()
        return {
            "id": target.id,
            "nickname": target.nickname,
            "avatar": target.avatar or "",
            "avatar_color": target.avatar_color or "",
        }

    desired = (nickname if nickname is not None else (user.nickname or "旅行者")).strip()
    if not desired:
        raise BadRequestError("昵称不能为空")

    taken = set(
        (
            await db.execute(
                select(BookMember.nickname).where(
                    BookMember.book_id == book_id,
                    BookMember.is_active.is_(True),
                )
            )
        ).scalars().all()
    )
    if desired in taken:
        raise NicknameTakenError(
            f"账本里已有叫「{desired}」的成员，请换一个昵称",
            suggested=_unique_nickname(desired, taken),
        )

    if existing_member is not None:
        existing_member.is_active = True
        existing_member.left_at = None
        existing_member.nickname = desired
        existing_member.avatar = user.avatar or ""
        await db.flush()
        return {
            "id": existing_member.id,
            "nickname": existing_member.nickname,
            "avatar": existing_member.avatar or "",
            "avatar_color": existing_member.avatar_color or "",
        }

    member_count = len(taken)
    member = BookMember(
        book_id=book_id,
        user_id=user.id,
        nickname=desired,
        avatar=user.avatar or "",
        avatar_color=get_avatar_color(member_count),
        is_creator=False,
        is_active=True,
    )
    db.add(member)
    await db.flush()

    return {
        "id": member.id,
        "nickname": member.nickname,
        "avatar": member.avatar or "",
        "avatar_color": member.avatar_color or "",
    }


async def _member_has_history(db: AsyncSession, book_id: int, member_id: int) -> bool:
    """判断成员是否参与过历史账单（付款或分摊）或结算记录。"""
    sr_hit = (
        await db.execute(
            select(SettlementRecord.id)
            .where(
                SettlementRecord.book_id == book_id,
                or_(
                    SettlementRecord.from_member_id == member_id,
                    SettlementRecord.to_member_id == member_id,
                ),
            )
            .limit(1)
        )
    ).first()
    if sr_hit is not None:
        return True

    bill_result = await db.execute(
        select(Bill.payer_member_id, Bill.split_member_ids).where(Bill.book_id == book_id)
    )
    for payer_member_id, split_member_ids in bill_result.all():
        if payer_member_id == member_id:
            return True
        if split_member_ids and member_id in split_member_ids:
            return True
    return False


async def remove_member(db: AsyncSession, book_id: int, member_id: int) -> None:
    """从账本移除成员。

    不可移除创建者。若成员有历史账单或结算记录，改为软删除（is_active=False）
    以保持历史账务完整；无记录则物理删除并清理别名。
    """
    result = await db.execute(
        select(BookMember).where(
            BookMember.id == member_id,
            BookMember.book_id == book_id,
            BookMember.is_active.is_(True),
        )
    )
    member = result.scalar_one_or_none()
    if member is None:
        raise NotFoundError("成员不存在")

    if member.is_creator:
        raise BadRequestError("不可移除账本创建者")

    if await _member_has_history(db, book_id, member_id):
        member.is_active = False
        member.left_at = datetime.now(timezone.utc).replace(tzinfo=None)
        await db.flush()
        return

    removed_nickname = member.nickname
    await db.delete(member)
    await db.flush()

    book_result = await db.execute(select(Book).where(Book.id == book_id))
    book = book_result.scalar_one_or_none()
    if book and book.member_aliases and removed_nickname in book.member_aliases:
        aliases = dict(book.member_aliases)
        del aliases[removed_nickname]
        book.member_aliases = aliases if aliases else None

    await db.flush()


async def leave_book(db: AsyncSession, book_id: int, user: User) -> None:
    """普通成员主动退出账本。"""
    result = await db.execute(
        select(BookMember).where(
            BookMember.book_id == book_id,
            BookMember.user_id == user.id,
            BookMember.is_active.is_(True),
        )
    )
    member = result.scalar_one_or_none()
    if member is None:
        raise NotFoundError("你不是该账本成员")
    if member.is_creator:
        raise BadRequestError("账本创建者不可退出，如需放弃请解散账本")
    await remove_member(db, book_id, member.id)
