"""通用 FastAPI 依赖项。"""

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.exceptions import ForbiddenError, NotFoundError
from app.core.security import decode_access_token
from app.models.book import Book
from app.models.member import BookMember
from app.models.user import User


async def get_current_user(
    authorization: str | None = Header(None, description="Bearer <token>"),
    db: AsyncSession = Depends(get_db),
) -> User:
    """从 Authorization Header 中解析 JWT，获取当前登录用户。

    所有需要认证的接口都应依赖此函数。
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": 401, "message": "未登录或 token 已过期"},
        )

    token = authorization.removeprefix("Bearer ").strip()
    payload = decode_access_token(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": 401, "message": "未登录或 token 已过期"},
        )

    user_id: int | None = payload.get("user_id")
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": 401, "message": "token 无效"},
        )

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": 401, "message": "用户不存在"},
        )

    return user


async def is_book_member(db: AsyncSession, book_id: int, user: User) -> bool:
    """用户是否为账本成员或创建者。账本不存在时返回 False。"""
    creator_id = (
        await db.execute(select(Book.creator_id).where(Book.id == book_id))
    ).scalar_one_or_none()
    if creator_id is None:
        return False
    if creator_id == user.id:
        return True
    row = (
        await db.execute(
            select(BookMember.id)
            .where(
                BookMember.book_id == book_id,
                BookMember.user_id == user.id,
                BookMember.is_active.is_(True),
            )
            .limit(1)
        )
    ).first()
    return row is not None


async def require_book_member(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """账本级鉴权：账本必须存在，且当前用户是其成员（或创建者）。

    路径参数名必须为 book_id。加入账本接口不使用它（此时用户还不是成员）。
    """
    if not await is_book_member(db, book_id, current_user):
        exists = (
            await db.execute(select(Book.id).where(Book.id == book_id))
        ).first()
        if exists is None:
            raise NotFoundError("账本不存在")
        raise ForbiddenError("无权访问该账本")
    return current_user


async def require_book_creator(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """账本级鉴权：仅创建者可操作（解散账本、修改成员别名）。"""
    creator_id = (
        await db.execute(select(Book.creator_id).where(Book.id == book_id))
    ).scalar_one_or_none()
    if creator_id is None:
        raise NotFoundError("账本不存在")
    if creator_id != current_user.id:
        raise ForbiddenError("仅账本创建者可执行此操作")
    return current_user
