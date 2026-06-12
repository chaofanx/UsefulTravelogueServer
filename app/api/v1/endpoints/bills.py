"""账单模块接口。"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.bill import CreateBillRequest, UpdateBillRequest
from app.services.bill_service import create_bill, delete_bill, get_bills, update_bill

router = APIRouter()


def _check_vip_bill_features(user: User, remark: str | None, exclude_from_split: bool | None) -> None:
    """备注与不计入分账为高级会员专属功能。"""
    if user.vip:
        return
    if remark:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": 403, "message": "填写备注是高级会员专属功能"},
        )
    if exclude_from_split:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": 403, "message": "不计入分账是高级会员专属功能"},
        )


@router.get(
    "/books/{book_id}/bills",
    response_model=None,
    summary="获取账单列表",
    description="获取账本下的账单，按日期分组降序排列。支持按日期、分类筛选。",
)
async def list_bills(
    book_id: int,
    date: str | None = Query(None, description="按日期筛选，格式 YYYY-MM-DD"),
    category: str | None = Query(None, description="按分类筛选，如「餐饮」"),
    page: int = Query(1, ge=1, description="页码"),
    size: int = Query(50, ge=1, le=200, description="每页条数"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取账单列表 — 账单页 onLoad/onShow 调用。"""
    data = await get_bills(db, book_id, date=date, category=category, page=page, size=size)
    return {"code": 0, "message": "success", "data": data}


@router.post(
    "/books/{book_id}/bills",
    response_model=None,
    summary="添加账单",
    description="在指定账本中添加一笔账单。后端自动根据分类填充 icon 字段。",
)
async def add_bill(
    book_id: int,
    body: CreateBillRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """添加账单 — 记一笔页面点击确认。"""
    _check_vip_bill_features(current_user, body.remark, body.exclude_from_split)
    data = await create_bill(
        db,
        book_id=book_id,
        category=body.category,
        amount=body.amount,
        payer=body.payer,
        remark=body.remark,
        date=body.date,
        time=body.time,
        payer_id=current_user.id,
        icon=body.icon,
        exclude_from_split=body.exclude_from_split,
        split_participants=body.split_participants,
        member_aliases=body.member_aliases,
    )
    return {"code": 0, "message": "success", "data": data}


@router.put(
    "/books/{book_id}/bills/{bill_id}",
    response_model=None,
    summary="更新账单",
    description="更新指定账单，所有字段可选。",
)
async def edit_bill(
    book_id: int,
    bill_id: int,
    body: UpdateBillRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """更新账单 — 编辑模式保存修改。"""
    _check_vip_bill_features(current_user, body.remark, body.exclude_from_split)
    try:
        data = await update_bill(
            db,
            bill_id=bill_id,
            category=body.category,
            amount=body.amount,
            payer=body.payer,
            remark=body.remark,
            date=body.date,
            time=body.time,
            icon=body.icon,
            exclude_from_split=body.exclude_from_split,
            split_participants=body.split_participants,
            member_aliases=body.member_aliases,
        )
        return {"code": 0, "message": "success", "data": data}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "账单不存在"},
        )


@router.delete(
    "/books/{book_id}/bills/{bill_id}",
    response_model=None,
    summary="删除账单",
    description="删除指定账单。",
)
async def remove_bill(
    book_id: int,
    bill_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """删除账单 — 编辑模式确认删除。"""
    try:
        await delete_bill(db, bill_id)
        return {"code": 0, "message": "账单已删除"}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "账单不存在"},
        )
