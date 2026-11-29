"""账本模块接口。"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import (
    get_current_user,
    is_book_member,
    require_book_creator,
    require_book_member,
)
from app.models.user import User
from app.schemas.book import (
    BookDetail,
    BookListData,
    CreateBookRequest,
    UpdateBookAliasesRequest,
    UpdateBookRequest,
)
from app.schemas.common import ApiResponse, ok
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
    response_model=ApiResponse[BookListData],
    summary="获取账本列表",
    description="获取当前用户所属的所有账本，按更新时间降序排列。",
)
async def list_books(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取账本列表 — 首页 onLoad / onShow 调用。"""
    data = await get_book_list(db, current_user)
    return ok({"books": data["books"], "total": data["total"]})


@router.post(
    "/books",
    response_model=ApiResponse[BookDetail],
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
    data = await create_book(
        db,
        user=current_user,
        title=body.title,
        cover=cover,
        cover_color=body.cover_color,
        date=body.date,
        start_date=body.start_date,
        end_date=body.end_date,
    )
    return ok(data)


@router.get(
    "/books/{book_id}",
    response_model=ApiResponse[BookDetail],
    summary="获取账本详情",
    description="成员获取账本完整信息（含成员列表）。非成员（如被邀请者）仅返回基本信息，用于邀请落地页。",
)
async def get_book(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取账本详情 — 账本各页面初次加载时调用。

    邀请落地页需要让尚未加入的用户看到账本标题/封面，因此不要求成员身份；
    非成员拿不到成员名单和别名。
    """
    data = await get_book_detail(db, book_id)
    if not await is_book_member(db, book_id, current_user):
        data = {**data, "members": [], "member_aliases": None}
    return ok(data)


@router.put(
    "/books/{book_id}",
    response_model=ApiResponse[BookDetail],
    summary="更新账本",
    description="更新账本名称、封面、底色或旅行范围。历史账本（无旅行范围）必须同时补填开始/结束日期。",
)
async def update_book_endpoint(
    book_id: int,
    body: UpdateBookRequest,
    _: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """更新账本 — 账本设置浮层确认时调用。"""
    data = await update_book(
        db,
        book_id=book_id,
        title=body.title,
        cover=body.cover,
        cover_color=body.cover_color,
        start_date=body.start_date,
        end_date=body.end_date,
    )
    return ok(data)


@router.put(
    "/books/{book_id}/aliases",
    response_model=ApiResponse[BookDetail],
    summary="更新成员别名",
    description="更新账本中成员的别名映射。仅创建者可操作。",
)
async def update_aliases(
    book_id: int,
    body: UpdateBookAliasesRequest,
    _: User = Depends(require_book_creator),
    db: AsyncSession = Depends(get_db),
):
    """更新成员别名 — 账本设置-成员管理处修改别名时调用。"""
    data = await update_book_aliases(db, book_id, body.member_aliases)
    return ok(data)


@router.delete(
    "/books/{book_id}",
    response_model=ApiResponse[None],
    summary="解散账本",
    description="删除账本及级联删除其下所有账单、行程、分账数据。仅创建者可操作。",
)
async def delete_book_endpoint(
    book_id: int,
    _: User = Depends(require_book_creator),
    db: AsyncSession = Depends(get_db),
):
    """解散账本 — 设置页确认后调用。"""
    await delete_book(db, book_id)
    return ok(message="账本已解散")
