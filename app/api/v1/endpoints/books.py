"""账本模块接口。"""

import secrets

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import (
    get_current_user,
    is_book_member,
    require_book_creator,
    require_book_member,
)
from app.core.exceptions import ForbiddenError
from app.models.user import User
from app.schemas.book import (
    BookDetail,
    BookListData,
    CreateBookRequest,
    InviteCodeResponse,
    LockBookRequest,
    UpdateBookAliasesRequest,
    UpdateBookRequest,
)
from app.schemas.common import ApiResponse, ok
from app.services import cover_service
from app.services.system_service import get_site_config
from app.services.book_service import (
    create_book,
    delete_book,
    get_book_detail,
    get_book_list,
    reset_invite_code,
    set_book_lock,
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
        rel_cover = await cover_service.fetch_random_landscape_cover(db)
        if rel_cover:
            site_cfg = await get_site_config(db)
            cover = cover_service.absolutize_url(
                request, rel_cover, site_cfg["public_base_url"]
            )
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
    description="成员获取账本完整信息（含成员列表与邀请码）。非成员必须携带匹配的 invite_code 才能预览基本信息。",
)
async def get_book(
    book_id: int,
    invite_code: str | None = Query(None, description="非成员预览邀请页时必填的邀请码"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取账本详情 — 账本各页面初次加载及邀请落地页调用。"""
    data = await get_book_detail(db, book_id)
    if not await is_book_member(db, book_id, current_user):
        expected = data.get("invite_code") or ""
        if not invite_code or not expected or not secrets.compare_digest(invite_code, expected):
            raise ForbiddenError("邀请链接无效或已过期")
        claimable = [m for m in data["members"] if m.get("user_id") is None]
        data = {
            **data,
            "members": [],
            "claimable_members": claimable,
            "member_aliases": None,
            "invite_code": "",
            "total_amount": 0.0,
        }
    else:
        data = {**data, "claimable_members": []}
    return ok(data)


@router.post(
    "/books/{book_id}/invite-code/reset",
    response_model=ApiResponse[InviteCodeResponse],
    summary="重置账本邀请码",
    description="生成新的邀请码，旧邀请链接立即失效。仅创建者可操作。",
)
async def reset_book_invite_code(
    book_id: int,
    _: User = Depends(require_book_creator),
    db: AsyncSession = Depends(get_db),
):
    """重置邀请码 — 仅创建者。"""
    data = await reset_invite_code(db, book_id)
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
        base_currency=body.base_currency,
        budget=body.budget,
        custom_categories=(
            [c.model_dump() for c in body.custom_categories]
            if body.custom_categories is not None
            else None
        ),
    )
    return ok(data)


@router.post(
    "/books/{book_id}/lock",
    response_model=ApiResponse[BookDetail],
    summary="结账锁定/解锁账本",
    description="锁定后仅可查看，禁止增删改账单/行程/结算/公费池。仅创建者可操作。",
)
async def lock_book_endpoint(
    book_id: int,
    body: LockBookRequest,
    current_user: User = Depends(require_book_creator),
    db: AsyncSession = Depends(get_db),
):
    data = await set_book_lock(db, book_id, body.locked, current_user)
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
