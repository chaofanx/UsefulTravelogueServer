"""账单模块接口。"""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import require_book_member
from app.core.rate_limit import limiter
from app.models.user import User
from app.schemas.common import ApiResponse, ok
from app.schemas.bill import (
    BillDraft,
    BillItem,
    BillListData,
    CreateBillRequest,
    ParseBillReceiptRequest,
    ParseBillTextRequest,
    UpdateBillRequest,
)
from app.services.ai_bill_service import parse_bill_from_receipt, parse_bill_from_text
from app.services.bill_service import create_bill, delete_bill, get_bills, update_bill

router = APIRouter()


def _check_vip_bill_features(user: User, exclude_from_split: bool | None) -> None:
    """不计入分账为高级会员专属功能（备注已对所有用户开放）。"""
    if user.vip:
        return
    if exclude_from_split:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": 403, "message": "不计入分账是高级会员专属功能"},
        )


def _check_vip_ai_feature(user: User) -> None:
    """AI 智能记账为高级会员专属功能。"""
    if not user.vip:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": 403, "message": "AI 智能记账是高级会员专属功能"},
        )


@router.post(
    "/books/{book_id}/bills/parse-text",
    response_model=ApiResponse[BillDraft],
    summary="AI 解析自然语言记账",
    description="根据自然语言描述解析出账单草稿供前端回填确认（高级会员专属）。",
)
@limiter.limit("20/minute")
async def parse_bill_text(
    request: Request,
    book_id: int,
    body: ParseBillTextRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    _check_vip_ai_feature(current_user)
    draft = await parse_bill_from_text(db, book_id, body.text)
    return ok(draft)


@router.post(
    "/books/{book_id}/bills/parse-receipt",
    response_model=ApiResponse[BillDraft],
    summary="AI 识别小票图片",
    description="读取已上传的小票/订单截图并识别出账单草稿供前端回填确认（高级会员专属）。",
)
@limiter.limit("10/minute")
async def parse_bill_receipt(
    request: Request,
    book_id: int,
    body: ParseBillReceiptRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    _check_vip_ai_feature(current_user)
    draft = await parse_bill_from_receipt(db, book_id, body.image_url)
    return ok(draft)


@router.get(
    "/books/{book_id}/bills",
    response_model=ApiResponse[BillListData],
    summary="获取账单列表",
    description="获取账本下的账单，按日期分组降序排列。支持按日期、分类、付款人、关键词筛选及分页。",
)
async def list_bills(
    book_id: int,
    date: str | None = Query(None, description="按日期筛选，格式 YYYY-MM-DD"),
    category: str | None = Query(None, description="按分类筛选，如「餐饮」"),
    payer_member_id: int | None = Query(None, description="按付款人成员 ID 筛选"),
    keyword: str | None = Query(None, max_length=64, description="按分类/备注/付款人关键词搜索"),
    page: int = Query(1, ge=1, description="页码"),
    size: int = Query(50, ge=1, le=200, description="每页条数"),
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """获取账单列表 — 账单页 onLoad/onShow 及筛选/分页调用。"""
    data = await get_bills(
        db,
        book_id,
        date=date,
        category=category,
        payer_member_id=payer_member_id,
        keyword=keyword,
        page=page,
        size=size,
    )
    return ok(data)


@router.post(
    "/books/{book_id}/bills",
    response_model=ApiResponse[BillItem],
    summary="添加账单",
    description="在指定账本中添加一笔账单。后端自动根据分类填充 icon 字段。",
)
async def add_bill(
    book_id: int,
    body: CreateBillRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """添加账单 — 记一笔页面点击确认。"""
    _check_vip_bill_features(current_user, body.exclude_from_split)
    data = await create_bill(
        db,
        book_id=book_id,
        category=body.category,
        amount=body.amount,
        payer=body.payer,
        payer_member_id=body.payer_member_id,
        split_member_ids=body.split_member_ids,
        currency=body.currency,
        remark=body.remark,
        date=body.date,
        time=body.time,
        payer_id=current_user.id,
        icon=body.icon,
        exclude_from_split=body.exclude_from_split,
        split_participants=body.split_participants,
        member_aliases=body.member_aliases,
        split_type=body.split_type,
        split_details=body.split_details,
        receipt_image=body.receipt_image,
        schedule_id=body.schedule_id,
        actor=current_user,
    )
    return ok(data)


@router.put(
    "/books/{book_id}/bills/{bill_id}",
    response_model=ApiResponse[BillItem],
    summary="更新账单",
    description="更新指定账单，所有字段可选。",
)
async def edit_bill(
    book_id: int,
    bill_id: int,
    body: UpdateBillRequest,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """更新账单 — 编辑模式保存修改。"""
    _check_vip_bill_features(current_user, body.exclude_from_split)
    data = await update_bill(
        db,
        bill_id=bill_id,
        book_id=book_id,
        category=body.category,
        amount=body.amount,
        payer=body.payer,
        payer_member_id=body.payer_member_id,
        split_member_ids=body.split_member_ids,
        currency=body.currency,
        remark=body.remark,
        date=body.date,
        time=body.time,
        icon=body.icon,
        exclude_from_split=body.exclude_from_split,
        split_participants=body.split_participants,
        member_aliases=body.member_aliases,
        split_type=body.split_type,
        split_details=body.split_details,
        receipt_image=body.receipt_image,
        schedule_id=body.schedule_id,
        actor=current_user,
    )
    return ok(data)


@router.delete(
    "/books/{book_id}/bills/{bill_id}",
    response_model=ApiResponse[None],
    summary="删除账单",
    description="删除指定账单。",
)
async def remove_bill(
    book_id: int,
    bill_id: int,
    current_user: User = Depends(require_book_member),
    db: AsyncSession = Depends(get_db),
):
    """删除账单 — 编辑模式确认删除。"""
    await delete_bill(db, bill_id, book_id=book_id, actor=current_user)
    return ok(message="账单已删除")
