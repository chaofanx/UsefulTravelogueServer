"""成员模块接口。"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.member import AddMemberRequest
from app.services.member_service import add_member, join_book, remove_member

router = APIRouter()


@router.post(
    "/books/{book_id}/members",
    response_model=None,
    summary="添加成员",
    description="向账本添加一名成员。可指定已注册用户 ID 关联头像。",
)
async def add_book_member(
    book_id: int,
    body: AddMemberRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """添加成员 — 账本设置增加成员。"""
    try:
        data = await add_member(
            db,
            book_id=book_id,
            nickname=body.nickname,
            user_id=body.user_id,
        )
        return {"code": 0, "message": "success", "data": data}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "账本不存在"},
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": str(e)},
        )


@router.post(
    "/books/{book_id}/join",
    response_model=None,
    summary="通过邀请加入账本",
    description="当前用户通过邀请链接加入账本，自动使用个人资料中的昵称和头像。",
)
async def join_book_endpoint(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """加入账本 — 被邀请用户点击链接后加入。"""
    try:
        data = await join_book(db, book_id=book_id, user=current_user)
        return {"code": 0, "message": "success", "data": data}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "账本不存在"},
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": str(e)},
        )


@router.delete(
    "/books/{book_id}/members/{member_id}",
    response_model=None,
    summary="移除成员",
    description="从账本移除一名成员。不可移除创建者。",
)
async def remove_book_member(
    book_id: int,
    member_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """移除成员 — 浮层点击成员标签 × 确认。"""
    try:
        await remove_member(db, book_id, member_id)
        return {"code": 0, "message": "成员已移除"}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "成员不存在"},
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": 400, "message": str(e)},
        )
