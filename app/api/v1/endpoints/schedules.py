"""行程模块接口。"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.models.user import User
from app.schemas.schedule import CreateScheduleRequest, UpdateScheduleRequest
from app.services.schedule_service import (
    create_schedule,
    delete_schedule,
    get_schedules,
    update_schedule,
)

router = APIRouter()


@router.get(
    "/books/{book_id}/schedules",
    response_model=None,
    summary="获取行程列表",
    description="获取账本下的所有行程，按日期分组降序排列。",
)
async def list_schedules(
    book_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """获取行程列表 — 行程页 onLoad/onShow 调用。"""
    data = await get_schedules(db, book_id)
    return {"code": 0, "message": "success", "data": data}


@router.post(
    "/books/{book_id}/schedules",
    response_model=None,
    summary="添加行程",
    description="在指定账本中添加一条行程。contributor 自动取当前用户昵称。",
)
async def add_schedule(
    book_id: int,
    body: CreateScheduleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """添加行程 — 行程页浮层点击确定。"""
    data = await create_schedule(
        db,
        book_id=book_id,
        location=body.location,
        contributor=current_user.nickname or "未知",
        contributor_id=current_user.id,
        address=body.address,
        latitude=body.latitude,
        longitude=body.longitude,
        period=body.period,
        notes=body.notes,
        date=body.date,
    )
    return {"code": 0, "message": "success", "data": data}


@router.put(
    "/books/{book_id}/schedules/{schedule_id}",
    response_model=None,
    summary="更新行程",
    description="更新指定行程，所有字段可选。",
)
async def edit_schedule(
    book_id: int,
    schedule_id: int,
    body: UpdateScheduleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """更新行程 — 编辑浮层点击保存。"""
    try:
        data = await update_schedule(
            db,
            schedule_id=schedule_id,
            location=body.location,
            address=body.address,
            latitude=body.latitude,
            longitude=body.longitude,
            period=body.period,
            notes=body.notes,
            date=body.date,
        )
        return {"code": 0, "message": "success", "data": data}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "行程不存在"},
        )


@router.delete(
    "/books/{book_id}/schedules/{schedule_id}",
    response_model=None,
    summary="删除行程",
    description="删除指定行程。",
)
async def remove_schedule(
    book_id: int,
    schedule_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """删除行程 — 扩展编辑浮层中删除入口。"""
    try:
        await delete_schedule(db, schedule_id)
        return {"code": 0, "message": "行程已删除"}
    except LookupError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": 404, "message": "行程不存在"},
        )
