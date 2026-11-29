"""成员模块接口。"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user, require_book_member
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.member import AddMemberRequest, JoinBookRequest, MemberResponse
from app.services.member_service import add_member, join_book, remove_member

router = APIRouter()


@router.post(
    "/books/{book_id}/members",
    response_model=ApiResponse[MemberResponse],
    summary="添加成员",
    description="向账本添加一名成员。可指定已注册用户 ID 关联头像。",
)
async def add_book_member(
    book_id: int,
    body: AddMemberRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """添加成员 — 账本设置增加成员。"""
    data = await add_member(
        db,
        book_id=book_id,
        nickname=body.nickname,
        user_id=body.user_id,
    )
    return ok(data)


@router.post(
    "/books/{book_id}/join",
    response_model=ApiResponse[MemberResponse],
    summary="通过邀请加入账本",
    description=(
        "当前用户通过邀请链接加入账本，默认使用个人资料中的昵称和头像。"
        "账本内已有同名成员时返回 409，data.suggested_nickname 为建议昵称；"
        "客户端让用户改名后带 nickname 重试。"
    ),
)
async def join_book_endpoint(
    book_id: int,
    body: JoinBookRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """加入账本 — 被邀请用户点击链接后加入。"""
    data = await join_book(
        db, book_id=book_id, user=current_user, nickname=body.nickname if body else None
    )
    return ok(data)


@router.delete(
    "/books/{book_id}/members/{member_id}",
    response_model=ApiResponse[None],
    summary="移除成员",
    description="从账本移除一名成员。不可移除创建者。",
)
async def remove_book_member(
    book_id: int,
    member_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """移除成员 — 浮层点击成员标签 × 确认。"""
    await remove_member(db, book_id, member_id)
    return ok(message="成员已移除")
