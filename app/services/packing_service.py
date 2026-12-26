"""行前清单业务逻辑（公共物资全员可见，个人行李仅自己可见/编辑）。"""

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestError, ForbiddenError, NotFoundError
from app.models.member import BookMember
from app.models.packing_item import PackingItem
from app.models.user import User


async def list_packing_items(
    db: AsyncSession, book_id: int, current_user: User
) -> dict:
    """获取当前用户在账本内可见的行前清单（全部公共 + 本人个人）。"""
    members = {
        m.id: m.nickname
        for m in (
            await db.execute(select(BookMember).where(BookMember.book_id == book_id))
        ).scalars().all()
    }
    rows = (
        await db.execute(
            select(PackingItem)
            .where(
                PackingItem.book_id == book_id,
                or_(
                    PackingItem.scope == "shared",
                    PackingItem.owner_user_id == current_user.id,
                ),
            )
            .order_by(PackingItem.checked.asc(), PackingItem.id.desc())
        )
    ).scalars().all()
    return {
        "items": [_format_item(r, members) for r in rows]
    }


async def create_packing_item(
    db: AsyncSession,
    book_id: int,
    title: str,
    scope: str,
    assignee_member_id: int | None,
    current_user: User,
) -> dict:
    """新增行前清单项。"""
    norm_scope = (scope or "shared").lower()
    if norm_scope not in ("shared", "personal"):
        raise BadRequestError("scope 仅支持 shared 或 personal")
    clean_title = title.strip()
    if not clean_title:
        raise BadRequestError("物品名称不能为空")

    members = {
        m.id: m.nickname
        for m in (
            await db.execute(
                select(BookMember).where(
                    BookMember.book_id == book_id,
                    BookMember.is_active.is_(True),
                )
            )
        ).scalars().all()
    }
    if assignee_member_id is not None and assignee_member_id not in members:
        raise BadRequestError("认领成员不属于该账本")

    item = PackingItem(
        book_id=book_id,
        title=clean_title,
        scope=norm_scope,
        owner_user_id=current_user.id,
        assignee_member_id=assignee_member_id if norm_scope == "shared" else None,
        checked=False,
    )
    db.add(item)
    await db.flush()
    return _format_item(item, members)


async def update_packing_item(
    db: AsyncSession,
    book_id: int,
    item_id: int,
    title: str | None,
    checked: bool | None,
    assignee_member_id: int | None,
    current_user: User,
) -> dict:
    """更新行前清单项。个人物品仅创建者可修改。"""
    item = (
        await db.execute(
            select(PackingItem).where(
                PackingItem.id == item_id,
                PackingItem.book_id == book_id,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("清单项不存在")
    if item.scope == "personal" and item.owner_user_id != current_user.id:
        raise ForbiddenError("无权修改他人的个人物品")

    if title is not None:
        t = title.strip()
        if not t:
            raise BadRequestError("物品名称不能为空")
        item.title = t
    if checked is not None:
        item.checked = bool(checked)
    if assignee_member_id is not None and item.scope == "shared":
        if assignee_member_id == 0:
            item.assignee_member_id = None
        else:
            valid = (
                await db.execute(
                    select(BookMember.id).where(
                        BookMember.id == assignee_member_id,
                        BookMember.book_id == book_id,
                    )
                )
            ).first()
            if valid is None:
                raise BadRequestError("认领成员不属于该账本")
            item.assignee_member_id = assignee_member_id

    await db.flush()
    members = {
        m.id: m.nickname
        for m in (
            await db.execute(select(BookMember).where(BookMember.book_id == book_id))
        ).scalars().all()
    }
    return _format_item(item, members)


async def delete_packing_item(
    db: AsyncSession, book_id: int, item_id: int, current_user: User
) -> None:
    """删除行前清单项。个人物品仅创建者可删除。"""
    item = (
        await db.execute(
            select(PackingItem).where(
                PackingItem.id == item_id,
                PackingItem.book_id == book_id,
            )
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFoundError("清单项不存在")
    if item.scope == "personal" and item.owner_user_id != current_user.id:
        raise ForbiddenError("无权删除他人的个人物品")
    await db.delete(item)
    await db.flush()


def _format_item(item: PackingItem, members: dict[int, str]) -> dict:
    return {
        "id": item.id,
        "title": item.title,
        "scope": item.scope,
        "owner_user_id": item.owner_user_id,
        "assignee_member_id": item.assignee_member_id,
        "assignee_nickname": members.get(item.assignee_member_id, "") if item.assignee_member_id else "",
        "checked": bool(item.checked),
        "created_at": item.created_at,
    }
