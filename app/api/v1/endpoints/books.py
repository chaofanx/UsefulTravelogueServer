"""账本模块接口。"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.book import CreateBookRequest, UpdateBookAliasesRequest, UpdateBookRequest
from app.services import cover_service
from app.services.book_service import (
    create_book,
    delete_book,
    get_book_detail,
    get_book_list,
    update_book,
    update_book_aliases,
)

router = APIRouter()


@router.get(
    "/books",
    response_model=None,
    summary="获取账本列表",
    description="获取当前用户所属的所有账本，按更新时间降序排列。",
)
async def list_books(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取账本列表 — 首页 onLoad / onShow 调用。"""
    data = await get_book_list(db, current_user)
    return {"code": 0, "message": "success", "data": {"books": data["books"], "total": data["total"]}}


@router.post(
    "/books",
    response_model=None,
    summary="创建账本",
    description="创建新账本，自动将创建者设为第一个成员。",
)
async def create_book_endpoint(
    body: CreateBookRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """创建账本 — 首页新建账本浮层点击「完成」。

    未上传封面时默认使用 uapis.cn 随机风景图（失败则降级为无封面）。
    """
    cover = body.cover
    if not cover:
        rel_cover = await cover_service.fetch_random_landscape_cover()
        if rel_cover:
            cover = cover_service.absolutize_url(request, rel_cover)
    try:
        data = await create_book(
            db,
            user=current_user,
            title=body.title,
            cover=cover,
            cover_color=body.cover_color,
            date=body.date,
        )
    except PermissionError as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": 403, "message": str(e)},
        )
    return {"code": 0, "message": "success", "data": data}


@router.get(
    "/books/{book_id}",
    response_model=None,
    summary="获取账本详情",
    description="获取单个账本的完整信息，含成员列表。",
)
async def get_book(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取账本详情 — 账本各页面初次加载时调用。"""
    try:
        data = await get_book_detail(db, book_id)
        return {"code": 0, "message": "success", "data": data}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "账本不存在"},
        )


@router.put(
    "/books/{book_id}",
    response_model=None,
    summary="更新账本",
    description="更新账本名称、封面或底色。",
)
async def update_book_endpoint(
    book_id: int,
    body: UpdateBookRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """更新账本 — 账本设置浮层确认时调用。"""
    try:
        data = await update_book(
            db,
            book_id=book_id,
            title=body.title,
            cover=body.cover,
            cover_color=body.cover_color,
        )
        return {"code": 0, "message": "success", "data": data}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "账本不存在"},
        )


@router.put(
    "/books/{book_id}/aliases",
    response_model=None,
    summary="更新成员别名",
    description="更新账本中成员的别名映射。",
)
async def update_aliases(
    book_id: int,
    body: UpdateBookAliasesRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """更新成员别名 — 账本设置-成员管理处修改别名时调用。"""
    try:
        data = await update_book_aliases(db, book_id, body.member_aliases)
        return {"code": 0, "message": "success", "data": data}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "账本不存在"},
        )


@router.delete(
    "/books/{book_id}",
    response_model=None,
    summary="解散账本",
    description="删除账本及级联删除其下所有账单、行程、分账数据。",
)
async def delete_book_endpoint(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """解散账本 — 设置页确认后调用。"""
    try:
        await delete_book(db, book_id)
        return {"code": 0, "message": "账本已解散"}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "账本不存在"},
        )
